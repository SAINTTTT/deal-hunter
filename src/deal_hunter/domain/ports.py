"""Interfaces the domain needs. Adapters implement them; the domain never imports adapters."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from deal_hunter.domain.instruments import Instrument
from deal_hunter.domain.prices import Bar, FxSnapshot, Quote


class MarketDataProvider(Protocol):
    async def get_quotes(self, instruments: Sequence[Instrument]) -> list[Quote]:
        """Latest price of each instrument.

        Instruments the source does not know are left out of the result (the caller
        compares and decides). A failing source raises, it never returns "nothing".
        """
        ...

    async def get_daily_bars(self, instrument: Instrument) -> list[Bar]:
        """Daily history, oldest first. Raises if the source has no history for it."""
        ...

    async def get_fx(self) -> list[FxSnapshot]:
        """Current CCL and MEP dollar."""
        ...
