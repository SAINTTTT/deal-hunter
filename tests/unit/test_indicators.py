"""Indicators on daily bars. Expected values are worked out by hand in the comments."""

from collections.abc import Sequence
from datetime import date, timedelta
from decimal import Decimal

import pytest

from deal_hunter.domain.indicators import (
    InsufficientDataError,
    drop_from_high_pct,
    high_in_window,
    pct_change,
    rsi,
)
from deal_hunter.domain.instruments import Instrument, Kind
from deal_hunter.domain.prices import Bar

NVDA = Instrument("NVDA", Kind.CEDEAR)
START = date(2026, 1, 1)


def bar(day: date, close: int | str) -> Bar:
    c = Decimal(str(close))
    return Bar(NVDA, day, c, c, c, c, Decimal(1))


def daily(closes: Sequence[int | str]) -> list[Bar]:
    """One bar per calendar day starting at START (no gaps)."""
    return [bar(START + timedelta(days=i), c) for i, c in enumerate(closes)]


# ---- RSI (Wilder) ------------------------------------------------------------
# closes 10, 11, 10, 12 with period 3: changes +1, -1, +2
#   avg gain = (1 + 0 + 2) / 3 = 1        avg loss = (0 + 1 + 0) / 3 = 1/3
#   RS = 3  ->  RSI = 100 - 100 / (1 + 3) = 75
def test_rsi_first_value_is_the_simple_average_of_the_first_period() -> None:
    assert rsi(daily([10, 11, 10, 12]), period=3) == pytest.approx(Decimal(75))


# next close 11 (change -1): Wilder smoothing
#   avg gain = (1 * 2 + 0) / 3 = 2/3      avg loss = (1/3 * 2 + 1) / 3 = 5/9
#   RS = (2/3) / (5/9) = 1.2  ->  RSI = 100 - 100 / 2.2 = 54.5454...
def test_rsi_uses_wilder_smoothing_after_the_first_period() -> None:
    assert rsi(daily([10, 11, 10, 12, 11]), period=3) == pytest.approx(
        Decimal("54.5454"), rel=Decimal("0.0001")
    )


def test_rsi_is_100_when_there_are_only_gains() -> None:
    assert rsi(daily([1, 2, 3, 4, 5]), period=3) == Decimal(100)


def test_rsi_is_0_when_there_are_only_losses() -> None:
    assert rsi(daily([5, 4, 3, 2, 1]), period=3) == Decimal(0)


def test_rsi_of_a_flat_series_is_neutral() -> None:
    assert rsi(daily([5, 5, 5, 5, 5]), period=3) == Decimal(50)


def test_rsi_needs_period_plus_one_bars() -> None:
    with pytest.raises(InsufficientDataError):
        rsi(daily([10, 11, 10]), period=3)


# ---- high in window ----------------------------------------------------------
def test_high_in_window_uses_closes_inside_the_window_only() -> None:
    # day 0 close 500 is 40 days before the last bar, outside a 30-day window
    bars = daily([500] + [100] * 20 + [120] + [100] * 19)  # 41 bars: days 0..40
    assert high_in_window(bars, days=30) == Decimal(120)


def test_high_in_window_refuses_to_guess_when_history_is_too_short() -> None:
    with pytest.raises(InsufficientDataError):
        high_in_window(daily([100] * 10), days=90)


def test_a_small_gap_at_the_start_of_the_window_is_tolerated() -> None:
    # first bar is 3 days after the window start (weekend/holiday): fine
    bars = [bar(START + timedelta(days=3 + i), 100) for i in range(31)]  # days 3..33
    assert high_in_window(bars, days=33) == Decimal(100)


# ---- percentage change over N calendar days ----------------------------------
def test_pct_change_compares_with_the_close_n_days_ago() -> None:
    bars = daily([100] + [95] * 29 + [90])  # day 0: 100, day 30: 90
    assert pct_change(bars, days=30) == Decimal(-10)


def test_pct_change_uses_the_last_bar_on_or_before_the_target_date() -> None:
    # target date is day 6 (no bar): use day 5's close
    bars = [
        bar(START, 100),
        bar(START + timedelta(days=5), 200),
        bar(START + timedelta(days=10), 220),
    ]
    assert pct_change(bars, days=4) == Decimal(10)  # 220 vs 200


def test_pct_change_needs_history_back_to_the_start_of_the_window() -> None:
    with pytest.raises(InsufficientDataError):
        pct_change(daily([100, 101, 102]), days=30)


# ---- drop from high -----------------------------------------------------------
def test_drop_from_high_pct() -> None:
    bars = daily([100] * 5 + [100, 100, 100, 100, 90])
    assert drop_from_high_pct(bars, days=8) == Decimal(10)


def test_no_drop_when_the_last_close_is_the_high() -> None:
    assert drop_from_high_pct(daily([90, 95, 100]), days=2) == Decimal(0)
