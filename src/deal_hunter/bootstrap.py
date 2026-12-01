"""Composition root: the only place that wires concrete adapters together."""

from __future__ import annotations

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from deal_hunter.adapters.llm.gemini import BASE_URL as GEMINI_URL
from deal_hunter.adapters.llm.gemini import GeminiClient
from deal_hunter.adapters.llm.limited import DailyLimitedLlm
from deal_hunter.adapters.providers.data912 import Data912Provider
from deal_hunter.adapters.providers.http import RetryPolicy, TokenBucket
from deal_hunter.adapters.providers.twelvedata import TwelveDataProvider
from deal_hunter.config import Settings
from deal_hunter.domain.ports import LlmClient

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


# Free tier: 15 requests per minute. We stay far under it: one every 5 s, burst of 3.
GEMINI_RATE_PER_SEC = 0.2
GEMINI_BURST = 3
# Every attempt spends quota (also 4xx/5xx), so only one retry.
GEMINI_MAX_RETRIES = 1


def build_llm(settings: Settings) -> LlmClient | None:
    """Return the language model client, or None when natural language rules are off."""
    provider = settings.llm_provider.strip().lower()
    if not provider:
        return None
    if provider != "gemini":
        raise ValueError(f"unknown LLM_PROVIDER {provider!r}, supported: gemini")
    if not settings.llm_model:
        raise ValueError("LLM_MODEL is required when LLM_PROVIDER is set")
    if settings.gemini_api_key is None:
        raise ValueError("GEMINI_API_KEY is required when LLM_PROVIDER=gemini")
    http = httpx.AsyncClient(
        base_url=GEMINI_URL, timeout=30.0, headers={"User-Agent": "deal-hunter/0.1"}
    )
    gemini = GeminiClient(
        http,
        api_key=settings.gemini_api_key.get_secret_value(),
        model=settings.llm_model,
        bucket=TokenBucket(rate_per_sec=GEMINI_RATE_PER_SEC, capacity=GEMINI_BURST),
        retry=RetryPolicy(max_retries=GEMINI_MAX_RETRIES),
    )
    return DailyLimitedLlm(gemini, settings.llm_daily_call_limit, settings.tzinfo())
