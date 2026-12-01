"""Alert rules. Pure domain: a rule says WHAT to watch, never how data is fetched."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from deal_hunter.domain.instruments import Instrument, Kind


class Basis(StrEnum):
    ARS = "ars"  # the price in pesos (CEDEAR or local stock)
    UNDERLYING_USD = "underlying_usd"  # the US stock behind a CEDEAR, in dollars


class RuleState(StrEnum):
    ARMED = "armed"  # watching
    FIRED = "fired"  # alert sent, condition still true
    RESOLVED = "resolved"  # condition went back to false, waiting for the cooldown
    MUTED = "muted"  # paused by the user


class Direction(StrEnum):
    ABOVE = "above"
    BELOW = "below"


def _num(value: Decimal) -> str:
    """10000 -> '10,000', 12.5 -> '12.50'."""
    return f"{value:,.0f}" if value == value.to_integral() else f"{value:,.2f}"


def _pct(value: Decimal) -> str:
    return format(value.normalize(), "f")


@dataclass(frozen=True)
class PriceBelow:
    threshold: Decimal

    def __post_init__(self) -> None:
        if self.threshold <= 0:
            raise ValueError("threshold must be positive")

    def describe(self) -> str:
        return f"price below {_num(self.threshold)}"


@dataclass(frozen=True)
class DropFromHigh:
    """The last close is at least `percent` below the highest close of the last N days."""

    percent: Decimal
    window_days: int

    def __post_init__(self) -> None:
        if not Decimal(0) < self.percent <= Decimal(100):
            raise ValueError("percent must be in (0, 100]")
        if self.window_days < 1:
            raise ValueError("window_days must be at least 1")

    def describe(self) -> str:
        return f"falls {_pct(self.percent)}% from its {self.window_days}-day high"


@dataclass(frozen=True)
class Rsi:
    direction: Direction
    threshold: Decimal
    period: int = 14

    def __post_init__(self) -> None:
        if not Decimal(0) <= self.threshold <= Decimal(100):
            raise ValueError("RSI threshold must be in [0, 100]")
        if self.period < 2:
            raise ValueError("RSI period must be at least 2")

    def describe(self) -> str:
        return f"RSI({self.period}) {self.direction.value} {_pct(self.threshold)}"


@dataclass(frozen=True)
class PctChange:
    """The last close moved at least `percent` over the last N days (down for BELOW)."""

    direction: Direction
    percent: Decimal
    window_days: int

    def __post_init__(self) -> None:
        if self.percent <= 0:
            raise ValueError("percent must be positive")
        if self.window_days < 1:
            raise ValueError("window_days must be at least 1")

    def describe(self) -> str:
        verb = "rises" if self.direction is Direction.ABOVE else "falls"
        return f"{verb} {_pct(self.percent)}% over {self.window_days} days"


SimpleCondition = PriceBelow | DropFromHigh | Rsi | PctChange
_SIMPLE_TYPES = (PriceBelow, DropFromHigh, Rsi, PctChange)
MAX_ALL_OF_PARTS = 3


@dataclass(frozen=True)
class AllOf:
    """Two or three simple conditions that must ALL be true (logical AND).

    No nesting, no OR, and no repeated type: this keeps the alert "facts" flat (one name
    per number) and the explanation easy to check. See ADR 0003.
    """

    conditions: tuple[SimpleCondition, ...]

    def __post_init__(self) -> None:
        if not 2 <= len(self.conditions) <= MAX_ALL_OF_PARTS:
            raise ValueError(f"a combination needs 2 to {MAX_ALL_OF_PARTS} conditions")
        if not all(isinstance(c, _SIMPLE_TYPES) for c in self.conditions):
            raise ValueError("a combination can only hold simple conditions (no nesting)")
        if len({type(c) for c in self.conditions}) != len(self.conditions):
            raise ValueError("a combination cannot repeat the same type of condition")

    def describe(self) -> str:
        return " AND ".join(c.describe() for c in self.conditions)


Condition = SimpleCondition | AllOf


def parts(condition: Condition) -> tuple[SimpleCondition, ...]:
    """The simple conditions inside a condition (itself, if it is already simple)."""
    return condition.conditions if isinstance(condition, AllOf) else (condition,)


@dataclass(frozen=True)
class Rule:
    owner_id: int  # Telegram user id
    instrument: Instrument
    condition: Condition
    basis: Basis = Basis.ARS
    cooldown_days: int = 7
    state: RuleState = RuleState.ARMED
    last_fired_at: datetime | None = None
    source_text: str | None = None  # the user's original sentence (stage 3)
    id: int | None = None

    def __post_init__(self) -> None:
        if self.basis is Basis.UNDERLYING_USD and self.instrument.kind is not Kind.CEDEAR:
            raise ValueError("only CEDEARs have an underlying stock (basis underlying_usd)")
        if self.cooldown_days < 0:
            raise ValueError("cooldown_days must not be negative")
