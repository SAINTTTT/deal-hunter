"""Instruments the bot can track. Pure domain: no I/O, no framework imports."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class Kind(StrEnum):
    STOCK = "stock"  # local BYMA stock
    CEDEAR = "cedear"
    US_STOCK = "us_stock"  # the stock behind a CEDEAR, priced in USD


@dataclass(frozen=True)
class Instrument:
    ticker: str
    kind: Kind

    def __post_init__(self) -> None:
        ticker = self.ticker.strip().upper()
        if not ticker:
            raise ValueError("ticker must not be empty")
        # frozen dataclass: the normal way to normalize in __post_init__
        object.__setattr__(self, "ticker", ticker)
