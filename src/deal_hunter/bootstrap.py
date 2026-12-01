"""Composition root: the only place that wires concrete adapters together."""

from __future__ import annotations

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from deal_hunter.adapters.providers.data912 import Data912Provider
from deal_hunter.adapters.providers.http import RetryPolicy, TokenBucket
from deal_hunter.adapters.providers.twelvedata import TwelveDataProvider
from deal_hunter.config import Settings

DATA912_URL = "https://data912.com"
# Conservative: the real limit is unknown (no rate-limit headers, see ADR 0001).
DATA912_RATE_PER_SEC = 1.0
DATA912_BURST = 3


def build_session_factory(settings: Settings) -> async_sessionmaker[AsyncSession]:
    engine = create_async_engine(settings.db_url())
    return async_sessionmaker(engine, expire_on_commit=False)


def build_http_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=DATA912_URL,
        timeout=20.0,
        headers={"User-Agent": "deal-hunter/0.1 (personal project)"},
    )


def build_provider(client: httpx.AsyncClient) -> Data912Provider:
    return Data912Provider(
        client,
        bucket=TokenBucket(rate_per_sec=DATA912_RATE_PER_SEC, capacity=DATA912_BURST),
        retry=RetryPolicy(),
    )


TWELVEDATA_URL = "https://api.twelvedata.com"
# Free plan: 8 credits per minute. One credit per request: stay a bit under (1 every 8 s).
TWELVEDATA_RATE_PER_SEC = 1 / 8
TWELVEDATA_BURST = 1


def build_twelvedata_client(api_key: str) -> httpx.AsyncClient:
    """The key goes in a header, never in the URL (URLs end up in logs)."""
    return httpx.AsyncClient(
        base_url=TWELVEDATA_URL,
        timeout=30.0,
        headers={"Authorization": f"apikey {api_key}", "User-Agent": "deal-hunter/0.1"},
    )


def build_twelvedata_provider(client: httpx.AsyncClient) -> TwelveDataProvider:
    return TwelveDataProvider(
        client,
        bucket=TokenBucket(rate_per_sec=TWELVEDATA_RATE_PER_SEC, capacity=TWELVEDATA_BURST),
        retry=RetryPolicy(),
    )
