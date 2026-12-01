from datetime import UTC, datetime, timedelta
from decimal import Decimal

from deal_hunter.domain.instruments import Instrument, Kind
from deal_hunter.domain.lifecycle import mute, step, unmute
from deal_hunter.domain.rules import PriceBelow, Rule, RuleState

NOW = datetime(2026, 12, 1, 15, 0, tzinfo=UTC)
FIRED_AT = NOW - timedelta(days=10)  # older than the 7-day cooldown
RECENT = NOW - timedelta(days=2)  # inside the cooldown


def rule(
    state: RuleState = RuleState.ARMED,
    last_fired_at: datetime | None = None,
    cooldown_days: int = 7,
) -> Rule:
    return Rule(
        owner_id=1,
        instrument=Instrument("NVDA", Kind.CEDEAR),
        condition=PriceBelow(Decimal(10000)),
        state=state,
        last_fired_at=last_fired_at,
        cooldown_days=cooldown_days,
    )


def test_armed_and_not_triggered_does_nothing() -> None:
    t = step(rule(), triggered=False, now=NOW)
    assert t.rule.state is RuleState.ARMED and not t.send_alert


def test_armed_and_triggered_fires_and_asks_for_an_alert() -> None:
    t = step(rule(), triggered=True, now=NOW)
    assert t.rule.state is RuleState.FIRED
    assert t.rule.last_fired_at == NOW
    assert t.send_alert


def test_fired_and_still_true_does_not_alert_again() -> None:
    t = step(rule(RuleState.FIRED, RECENT), triggered=True, now=NOW)
    assert t.rule.state is RuleState.FIRED and not t.send_alert
    assert t.rule.last_fired_at == RECENT  # unchanged


def test_fired_and_condition_gone_becomes_resolved() -> None:
    t = step(rule(RuleState.FIRED, RECENT), triggered=False, now=NOW)
    assert t.rule.state is RuleState.RESOLVED and not t.send_alert


def test_resolved_inside_cooldown_stays_resolved_even_if_true_again() -> None:
    for triggered in (False, True):
        t = step(rule(RuleState.RESOLVED, RECENT), triggered=triggered, now=NOW)
        assert t.rule.state is RuleState.RESOLVED and not t.send_alert


def test_resolved_after_cooldown_rearms() -> None:
    t = step(rule(RuleState.RESOLVED, FIRED_AT), triggered=False, now=NOW)
    assert t.rule.state is RuleState.ARMED and not t.send_alert


def test_resolved_after_cooldown_and_true_again_fires_in_the_same_step() -> None:
    t = step(rule(RuleState.RESOLVED, FIRED_AT), triggered=True, now=NOW)
    assert t.rule.state is RuleState.FIRED and t.send_alert and t.rule.last_fired_at == NOW


def test_armed_inside_cooldown_waits_instead_of_alerting() -> None:
    # e.g. the user unmuted a rule that fired 2 days ago
    t = step(rule(RuleState.ARMED, RECENT), triggered=True, now=NOW)
    assert t.rule.state is RuleState.ARMED and not t.send_alert


def test_cooldown_boundary_is_inclusive() -> None:
    exactly = NOW - timedelta(days=7)
    t = step(rule(RuleState.ARMED, exactly), triggered=True, now=NOW)
    assert t.send_alert


def test_zero_cooldown_allows_firing_right_after_resolving() -> None:
    t = step(rule(RuleState.RESOLVED, NOW, cooldown_days=0), triggered=True, now=NOW)
    assert t.send_alert


def test_muted_rules_are_ignored() -> None:
    for triggered in (False, True):
        t = step(rule(RuleState.MUTED), triggered=triggered, now=NOW)
        assert t.rule.state is RuleState.MUTED and not t.send_alert


def test_mute_and_unmute() -> None:
    assert mute(rule()).state is RuleState.MUTED
    assert unmute(rule(RuleState.MUTED)).state is RuleState.ARMED


def test_unmute_keeps_the_cooldown_clock() -> None:
    assert unmute(rule(RuleState.MUTED, RECENT)).last_fired_at == RECENT
