"""Repository behavior against a real PostgreSQL. Run with: uv run pytest -m integration"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from deal_hunter.adapters.db.repositories import PostgresPriceRepository
from deal_hunter.domain.instruments import Instrument, Kind
from deal_hunter.domain.prices import Bar, FxSnapshot, Quote

pytestmark = pytest.mark.integration

GGAL = Instrument("GGAL", Kind.STOCK)
NVDA = Instrument("NVDA", Kind.CEDEAR)
T0 = datetime(2026, 11, 30, 15, 0, tzinfo=UTC)


def bar(inst: Instrument, day: int, close: str = "100") -> Bar:
    c = Decimal(close)
    return Bar(inst, date(2026, 11, day), c, c + 5, c - 5, c, Decimal("1000"))


async def test_upserting_the_same_bars_twice_does_not_duplicate(session_factory) -> None:  # type: ignore[no-untyped-def]
    repo = PostgresPriceRepository(session_factory)
    await repo.upsert_bars([bar(GGAL, 25), bar(GGAL, 26)])
    await repo.upsert_bars([bar(GGAL, 25), bar(GGAL, 26)])  # a retry or a double worker run
    assert len(await repo.get_bars(GGAL)) == 2


async def test_a_revised_bar_updates_the_stored_one(session_factory) -> None:  # type: ignore[no-untyped-def]
    repo = PostgresPriceRepository(session_factory)
    await repo.upsert_bars([bar(GGAL, 27, close="100")])  # provisional (intraday)
    await repo.upsert_bars([bar(GGAL, 27, close="110")])  # final close
    (stored,) = await repo.get_bars(GGAL)
    assert stored.close == Decimal("110")


async def test_bars_come_back_oldest_first_and_limit_keeps_the_latest(session_factory) -> None:  # type: ignore[no-untyped-def]
    repo = PostgresPriceRepository(session_factory)
    await repo.upsert_bars([bar(GGAL, d) for d in (27, 25, 26)])
    assert [b.day.day for b in await repo.get_bars(GGAL)] == [25, 26, 27]
    assert [b.day.day for b in await repo.get_bars(GGAL, limit=2)] == [26, 27]


async def test_bars_are_kept_per_instrument(session_factory) -> None:  # type: ignore[no-untyped-def]
    repo = PostgresPriceRepository(session_factory)
    await repo.upsert_bars([bar(GGAL, 25), bar(NVDA, 25, close="9000")])
    assert (await repo.get_bars(NVDA))[0].close == Decimal("9000")
    assert await repo.get_bars(Instrument("PAMP", Kind.STOCK)) == []


async def test_latest_quote_is_replaced_not_accumulated(session_factory) -> None:  # type: ignore[no-untyped-def]
    repo = PostgresPriceRepository(session_factory)
    assert await repo.get_latest_quote(GGAL) is None
    await repo.upsert_quotes([Quote(GGAL, Decimal("5000"), T0)])
    later = datetime(2026, 11, 30, 18, 0, tzinfo=UTC)
    await repo.upsert_quotes([Quote(GGAL, Decimal("5100.5"), later)])
    quote = await repo.get_latest_quote(GGAL)
    assert quote is not None and quote.price == Decimal("5100.5") and quote.as_of == later


async def test_fx_snapshots_build_a_series_and_ignore_exact_duplicates(session_factory) -> None:  # type: ignore[no-untyped-def]
    repo = PostgresPriceRepository(session_factory)
    snap = FxSnapshot("ccl", Decimal("1746.4"), T0)
    await repo.add_fx([snap])
    await repo.add_fx([snap])  # same series and time: no error, no duplicate
    newer = FxSnapshot("ccl", Decimal("1750.0"), datetime(2026, 12, 1, 15, 0, tzinfo=UTC))
    await repo.add_fx([newer])
    latest = await repo.get_latest_fx("ccl")
    assert latest is not None and latest.value == Decimal("1750.0")
    assert await repo.get_latest_fx("mep") is None


async def test_a_long_history_is_stored_in_batches(session_factory) -> None:  # type: ignore[no-untyped-def]
    # A 25-year history (6000+ bars) exceeds PostgreSQL's 32767 parameters per statement.
    repo = PostgresPriceRepository(session_factory)
    start = date(2000, 1, 1)
    bars = [
        Bar(
            GGAL,
            start + timedelta(days=i),
            Decimal(10),
            Decimal(12),
            Decimal(9),
            Decimal(11),
            Decimal(1),
        )
        for i in range(6500)
    ]
    await repo.upsert_bars(bars)
    assert len(await repo.get_bars(GGAL)) == 6500
