"""CEDEAR -> underlying US stock, with the conversion ratio over time.

Ratios change with splits, so a ratio is valid from a date and we keep the history.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from deal_hunter.domain.instruments import Instrument, Kind


@dataclass(frozen=True)
class CedearUnderlying:
    cedear: Instrument
    underlying: Instrument
    ratio: Decimal  # CEDEARs per one share of the underlying (e.g. 20 for AAPL)
    valid_from: date

    def __post_init__(self) -> None:
        if self.cedear.kind is not Kind.CEDEAR:
            raise ValueError("cedear must be a CEDEAR")
        if self.underlying.kind is not Kind.US_STOCK:
            raise ValueError("underlying must be a US stock")
        if self.ratio <= 0:
            raise ValueError("ratio must be positive")


def underlying_for(
    mappings: Sequence[CedearUnderlying], cedear: Instrument, on: date
) -> CedearUnderlying | None:
    """The mapping that was valid for `cedear` on date `on` (latest valid_from <= on)."""
    valid = [m for m in mappings if m.cedear == cedear and m.valid_from <= on]
    return max(valid, key=lambda m: m.valid_from, default=None)
