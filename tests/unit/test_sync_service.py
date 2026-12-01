from datetime import UTC, date, datetime

import pytest

from deal_hunter.adapters.providers.fake import FakeProvider
from deal_hunter.domain.errors import ProviderError
from deal_hunter.domain.instruments import Instrument, Kind
from deal_hunter.services.sync import PriceSyncService
from tests.fakes import InMemoryPriceRepository

GGAL = Instrument("GGAL", Kind.STOCK)
NVDA = Instrument("NVDA", Kind.CEDEAR)
GHOST = Instrument("GHOST", Kind.STOCK)  # the fake provider does not know it
NOW = datetime(2026, 11, 30, 15, 0, tzinfo=UTC)


def make(universe: list[Instrument]) -> tuple[PriceSyncService, InMemoryPriceRepository]:
    repo = InMemoryPriceRepository()
    provider = FakeProvider(today=date(2026, 11, 30), now=lambda: NOW, unknown={"GHOST"})
    return PriceSyncService(provider, repo, universe), repo


async def test_fake_provider_is_deterministic() -> None:
    a = FakeProvider(today=date(2026, 11, 30), now=lambda: NOW)
    b = FakeProvider(today=date(2026, 11, 30), now=lambda: NOW)
    assert await a.get_daily_bars(GGAL) == await b.get_daily_bars(GGAL)


async def test_sync_daily_stores_bars_for_every_instrument() -> None:
    service, repo = make([GGAL, NVDA])
    report = await service.sync_daily()
    assert report.failed == {}
    assert len(await repo.get_bars(GGAL)) > 0 and len(await repo.get_bars(NVDA)) > 0


async def test_sync_daily_twice_gives_the_same_stored_data() -> None:
    service, repo = make([GGAL])
    await service.sync_daily()
    first = await repo.get_bars(GGAL)
    await service.sync_daily()
    assert await repo.get_bars(GGAL) == first


async def test_one_failing_instrument_does_not_stop_the_others() -> None:
    service, repo = make([GHOST, GGAL])
    report = await service.sync_daily()
    assert list(report.failed) == ["GHOST"]
    assert len(await repo.get_bars(GGAL)) > 0


async def test_sync_live_stores_quotes_fx_and_reports_missing_instruments() -> None:
    service, repo = make([GGAL, GHOST])
    report = await service.sync_live()
    assert await repo.get_latest_quote(GGAL) is not None
    assert [i.ticker for i in report.missing] == ["GHOST"]
    assert await repo.get_latest_fx("ccl") is not None
    assert await repo.get_latest_fx("mep") is not None


async def test_provider_failure_in_live_sync_is_reported_not_raised() -> None:
    class Broken(FakeProvider):
        async def get_quotes(self, instruments):  # type: ignore[no-untyped-def]
            raise ProviderError("down")

    repo = InMemoryPriceRepository()
    service = PriceSyncService(Broken(today=date(2026, 11, 30), now=lambda: NOW), repo, [GGAL])
    report = await service.sync_live()
    assert "quotes" in report.failed
    assert await repo.get_latest_fx("ccl") is not None  # fx still synced


def test_fake_provider_rejects_zero_days() -> None:
    with pytest.raises(ValueError):
        FakeProvider(today=date(2026, 11, 30), days=0)
