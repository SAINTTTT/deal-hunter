"""Rules, alerts and mapping against a real PostgreSQL. Run: uv run pytest -m integration"""

import asyncio
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from deal_hunter.adapters.db.rule_repository import (
    PostgresAlertRepository,
    PostgresMappingRepository,
    PostgresRuleRepository,
)
from deal_hunter.domain.alerts import Alert, dedupe_key
from deal_hunter.domain.instruments import Instrument, Kind
from deal_hunter.domain.mapping import CedearUnderlying
from deal_hunter.domain.rules import (
    Basis,
    Direction,
    DropFromHigh,
    PriceBelow,
    Rsi,
    Rule,
    RuleState,
)

pytestmark = pytest.mark.integration

NVDA = Instrument("NVDA", Kind.CEDEAR)
GGAL = Instrument("GGAL", Kind.STOCK)
NOW = datetime(2026, 12, 1, 15, 0, tzinfo=UTC)
BIG_TELEGRAM_ID = 6_000_000_000  # real ids can exceed 32 bits


def new_rule(owner: int = BIG_TELEGRAM_ID, instrument: Instrument = NVDA, **kw: object) -> Rule:
    values: dict[str, object] = {
        "owner_id": owner,
        "instrument": instrument,
        "condition": PriceBelow(Decimal("10000.50")),
    }
    values.update(kw)
    return Rule(**values)  # type: ignore[arg-type]


async def test_a_rule_round_trips_with_its_condition_and_basis(session_factory) -> None:  # type: ignore[no-untyped-def]
    repo = PostgresRuleRepository(session_factory)
    original = new_rule(
        basis=Basis.UNDERLYING_USD,
        condition=DropFromHigh(Decimal(10), 90),
        cooldown_days=3,
        source_text="alert me if NVDA falls 10%",
    )
    stored = await repo.add(original)
    assert stored.id is not None
    loaded = await repo.get(stored.id)
    assert loaded == stored
    assert loaded is not None and loaded.condition == DropFromHigh(Decimal(10), 90)
    assert await repo.get(stored.id + 999) is None


async def test_listing_by_owner_and_active_rules(session_factory) -> None:  # type: ignore[no-untyped-def]
    repo = PostgresRuleRepository(session_factory)
    mine = await repo.add(new_rule(owner=1))
    muted = await repo.add(new_rule(owner=1, state=RuleState.MUTED))
    other = await repo.add(new_rule(owner=2, instrument=GGAL))
    assert {r.id for r in await repo.list_for_owner(1)} == {mine.id, muted.id}
    assert {r.id for r in await repo.list_active()} == {mine.id, other.id}


async def test_save_updates_state_and_last_fired_at(session_factory) -> None:  # type: ignore[no-untyped-def]
    repo = PostgresRuleRepository(session_factory)
    rule = await repo.add(new_rule())
    await repo.save(replace(rule, state=RuleState.RESOLVED, last_fired_at=NOW))
    assert rule.id is not None
    loaded = await repo.get(rule.id)
    assert loaded is not None and loaded.state is RuleState.RESOLVED and loaded.last_fired_at == NOW


async def test_only_the_owner_can_delete_a_rule(session_factory) -> None:  # type: ignore[no-untyped-def]
    repo = PostgresRuleRepository(session_factory)
    rule = await repo.add(new_rule(owner=1))
    assert rule.id is not None
    assert await repo.delete(rule.id, owner_id=2) is False
    assert await repo.get(rule.id) is not None
    assert await repo.delete(rule.id, owner_id=1) is True
    assert await repo.get(rule.id) is None


def alert_for(rule: Rule, day: int = 1) -> Alert:
    assert rule.id is not None
    return Alert(
        rule_id=rule.id,
        dedupe_key=dedupe_key(rule.id, date(2026, 12, day)),
        fired_at=NOW,
        facts={"price": Decimal("9000"), "threshold": Decimal("10000.50")},
    )


async def test_fire_stores_the_alert_and_the_new_rule_state_together(session_factory) -> None:  # type: ignore[no-untyped-def]
    rules = PostgresRuleRepository(session_factory)
    rule = await rules.add(new_rule())
    fired = replace(rule, state=RuleState.FIRED, last_fired_at=NOW)
    alert = await rules.fire(fired, alert_for(rule))
    assert alert is not None and alert.id is not None
    assert rule.id is not None
    loaded = await rules.get(rule.id)
    assert loaded is not None and loaded.state is RuleState.FIRED
    assert alert.facts["price"] == Decimal("9000")


async def test_firing_the_same_session_twice_is_ignored(session_factory) -> None:  # type: ignore[no-untyped-def]
    rules = PostgresRuleRepository(session_factory)
    alerts = PostgresAlertRepository(session_factory)
    rule = await rules.add(new_rule())
    fired = replace(rule, state=RuleState.FIRED, last_fired_at=NOW)
    assert await rules.fire(fired, alert_for(rule)) is not None
    assert await rules.fire(fired, alert_for(rule)) is None  # same dedupe_key
    assert len(await alerts.pending()) == 1
    assert await rules.fire(fired, alert_for(rule, day=2)) is not None  # next session is fine


async def test_two_workers_firing_at_once_create_exactly_one_alert(session_factory) -> None:  # type: ignore[no-untyped-def]
    rules = PostgresRuleRepository(session_factory)
    alerts = PostgresAlertRepository(session_factory)
    rule = await rules.add(new_rule())
    fired = replace(rule, state=RuleState.FIRED, last_fired_at=NOW)
    results = await asyncio.gather(*(rules.fire(fired, alert_for(rule)) for _ in range(5)))
    assert sum(r is not None for r in results) == 1
    assert len(await alerts.pending()) == 1


async def test_pending_alerts_come_with_their_rule_until_delivered(session_factory) -> None:  # type: ignore[no-untyped-def]
    rules = PostgresRuleRepository(session_factory)
    alerts = PostgresAlertRepository(session_factory)
    rule = await rules.add(new_rule(condition=Rsi(Direction.BELOW, Decimal(30))))
    stored = await rules.fire(replace(rule, state=RuleState.FIRED), alert_for(rule))
    assert stored is not None and stored.id is not None
    ((alert, its_rule),) = await alerts.pending()
    assert alert.id == stored.id and its_rule.id == rule.id
    assert its_rule.instrument == NVDA and its_rule.condition == Rsi(Direction.BELOW, Decimal(30))
    await alerts.mark_delivered(stored.id, NOW)
    assert await alerts.pending() == []


async def test_deleting_a_rule_deletes_its_alerts(session_factory) -> None:  # type: ignore[no-untyped-def]
    rules = PostgresRuleRepository(session_factory)
    alerts = PostgresAlertRepository(session_factory)
    rule = await rules.add(new_rule(owner=1))
    await rules.fire(replace(rule, state=RuleState.FIRED), alert_for(rule))
    assert rule.id is not None
    await rules.delete(rule.id, owner_id=1)
    assert await alerts.pending() == []


async def test_mapping_keeps_the_ratio_history(session_factory) -> None:  # type: ignore[no-untyped-def]
    repo = PostgresMappingRepository(session_factory)
    us = Instrument("NVDA", Kind.US_STOCK)
    await repo.add(CedearUnderlying(NVDA, us, Decimal(12), date(2025, 1, 1)))
    await repo.add(CedearUnderlying(NVDA, us, Decimal(24), date(2026, 6, 1)))
    await repo.add(CedearUnderlying(NVDA, us, Decimal(25), date(2026, 6, 1)))  # corrected ratio
    ratios = {(m.valid_from, m.ratio) for m in await repo.list_all()}
    assert ratios == {(date(2025, 1, 1), Decimal(12)), (date(2026, 6, 1), Decimal(25))}


async def test_an_all_of_rule_round_trips_through_postgres(session_factory) -> None:  # type: ignore[no-untyped-def]
    from deal_hunter.domain.rules import AllOf

    rules = PostgresRuleRepository(session_factory)
    condition = AllOf((DropFromHigh(Decimal(10), 90), Rsi(Direction.BELOW, Decimal(30))))
    saved = await rules.add(new_rule(condition=condition))
    assert saved.id is not None
    loaded = await rules.get(saved.id)
    assert loaded is not None and loaded.condition == condition
