"""Conditions <-> JSON for the `rules.condition` column.

Decimals are stored as strings (JSON numbers would turn them into floats). Loading goes
through the dataclass constructors again, so bad stored data fails the same validation.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from deal_hunter.domain.rules import (
    AllOf,
    Condition,
    Direction,
    DropFromHigh,
    PctChange,
    PriceBelow,
    Rsi,
    SimpleCondition,
)


def condition_to_json(c: Condition) -> dict[str, Any]:
    if isinstance(c, AllOf):
        return {"type": "all_of", "conditions": [_simple_to_json(p) for p in c.conditions]}
    return _simple_to_json(c)


def _simple_to_json(c: SimpleCondition) -> dict[str, Any]:
    match c:
        case PriceBelow():
            return {"type": "price_below", "threshold": str(c.threshold)}
        case DropFromHigh():
            return {
                "type": "drop_from_high",
                "percent": str(c.percent),
                "window_days": c.window_days,
            }
        case Rsi():
            return {
                "type": "rsi",
                "direction": c.direction.value,
                "threshold": str(c.threshold),
                "period": c.period,
            }
        case PctChange():
            return {
                "type": "pct_change",
                "direction": c.direction.value,
                "percent": str(c.percent),
                "window_days": c.window_days,
            }


def condition_from_json(data: dict[str, Any]) -> Condition:
    if data.get("type") == "all_of":
        # Parts go through the simple loader: a nested all_of is "unknown" there, and the
        # AllOf constructor checks the count and the repeated types again.
        return AllOf(tuple(_simple_from_json(p) for p in data["conditions"]))
    return _simple_from_json(data)


def _simple_from_json(data: dict[str, Any]) -> SimpleCondition:
    kind = data.get("type")
    match kind:
        case "price_below":
            return PriceBelow(Decimal(data["threshold"]))
        case "drop_from_high":
            return DropFromHigh(Decimal(data["percent"]), int(data["window_days"]))
        case "rsi":
            return Rsi(
                Direction(data["direction"]), Decimal(data["threshold"]), int(data["period"])
            )
        case "pct_change":
            return PctChange(
                Direction(data["direction"]), Decimal(data["percent"]), int(data["window_days"])
            )
        case _:
            raise ValueError(f"unknown condition type {kind!r}")
