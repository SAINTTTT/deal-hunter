"""Alerts: the record that a rule fired. One per (rule, session): see dedupe_key."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal


def dedupe_key(rule_id: int, session: date) -> str:
    """Deterministic key of "this rule, this trading day".

    The database has a UNIQUE constraint on it, so a retry or two workers running at
    the same time can never create (or send) the same alert twice.
    """
    return f"rule:{rule_id}:{session.isoformat()}"


@dataclass(frozen=True)
class Alert:
    rule_id: int
    dedupe_key: str
    fired_at: datetime
    facts: Mapping[str, Decimal]  # the numbers behind the decision, quoted in the message
    delivered_at: datetime | None = None  # None until Telegram accepted it
    id: int | None = None

    def __post_init__(self) -> None:
        if self.fired_at.tzinfo is None:
            raise ValueError("fired_at must be timezone-aware")
