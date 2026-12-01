"""SQLAlchemy tables. Persistence detail: the domain does not know these classes."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, ForeignKey, Numeric, String, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Wide enough for CEDEAR prices in ARS and for 4 decimals of a dollar rate.
PRICE = Numeric(18, 4)


class Base(DeclarativeBase):
    pass


class InstrumentRow(Base):
    __tablename__ = "instruments"
    __table_args__ = (UniqueConstraint("ticker", "kind", name="uq_instruments_ticker_kind"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    ticker: Mapped[str] = mapped_column(String(20))
    kind: Mapped[str] = mapped_column(String(10))


class PriceBarRow(Base):
    """One daily bar. The primary key makes loading the same day twice an update."""

    __tablename__ = "price_bars"

    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id"), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    open: Mapped[Decimal] = mapped_column(PRICE)
    high: Mapped[Decimal] = mapped_column(PRICE)
    low: Mapped[Decimal] = mapped_column(PRICE)
    close: Mapped[Decimal] = mapped_column(PRICE)
    volume: Mapped[Decimal] = mapped_column(Numeric(20, 2))


class QuoteRow(Base):
    """Only the latest quote per instrument (live prices are not history)."""

    __tablename__ = "quotes"

    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id"), primary_key=True)
    price: Mapped[Decimal] = mapped_column(PRICE)
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class FxSnapshotRow(Base):
    """Our own CCL/MEP series: the data source has no history."""

    __tablename__ = "fx_snapshots"

    series: Mapped[str] = mapped_column(String(10), primary_key=True)
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    value: Mapped[Decimal] = mapped_column(PRICE)
