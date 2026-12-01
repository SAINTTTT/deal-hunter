"""Load the CEDEAR -> underlying mappings we have verified. Safe to run many times.

    uv run --env-file .env python -m deal_hunter.seed

Only ratios that were checked against live data are listed. On 2026-11-30 the implied
ratio (US price x CCL / CEDEAR price) was 20.0 for AAPL and 23.9 for NVDA. Others are NOT
guessed: add a mapping only after checking its ratio, or the "usd" rules will be wrong.
"""

from __future__ import annotations

import asyncio
from datetime import date
from decimal import Decimal

from deal_hunter.adapters.db.rule_repository import PostgresMappingRepository
from deal_hunter.bootstrap import build_session_factory
from deal_hunter.config import Settings
from deal_hunter.domain.instruments import Instrument, Kind
from deal_hunter.domain.mapping import CedearUnderlying

VERIFIED_ON = date(2026, 11, 30)  # "valid from" = the first day we know the ratio holds

KNOWN_MAPPINGS = [
    CedearUnderlying(
        Instrument(t, Kind.CEDEAR), Instrument(t, Kind.US_STOCK), Decimal(ratio), VERIFIED_ON
    )
    for t, ratio in (("AAPL", 20), ("NVDA", 24))
]


async def run() -> None:
    repo = PostgresMappingRepository(build_session_factory(Settings()))  # type: ignore[call-arg]
    for mapping in KNOWN_MAPPINGS:
        await repo.add(mapping)
        print(f"{mapping.cedear.ticker}: ratio {mapping.ratio} from {mapping.valid_from}")


if __name__ == "__main__":
    asyncio.run(run())
