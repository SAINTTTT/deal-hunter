"""Price value objects. Money is Decimal, never float."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from deal_hunter.domain.instruments import Instrument

FX_SERIES = frozenset({"ccl", "mep"})


@dataclass(frozen=True)
class Bar:
    """One daily OHLCV bar."""

    instrument: Instrument
    day: date
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal

    def __post_init__(self) -> None:
        for name in ("open", "high", "low", "close"):
            if getattr(self, name) <= 0:
                raise ValueError(f"{name} must be positive")
        if self.low > self.high:
            raise ValueError("low must not be above high")


@dataclass(frozen=True)
class Quote:
    """Latest known price of an instrument at a point in time."""

    instrument: Instrument
    price: Decimal
    as_of: datetime

    def __post_init__(self) -> None:
        if self.as_of.tzinfo is None:
            raise ValueError("as_of must be timezone-aware")
        if self.price <= 0:
            raise ValueError("price must be positive")


@dataclass(frozen=True)
class FxSnapshot:
    """Value of a dollar series (CCL or MEP) at a point in time.

    The data source has no history for these, so we build our own series.
    """

    series: str
    value: Decimal
    as_of: datetime

    def __post_init__(self) -> None:
        if self.series not in FX_SERIES:
            raise ValueError(f"unknown series {self.series!r}, expected one of {sorted(FX_SERIES)}")
        if self.as_of.tzinfo is None:
            raise ValueError("as_of must be timezone-aware")
        if self.value <= 0:
            raise ValueError("value must be positive")
