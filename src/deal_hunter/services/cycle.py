"""One worker cycle: sync prices, evaluate rules, deliver alerts.

Each stage is isolated: if one crashes, the rest still run. In particular, alerts
recorded by an earlier run are delivered even when today's sync or evaluation fails.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, tzinfo

from deal_hunter.domain.instruments import Instrument
from deal_hunter.domain.mapping import CedearUnderlying, underlying_for
from deal_hunter.domain.ports import MappingRepository, Notifier, RuleRepository
from deal_hunter.domain.rules import Basis, Rule, RuleState
from deal_hunter.services.evaluation import DeliveryReport, EvalReport, EvaluationService
from deal_hunter.services.sync import HistorySyncService, PriceSyncService, SyncReport

log = logging.getLogger(__name__)


def needed_underlyings(
    rules: Sequence[Rule], mappings: Sequence[CedearUnderlying], today: date
) -> list[Instrument]:
    """US stocks whose history we must download: the ones active USD rules refer to."""
    wanted: list[Instrument] = []
    for rule in rules:
        if rule.basis is not Basis.UNDERLYING_USD or rule.state is RuleState.MUTED:
            continue
        mapping = underlying_for(mappings, rule.instrument, today)
        if mapping is not None and mapping.underlying not in wanted:
            wanted.append(mapping.underlying)
    return wanted


@dataclass
class CycleReport:
    sync_daily: SyncReport = field(default_factory=SyncReport)
    sync_live: SyncReport = field(default_factory=SyncReport)
    sync_us: SyncReport = field(default_factory=SyncReport)
    evaluation: EvalReport = field(default_factory=EvalReport)
    delivery: DeliveryReport = field(default_factory=DeliveryReport)
    errors: list[str] = field(default_factory=list)  # unexpected crashes, by stage


class Cycle:
    def __init__(
        self,
        price_sync: PriceSyncService,
        us_sync: HistorySyncService | None,
        rules: RuleRepository,
        mappings: MappingRepository,
        evaluation: EvaluationService,
        notifier: Notifier,
        now: Callable[[], datetime],
        tz: tzinfo,
    ) -> None:
        self._price_sync = price_sync
        self._us_sync = us_sync  # None when there is no Twelve Data key
        self._rules = rules
        self._mappings = mappings
        self._evaluation = evaluation
        self._notifier = notifier
        self._now = now
        self._tz = tz

    async def run(self) -> CycleReport:
        report = CycleReport()

        async def stage(name: str, work):  # type: ignore[no-untyped-def]
            try:
                return await work()
            except Exception as exc:  # a crash in one stage must not stop the others
                log.exception("stage %s crashed", name)
                report.errors.append(f"{name}: {type(exc).__name__}: {exc}")
                return None

        report.sync_daily = await stage("sync_daily", self._price_sync.sync_daily) or SyncReport()
        report.sync_live = await stage("sync_live", self._price_sync.sync_live) or SyncReport()
        report.sync_us = await stage("sync_us", self._sync_us) or SyncReport()
        report.evaluation = await stage("evaluate", self._evaluation.evaluate_all) or EvalReport()
        report.delivery = (
            await stage("deliver", lambda: self._evaluation.deliver_pending(self._notifier))
            or DeliveryReport()
        )
        return report

    async def _sync_us(self) -> SyncReport:
        if self._us_sync is None:
            return SyncReport()
        today = self._now().astimezone(self._tz).date()
        wanted = needed_underlyings(
            await self._rules.list_active(), await self._mappings.list_all(), today
        )
        return await self._us_sync.sync_daily(wanted)
