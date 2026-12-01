"""Test doubles shared by unit tests."""

from __future__ import annotations

from collections.abc import Sequence

from deal_hunter.domain.instruments import Instrument
from deal_hunter.domain.prices import Bar, FxSnapshot, Quote


class InMemoryPriceRepository:
    def __init__(self) -> None:
        self.bars: dict[tuple[Instrument, object], Bar] = {}
        self.quotes: dict[Instrument, Quote] = {}
        self.fx: dict[tuple[str, object], FxSnapshot] = {}

    async def upsert_bars(self, bars: Sequence[Bar]) -> None:
        for b in bars:
            self.bars[(b.instrument, b.day)] = b

    async def get_bars(self, instrument: Instrument, limit: int | None = None) -> list[Bar]:
        found = sorted(
            (b for (i, _), b in self.bars.items() if i == instrument), key=lambda b: b.day
        )
        return found if limit is None else found[-limit:]

    async def upsert_quotes(self, quotes: Sequence[Quote]) -> None:
        for q in quotes:
            self.quotes[q.instrument] = q

    async def get_latest_quote(self, instrument: Instrument) -> Quote | None:
        return self.quotes.get(instrument)

    async def add_fx(self, snapshots: Sequence[FxSnapshot]) -> None:
        for s in snapshots:
            self.fx.setdefault((s.series, s.as_of), s)

    async def get_latest_fx(self, series: str) -> FxSnapshot | None:
        found = [s for (name, _), s in self.fx.items() if name == series]
        return max(found, key=lambda s: s.as_of, default=None)
