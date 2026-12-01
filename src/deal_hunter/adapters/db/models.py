"""SQLAlchemy tables. Persistence detail: the domain does not know these classes."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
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


class RuleRow(Base):
    __tablename__ = "rules"

    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(BigInteger)  # Telegram ids can exceed 32 bits
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id"))
    basis: Mapped[str] = mapped_column(String(20))
    condition: Mapped[dict[str, Any]] = mapped_column(JSONB)
    cooldown_days: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(10))
    last_fired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source_text: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AlertRow(Base):
    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(primary_key=True)
    rule_id: Mapped[int] = mapped_column(ForeignKey("rules.id", ondelete="CASCADE"))
    # UNIQUE: the database itself guarantees "one alert per rule and session".
    dedupe_key: Mapped[str] = mapped_column(String(80), unique=True)
    fired_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    facts: Mapped[dict[str, str]] = mapped_column(JSONB)  # Decimals as strings
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CedearUnderlyingRow(Base):
    __tablename__ = "cedear_underlying"
    __table_args__ = (
        UniqueConstraint("cedear_instrument_id", "valid_from", name="uq_cedear_underlying_valid"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    cedear_instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id"))
    underlying_instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id"))
    ratio: Mapped[Decimal] = mapped_column(Numeric(12, 4))
    valid_from: Mapped[date] = mapped_column(Date)
