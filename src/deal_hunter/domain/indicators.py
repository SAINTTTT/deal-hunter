"""Indicators on daily bars. Pure functions, no I/O.

All of them work on closing prices. Windows are in calendar days (so "90 days" means
about 3 months even with holidays), except RSI, whose period counts bars as usual.
They refuse to answer (InsufficientDataError) when the history does not cover the
window: a "90-day high" computed from 30 days of data would be a wrong number.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import timedelta
from decimal import Decimal

from deal_hunter.domain.prices import Bar

# Weekends and holidays leave gaps: the history may start a few days after the window does.
COVERAGE_TOLERANCE_DAYS = 5


class InsufficientDataError(ValueError):
    """Not enough history to compute the indicator reliably."""


def rsi(bars: Sequence[Bar], period: int = 14) -> Decimal:
    """Relative Strength Index, Wilder's smoothing. Result in [0, 100]."""
    if len(bars) < period + 1:
        raise InsufficientDataError(f"RSI({period}) needs {period + 1} bars, got {len(bars)}")
    changes = [bars[i].close - bars[i - 1].close for i in range(1, len(bars))]
    gains = [max(c, Decimal(0)) for c in changes]
    losses = [max(-c, Decimal(0)) for c in changes]
    avg_gain = sum(gains[:period], Decimal(0)) / period
    avg_loss = sum(losses[:period], Decimal(0)) / period
    for gain, loss in zip(gains[period:], losses[period:], strict=True):
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
    if avg_loss == 0:
        return Decimal(50) if avg_gain == 0 else Decimal(100)
    return Decimal(100) - Decimal(100) / (1 + avg_gain / avg_loss)


def _window(bars: Sequence[Bar], days: int) -> list[Bar]:
    """Bars of the last `days` calendar days (inclusive), checking the history covers them."""
    if not bars:
        raise InsufficientDataError("no bars")
    last = bars[-1].day
    start = last - timedelta(days=days)
    if bars[0].day > start + timedelta(days=COVERAGE_TOLERANCE_DAYS):
        raise InsufficientDataError(
            f"history starts {bars[0].day}, need data from about {start} for a {days}-day window"
        )
    return [b for b in bars if b.day >= start]


def high_in_window(bars: Sequence[Bar], days: int) -> Decimal:
    """Highest close in the last `days` calendar days."""
    return max(b.close for b in _window(bars, days))


def drop_from_high_pct(bars: Sequence[Bar], days: int) -> Decimal:
    """How far the last close is below the window high, in percent (0 if it is the high)."""
    high = high_in_window(bars, days)
    return (high - bars[-1].close) / high * 100


def pct_change(bars: Sequence[Bar], days: int) -> Decimal:
    """Percent change of the last close against the close `days` calendar days earlier."""
    _window(bars, days)  # coverage check
    target = bars[-1].day - timedelta(days=days)
    baseline = max((b for b in bars if b.day <= target), key=lambda b: b.day, default=None)
    if baseline is None or (target - baseline.day).days > COVERAGE_TOLERANCE_DAYS:
        raise InsufficientDataError(f"no bar close to {target} to compare against")
    return (bars[-1].close - baseline.close) / baseline.close * 100
