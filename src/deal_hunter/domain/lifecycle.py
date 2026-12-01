"""Rule state machine: armed -> fired -> resolved -> armed, plus muted. Pure functions.

    armed --(condition true, cooldown over)--> fired     [send one alert]
    fired --(condition false)----------------> resolved
    resolved --(cooldown over)---------------> armed
    any --(user)--> muted --(user)--> armed

The cooldown is measured from the last time the rule fired.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from deal_hunter.domain.rules import Rule, RuleState


@dataclass(frozen=True)
class Transition:
    rule: Rule
    send_alert: bool


def _cooldown_over(rule: Rule, now: datetime) -> bool:
    if rule.last_fired_at is None:
        return True
    return now >= rule.last_fired_at + timedelta(days=rule.cooldown_days)


def step(rule: Rule, triggered: bool, now: datetime) -> Transition:
    """Apply one evaluation result to a rule."""
    state = rule.state
    if state is RuleState.MUTED:
        return Transition(rule, False)

    if state is RuleState.RESOLVED:
        if not _cooldown_over(rule, now):
            return Transition(rule, False)
        rule = replace(rule, state=RuleState.ARMED)  # re-armed, then judged below
        state = RuleState.ARMED

    if state is RuleState.FIRED:
        if triggered:
            return Transition(rule, False)
        return Transition(replace(rule, state=RuleState.RESOLVED), False)

    # ARMED
    if triggered and _cooldown_over(rule, now):
        return Transition(replace(rule, state=RuleState.FIRED, last_fired_at=now), True)
    return Transition(rule, False)


def mute(rule: Rule) -> Rule:
    return replace(rule, state=RuleState.MUTED)


def unmute(rule: Rule) -> Rule:
    return replace(rule, state=RuleState.ARMED)
