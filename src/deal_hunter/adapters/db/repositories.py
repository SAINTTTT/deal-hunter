from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from deal_hunter.adapters.db.models import FxSnapshotRow, InstrumentRow, PriceBarRow, QuoteRow
from deal_hunter.domain.instruments import Instrument
from deal_hunter.domain.prices import Bar, FxSnapshot, Quote

# 1000 rows x 7 columns = 7000 parameters, well under the 32767 limit.
BATCH_SIZE = 1000


async def ensure_instrument_ids(
    session: AsyncSession, instruments: Sequence[Instrument]
) -> dict[Instrument, int]:
    """Make sure each instrument has a row and return its id."""
    unique = set(instruments)
    if unique:
        await session.execute(
            insert(InstrumentRow)
            .values([{"ticker": i.ticker, "kind": i.kind.value} for i in unique])
            .on_conflict_do_nothing(constraint="uq_instruments_ticker_kind")
        )
    rows = (await session.execute(select(InstrumentRow))).scalars()
    wanted = {(i.ticker, i.kind.value): i for i in unique}
    return {wanted[(r.ticker, r.kind)]: r.id for r in rows if (r.ticker, r.kind) in wanted}


class PostgresPriceRepository:
    """Implements the PriceRepository port. Each public method is one transaction."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = session_factory

    @staticmethod
    async def _instrument_ids(
        session: AsyncSession, instruments: Sequence[Instrument]
    ) -> dict[Instrument, int]:
        return await ensure_instrument_ids(session, instruments)

    async def upsert_bars(self, bars: Sequence[Bar]) -> None:
        if not bars:
            return
        async with self._sessions() as session, session.begin():
            ids = await self._instrument_ids(session, [b.instrument for b in bars])
            rows = [
                {
                    "instrument_id": ids[b.instrument],
                    "day": b.day,
                    "open": b.open,
                    "high": b.high,
                    "low": b.low,
                    "close": b.close,
                    "volume": b.volume,
                }
                for b in bars
            ]
            # PostgreSQL allows at most 32767 parameters per statement: insert in batches
            # (same transaction, so it is still all-or-nothing).
            for start in range(0, len(rows), BATCH_SIZE):
                stmt = insert(PriceBarRow).values(rows[start : start + BATCH_SIZE])
                await session.execute(
                    stmt.on_conflict_do_update(
                        index_elements=["instrument_id", "day"],
                        set_={
                            c: stmt.excluded[c] for c in ("open", "high", "low", "close", "volume")
                        },
                    )
                )

    async def get_bars(self, instrument: Instrument, limit: int | None = None) -> list[Bar]:
        async with self._sessions() as session:
            query = (
                select(PriceBarRow)
                .join(InstrumentRow, InstrumentRow.id == PriceBarRow.instrument_id)
                .where(InstrumentRow.ticker == instrument.ticker)
                .where(InstrumentRow.kind == instrument.kind.value)
                .order_by(PriceBarRow.day.desc())
            )
            if limit is not None:
                query = query.limit(limit)
            rows = (await session.execute(query)).scalars().all()
        return [
            Bar(instrument, r.day, r.open, r.high, r.low, r.close, r.volume) for r in reversed(rows)
        ]

    async def upsert_quotes(self, quotes: Sequence[Quote]) -> None:
        if not quotes:
            return
        async with self._sessions() as session, session.begin():
            ids = await self._instrument_ids(session, [q.instrument for q in quotes])
            stmt = insert(QuoteRow).values(
                [
                    {"instrument_id": ids[q.instrument], "price": q.price, "as_of": q.as_of}
                    for q in quotes
                ]
            )
            await session.execute(
                stmt.on_conflict_do_update(
                    index_elements=["instrument_id"],
                    set_={"price": stmt.excluded.price, "as_of": stmt.excluded.as_of},
                )
            )

    async def get_latest_quote(self, instrument: Instrument) -> Quote | None:
        async with self._sessions() as session:
            row = (
                await session.execute(
                    select(QuoteRow)
                    .join(InstrumentRow, InstrumentRow.id == QuoteRow.instrument_id)
                    .where(InstrumentRow.ticker == instrument.ticker)
                    .where(InstrumentRow.kind == instrument.kind.value)
                )
            ).scalar_one_or_none()
        return None if row is None else Quote(instrument, row.price, row.as_of)

    async def add_fx(self, snapshots: Sequence[FxSnapshot]) -> None:
        if not snapshots:
            return
        async with self._sessions() as session, session.begin():
            await session.execute(
                insert(FxSnapshotRow)
                .values(
                    [{"series": s.series, "as_of": s.as_of, "value": s.value} for s in snapshots]
                )
                .on_conflict_do_nothing(index_elements=["series", "as_of"])
            )

    async def get_latest_fx(self, series: str) -> FxSnapshot | None:
        async with self._sessions() as session:
            row = (
                await session.execute(
                    select(FxSnapshotRow)
                    .where(FxSnapshotRow.series == series)
                    .order_by(FxSnapshotRow.as_of.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
        return None if row is None else FxSnapshot(row.series, row.value, row.as_of)
