"""Use case: evaluate every active rule and deliver the alerts that fired.

Two separate steps on purpose:
- evaluate_all(): decide and RECORD alerts (idempotent: one per rule and session).
- deliver_pending(): send recorded alerts. A failed send stays pending and is retried
  on the next run, without evaluating anything again.
Delivery is at-least-once: if we send and then crash before marking it delivered, the
message goes out again. We prefer a repeated alert to a lost one.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, tzinfo
from enum import Enum

from deal_hunter.domain.alerts import Alert, dedupe_key
from deal_hunter.domain.errors import NotificationError
from deal_hunter.domain.evaluation import evaluate
from deal_hunter.domain.indicators import InsufficientDataError
from deal_hunter.domain.instruments import Instrument
from deal_hunter.domain.lifecycle import step
from deal_hunter.domain.mapping import CedearUnderlying, underlying_for
from deal_hunter.domain.ports import (
    AlertRepository,
    MappingRepository,
    Notifier,
    PriceRepository,
    RuleRepository,
)
from deal_hunter.domain.rules import Basis, PriceBelow, Rule, parts
from deal_hunter.services.messages import format_alert

log = logging.getLogger(__name__)

# Optional: returns a checked explanation for an alert, or None (then the plain text is sent).
Explainer = Callable[[Rule, Alert], Awaitable[str | None]]

# A live quote older than this is not "the price now": skip the rule instead of guessing.
MAX_QUOTE_AGE = timedelta(hours=6)


class _Kind(Enum):
    FIRED = "fired"
    ALREADY = "already"
    NOTHING = "nothing"
    SKIPPED = "skipped"


@dataclass(frozen=True)
class _Outcome:
    kind: _Kind
    reason: str = ""  # only for SKIPPED


@dataclass
class EvalReport:
    fired: list[int] = field(default_factory=list)  # rule ids with a new alert
    already_fired: list[int] = field(default_factory=list)  # another run got there first
    skipped: dict[int, str] = field(default_factory=dict)  # rule id -> why it was not evaluated


@dataclass
class DeliveryReport:
    sent: int = 0
    failed: int = 0


class EvaluationService:
    def __init__(
        self,
        rules: RuleRepository,
        alerts: AlertRepository,
        prices: PriceRepository,
        mappings: MappingRepository,
        now: Callable[[], datetime],
        tz: tzinfo,
        max_quote_age: timedelta = MAX_QUOTE_AGE,
        explainer: Explainer | None = None,
    ) -> None:
        self._rules = rules
        self._alerts = alerts
        self._prices = prices
        self._mappings = mappings
        self._now = now
        self._tz = tz
        self._max_quote_age = max_quote_age
        self._explainer = explainer

    async def evaluate_all(self) -> EvalReport:
        now = self._now()
        today = now.astimezone(self._tz).date()  # the "session" used in the dedupe key
        mappings = await self._mappings.list_all()
        report = EvalReport()
        for rule in await self._rules.list_active():
            assert rule.id is not None
            series = self._series_for(rule, mappings, today)
            if isinstance(series, str):
                report.skipped[rule.id] = series
                continue
            outcome = await self._evaluate_rule(rule, series, now, today)
            if outcome.kind is _Kind.SKIPPED:
                report.skipped[rule.id] = outcome.reason
            elif outcome.kind is _Kind.FIRED:
                report.fired.append(rule.id)
            elif outcome.kind is _Kind.ALREADY:
                report.already_fired.append(rule.id)
        return report

    @staticmethod
    def _series_for(rule: Rule, mappings: list[CedearUnderlying], today: date) -> Instrument | str:
        """The instrument whose bars the rule is about, or a skip reason (str)."""
        if rule.basis is Basis.ARS:
            return rule.instrument
        mapping = underlying_for(mappings, rule.instrument, today)
        if mapping is None:
            return f"no underlying mapping for {rule.instrument.ticker}"
        return mapping.underlying

    async def _evaluate_rule(
        self, rule: Rule, series: Instrument, now: datetime, today: date
    ) -> _Outcome:
        price = None
        needs_quote = rule.basis is Basis.ARS and any(
            isinstance(c, PriceBelow) for c in parts(rule.condition)
        )
        if needs_quote:
            quote = await self._prices.get_latest_quote(rule.instrument)
            if quote is None or now - quote.as_of > self._max_quote_age:
                return _Outcome(_Kind.SKIPPED, "no fresh quote (run the sync job)")
            price = quote.price
        # Closed sessions only: today's bar is provisional while the market is open.
        closed = [b for b in await self._prices.get_bars(series) if b.day < today]
        if not closed and not needs_quote:
            return _Outcome(_Kind.SKIPPED, "no closed history yet")
        try:
            result = evaluate(rule.condition, closed, price)
        except InsufficientDataError as exc:
            return _Outcome(_Kind.SKIPPED, f"not enough history: {exc}")

        transition = step(rule, result.triggered, now)
        if transition.send_alert:
            assert rule.id is not None
            alert = Alert(rule.id, dedupe_key(rule.id, today), now, result.facts)
            stored = await self._rules.fire(transition.rule, alert)
            return _Outcome(_Kind.FIRED if stored is not None else _Kind.ALREADY)
        if transition.rule != rule:
            await self._rules.save(transition.rule)
        return _Outcome(_Kind.NOTHING)

    async def deliver_pending(self, notifier: Notifier) -> DeliveryReport:
        report = DeliveryReport()
        for alert, rule in await self._alerts.pending():
            assert alert.id is not None
            explanation = await self._explainer(rule, alert) if self._explainer else None
            try:
                await notifier.send(rule.owner_id, format_alert(rule, alert, self._tz, explanation))
            except NotificationError as exc:
                log.warning("could not deliver alert %s: %s", alert.id, exc)
                report.failed += 1
                continue
            await self._alerts.mark_delivered(alert.id, self._now())
            report.sent += 1
        return report
