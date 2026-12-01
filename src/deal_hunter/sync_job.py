"""Run one sync (daily history + live quotes + dollar) and print what happened.

uv run --env-file .env python -m deal_hunter.sync_job
"""

from __future__ import annotations

import asyncio
import logging

from deal_hunter.adapters.db.repositories import PostgresPriceRepository
from deal_hunter.bootstrap import build_http_client, build_provider, build_session_factory
from deal_hunter.config import Settings
from deal_hunter.services.sync import PriceSyncService


async def run() -> int:
    settings = Settings()  # type: ignore[call-arg]
    repo = PostgresPriceRepository(build_session_factory(settings))
    async with build_http_client() as client:
        service = PriceSyncService(build_provider(client), repo, settings.instruments())
        daily = await service.sync_daily()
        live = await service.sync_live()
    failed = {**daily.failed, **live.failed}
    print(f"daily failed: {daily.failed or 'none'}")
    missing = [i.ticker for i in live.missing] or "none"
    print(f"live failed: {live.failed or 'none'}; missing: {missing}")
    return 1 if failed else 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    raise SystemExit(asyncio.run(run()))
