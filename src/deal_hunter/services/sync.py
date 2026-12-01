"""Use case: copy data from a provider into our database.

One bad instrument or one provider outage must not stop the rest, so errors are
collected in a report instead of raised.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field

from deal_hunter.domain.errors import ProviderError
from deal_hunter.domain.instruments import Instrument
from deal_hunter.domain.ports import HistoryProvider, MarketDataProvider, PriceRepository

log = logging.getLogger(__name__)


@dataclass
class SyncReport:
    failed: dict[str, str] = field(default_factory=dict)  # what -> reason
    missing: list[Instrument] = field(default_factory=list)  # asked for, not returned


class HistorySyncService:
    """Daily history for any source that offers it (data912, Twelve Data, ...)."""

    def __init__(self, provider: HistoryProvider, repo: PriceRepository) -> None:
        self._provider = provider
        self._repo = repo

    async def sync_daily(self, instruments: Sequence[Instrument]) -> SyncReport:
        """One request per instrument (the sources have no batch endpoint)."""
        report = SyncReport()
        for instrument in instruments:
            try:
                await self._repo.upsert_bars(await self._provider.get_daily_bars(instrument))
            except ProviderError as exc:
                log.warning("daily sync failed for %s: %s", instrument.ticker, exc)
                report.failed[instrument.ticker] = str(exc)
        return report


class PriceSyncService:
    def __init__(
        self,
        provider: MarketDataProvider,
        repo: PriceRepository,
        universe: Sequence[Instrument],
    ) -> None:
        self._provider = provider
        self._repo = repo
        self._universe = list(universe)

    async def sync_daily(self) -> SyncReport:
        return await HistorySyncService(self._provider, self._repo).sync_daily(self._universe)

    async def sync_live(self) -> SyncReport:
        """Latest quotes for the universe, plus the CCL and MEP snapshots."""
        report = SyncReport()
        try:
            quotes = await self._provider.get_quotes(self._universe)
            await self._repo.upsert_quotes(quotes)
            found = {q.instrument for q in quotes}
            report.missing = [i for i in self._universe if i not in found]
        except ProviderError as exc:
            log.warning("quote sync failed: %s", exc)
            report.failed["quotes"] = str(exc)
        try:
            await self._repo.add_fx(await self._provider.get_fx())
        except ProviderError as exc:
            log.warning("fx sync failed: %s", exc)
            report.failed["fx"] = str(exc)
        return report
