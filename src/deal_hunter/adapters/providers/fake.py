"""Deterministic provider for tests, evals and the demo. No network, no randomness."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from deal_hunter.domain.errors import ProviderError
from deal_hunter.domain.instruments import Instrument
from deal_hunter.domain.prices import Bar, FxSnapshot, Quote


class FakeProvider:
    def __init__(
        self,
        today: date,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        days: int = 30,
        unknown: set[str] | None = None,
    ) -> None:
        if days < 1:
            raise ValueError("days must be at least 1")
        self._today = today
        self._now = now
        self._days = days
        self._unknown = unknown or set()

    def _closes(self, ticker: str) -> list[Decimal]:
        # Same ticker -> same series, always. A small zig-zag around a base price.
        seed = sum(ord(c) for c in ticker)
        base = 100 + seed % 900
        return [Decimal(base) + Decimal((i * 7 + seed) % 11 - 5) for i in range(self._days)]

    def _weekdays(self) -> list[date]:
        days: list[date] = []
        cursor = self._today
        while len(days) < self._days:
            if cursor.weekday() < 5:
                days.append(cursor)
            cursor -= timedelta(days=1)
        return sorted(days)

    async def get_daily_bars(self, instrument: Instrument) -> list[Bar]:
        if instrument.ticker in self._unknown:
            raise ProviderError(f"no history for {instrument.ticker}")
        return [
            Bar(instrument, day, c - 1, c + 2, c - 2, c, Decimal("1000"))
            for day, c in zip(self._weekdays(), self._closes(instrument.ticker), strict=True)
        ]

    async def get_quotes(self, instruments: Sequence[Instrument]) -> list[Quote]:
        at = self._now()
        return [
            Quote(i, self._closes(i.ticker)[-1], at)
            for i in instruments
            if i.ticker not in self._unknown
        ]

    async def get_fx(self) -> list[FxSnapshot]:
        at = self._now()
        return [FxSnapshot("ccl", Decimal("1750"), at), FxSnapshot("mep", Decimal("1650"), at)]
