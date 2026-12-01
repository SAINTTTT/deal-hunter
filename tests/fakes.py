"""Test doubles shared by unit tests."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime

from deal_hunter.domain.alerts import Alert
from deal_hunter.domain.errors import NotificationError
from deal_hunter.domain.instruments import Instrument
from deal_hunter.domain.mapping import CedearUnderlying
from deal_hunter.domain.prices import Bar, FxSnapshot, Quote
from deal_hunter.domain.rules import Rule, RuleState


class InMemoryPriceRepository:
    def __init__(self) -> None:
        self.bars: dict[tuple[Instrument, object], Bar] = {}
        self.quotes: dict[Instrument, Quote] = {}
        self.fx: dict[tuple[str, object], FxSnapshot] = {}

    async def upsert_bars(self, bars: Sequence[Bar]) -> None:
        for b in bars:
            self.bars[(b.instrument, b.day)] = b

    async def get_bars(self, instrument: Instrument, limit: int | None = None) -> list[Bar]:
        found = sorted(
            (b for (i, _), b in self.bars.items() if i == instrument), key=lambda b: b.day
        )
        return found if limit is None else found[-limit:]

    async def upsert_quotes(self, quotes: Sequence[Quote]) -> None:
        for q in quotes:
            self.quotes[q.instrument] = q

    async def get_latest_quote(self, instrument: Instrument) -> Quote | None:
        return self.quotes.get(instrument)

    async def add_fx(self, snapshots: Sequence[FxSnapshot]) -> None:
        for s in snapshots:
            self.fx.setdefault((s.series, s.as_of), s)

    async def get_latest_fx(self, series: str) -> FxSnapshot | None:
        found = [s for (name, _), s in self.fx.items() if name == series]
        return max(found, key=lambda s: s.as_of, default=None)


class InMemoryRuleStore:
    """Implements both RuleRepository and AlertRepository, with the same dedupe rule."""

    def __init__(self) -> None:
        self.rules: dict[int, Rule] = {}
        self.alerts: dict[int, Alert] = {}
        self._keys: set[str] = set()

    async def add(self, rule: Rule) -> Rule:
        stored = replace(rule, id=len(self.rules) + 1)
        assert stored.id is not None
        self.rules[stored.id] = stored
        return stored

    async def get(self, rule_id: int) -> Rule | None:
        return self.rules.get(rule_id)

    async def list_for_owner(self, owner_id: int) -> list[Rule]:
        return [r for r in self.rules.values() if r.owner_id == owner_id]

    async def list_active(self) -> list[Rule]:
        return [r for r in self.rules.values() if r.state is not RuleState.MUTED]

    async def save(self, rule: Rule) -> None:
        assert rule.id is not None
        self.rules[rule.id] = rule

    async def delete(self, rule_id: int, owner_id: int) -> bool:
        rule = self.rules.get(rule_id)
        if rule is None or rule.owner_id != owner_id:
            return False
        del self.rules[rule_id]
        return True

    async def fire(self, rule: Rule, alert: Alert) -> Alert | None:
        if alert.dedupe_key in self._keys:
            return None
        self._keys.add(alert.dedupe_key)
        await self.save(rule)
        stored = replace(alert, id=len(self.alerts) + 1)
        assert stored.id is not None
        self.alerts[stored.id] = stored
        return stored

    async def pending(self) -> list[tuple[Alert, Rule]]:
        return [(a, self.rules[a.rule_id]) for a in self.alerts.values() if a.delivered_at is None]

    async def mark_delivered(self, alert_id: int, at: datetime) -> None:
        self.alerts[alert_id] = replace(self.alerts[alert_id], delivered_at=at)


class InMemoryMappingRepository:
    def __init__(self, mappings: Sequence[CedearUnderlying] = ()) -> None:
        self.mappings = list(mappings)

    async def add(self, mapping: CedearUnderlying) -> None:
        self.mappings.append(mapping)

    async def list_all(self) -> list[CedearUnderlying]:
        return list(self.mappings)


class FakeNotifier:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.sent: list[tuple[int, str]] = []

    async def send(self, chat_id: int, text: str) -> None:
        if self.fail:
            raise NotificationError("telegram is down")
        self.sent.append((chat_id, text))
