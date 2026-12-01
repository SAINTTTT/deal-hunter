from collections.abc import Sequence
from datetime import date, timedelta
from decimal import Decimal

import pytest

from deal_hunter.domain.evaluation import evaluate
from deal_hunter.domain.indicators import InsufficientDataError
from deal_hunter.domain.instruments import Instrument, Kind
from deal_hunter.domain.prices import Bar
from deal_hunter.domain.rules import Direction, DropFromHigh, PctChange, PriceBelow, Rsi

NVDA = Instrument("NVDA", Kind.CEDEAR)
START = date(2026, 1, 1)


def daily(closes: Sequence[int | str]) -> list[Bar]:
    out = []
    for i, close in enumerate(closes):
        c = Decimal(str(close))
        out.append(Bar(NVDA, START + timedelta(days=i), c, c, c, c, Decimal(1)))
    return out


D = Decimal


# ---- price below ----------------------------------------------------------------
def test_price_below_triggers_only_strictly_below_the_threshold() -> None:
    bars = daily([100])
    assert evaluate(PriceBelow(D(10000)), bars, price=D(9999)).triggered
    assert not evaluate(PriceBelow(D(10000)), bars, price=D(10000)).triggered
    assert not evaluate(PriceBelow(D(10000)), bars, price=D(10500)).triggered


def test_price_below_without_a_live_price_uses_the_last_close() -> None:
    result = evaluate(PriceBelow(D(150)), daily([200, 140]), price=None)
    assert result.triggered and result.facts["price"] == D(140)


def test_price_below_facts_carry_the_numbers_for_the_explanation() -> None:
    result = evaluate(PriceBelow(D(10000)), daily([100]), price=D(9000))
    assert result.facts == {"price": D(9000), "threshold": D(10000)}


# ---- drop from high -----------------------------------------------------------------
def test_drop_from_high_triggers_at_or_beyond_the_percentage() -> None:
    rule = DropFromHigh(D(10), 8)
    assert evaluate(rule, daily([100] * 9 + [90]), price=None).triggered  # exactly 10%
    assert not evaluate(rule, daily([100] * 9 + ["90.1"]), price=None).triggered


def test_drop_from_high_facts() -> None:
    facts = evaluate(DropFromHigh(D(10), 8), daily([100] * 9 + [85]), price=None).facts
    assert facts == {"high": D(100), "last_close": D(85), "drop_pct": D(15)}


# ---- RSI -----------------------------------------------------------------------------
def test_rsi_below_and_above() -> None:
    falling, rising = daily([5, 4, 3, 2, 1]), daily([1, 2, 3, 4, 5])  # RSI 0 and 100
    assert evaluate(Rsi(Direction.BELOW, D(30), period=3), falling, price=None).triggered
    assert not evaluate(Rsi(Direction.BELOW, D(30), period=3), rising, price=None).triggered
    assert evaluate(Rsi(Direction.ABOVE, D(70), period=3), rising, price=None).triggered
    assert not evaluate(Rsi(Direction.ABOVE, D(70), period=3), falling, price=None).triggered


def test_rsi_facts() -> None:
    result = evaluate(Rsi(Direction.BELOW, D(30), period=3), daily([5, 4, 3, 2, 1]), price=None)
    assert result.facts == {"rsi": D(0)}


# ---- percent change --------------------------------------------------------------------
def test_pct_change_below_means_a_fall_of_at_least_that_much() -> None:
    bars = daily([100] + [95] * 29 + [90])  # -10% over 30 days
    assert evaluate(PctChange(Direction.BELOW, D(10), 30), bars, price=None).triggered
    assert not evaluate(PctChange(Direction.BELOW, D(11), 30), bars, price=None).triggered
    assert not evaluate(PctChange(Direction.ABOVE, D(5), 30), bars, price=None).triggered


def test_pct_change_above_means_a_rise_of_at_least_that_much() -> None:
    bars = daily([100] + [105] * 29 + [110])  # +10%
    assert evaluate(PctChange(Direction.ABOVE, D(10), 30), bars, price=None).triggered


# ---- not enough data ---------------------------------------------------------------------
def test_not_enough_history_raises_instead_of_guessing() -> None:
    with pytest.raises(InsufficientDataError):
        evaluate(DropFromHigh(D(10), 90), daily([100, 90]), price=None)


# ---- AllOf ----------------------------------------------------------------------------
def test_all_of_triggers_only_when_every_part_is_true() -> None:
    from deal_hunter.domain.rules import AllOf

    bars = daily([100] * 9 + [85])  # 15% below the high, RSI 0 (falling at the end)
    both = AllOf((DropFromHigh(D(10), 8), PriceBelow(D(90))))
    assert evaluate(both, bars, price=None).triggered
    one_false = AllOf((DropFromHigh(D(10), 8), PriceBelow(D(80))))
    assert not evaluate(one_false, bars, price=None).triggered


def test_all_of_facts_merge_the_facts_of_every_part() -> None:
    from deal_hunter.domain.rules import AllOf

    bars = daily([100] * 9 + [85])
    facts = evaluate(AllOf((DropFromHigh(D(10), 8), PriceBelow(D(90)))), bars, None).facts
    assert set(facts) == {"high", "last_close", "drop_pct", "price", "threshold"}


def test_all_of_with_one_part_lacking_history_raises_instead_of_guessing() -> None:
    from deal_hunter.domain.rules import AllOf

    cond = AllOf((PriceBelow(D(90)), DropFromHigh(D(10), 90)))
    with pytest.raises(InsufficientDataError):
        evaluate(cond, daily([100] * 5), price=D(80))
