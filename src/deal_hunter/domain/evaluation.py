"""Decide if a condition is true for the given data. Pure: no clock, no I/O.

The result also carries the numbers behind the decision ("facts"), so alert texts
can quote them. Nothing else, and never an LLM, decides if an alert fires.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from deal_hunter.domain.indicators import drop_from_high_pct, high_in_window, pct_change, rsi
from deal_hunter.domain.prices import Bar
from deal_hunter.domain.rules import (
    AllOf,
    Condition,
    Direction,
    DropFromHigh,
    PctChange,
    PriceBelow,
    Rsi,
)


@dataclass(frozen=True)
class Evaluation:
    triggered: bool
    facts: dict[str, Decimal]


def evaluate(condition: Condition, bars: Sequence[Bar], price: Decimal | None) -> Evaluation:
    """`bars`: closed daily bars, oldest first. `price`: live price, used only by PriceBelow.

    Raises InsufficientDataError when the history is too short for the condition.
    """
    match condition:
        case AllOf(conditions=conditions):
            # No short circuit: every part is evaluated, so missing history in ANY part is
            # reported (InsufficientDataError) instead of hidden by an earlier false part.
            results = [evaluate(c, bars, price) for c in conditions]
            facts: dict[str, Decimal] = {}
            for r in results:
                facts.update(r.facts)
            return Evaluation(all(r.triggered for r in results), facts)
        case PriceBelow(threshold=threshold):
            current = price if price is not None else bars[-1].close
            return Evaluation(current < threshold, {"price": current, "threshold": threshold})
        case DropFromHigh(percent=percent, window_days=days):
            drop = drop_from_high_pct(bars, days)
            high_facts = {"high": high_in_window(bars, days), "last_close": bars[-1].close}
            return Evaluation(drop >= percent, {**high_facts, "drop_pct": drop})
        case Rsi(direction=direction, threshold=threshold, period=period):
            value = rsi(bars, period)
            hit = value < threshold if direction is Direction.BELOW else value > threshold
            return Evaluation(hit, {"rsi": value})
        case PctChange(direction=direction, percent=percent, window_days=days):
            change = pct_change(bars, days)
            hit = change <= -percent if direction is Direction.BELOW else change >= percent
            return Evaluation(hit, {"change_pct": change})
