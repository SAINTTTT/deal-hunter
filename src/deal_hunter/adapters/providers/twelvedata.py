"""Twelve Data adapter: daily history of US stocks (the underlying of CEDEARs).

Free plan (ADR 0001): 8 credits per minute, 800 per day, 1 credit per request, and BYMA
symbols are NOT included. So this adapter only serves US stocks.
The API key goes in the Authorization header, never in the URL: URLs end up in logs.
"""

from __future__ import annotations

from datetime import date

import httpx

from deal_hunter.adapters.providers.http import RetryPolicy, TokenBucket, send_with_retry
from deal_hunter.adapters.providers.parsing import dec, expect_format
from deal_hunter.domain.errors import ProviderError
from deal_hunter.domain.instruments import Instrument, Kind
from deal_hunter.domain.prices import Bar

MAX_BARS = 5000  # one request returns the whole history, so credits do not depend on it


class TwelveDataProvider:
    def __init__(self, client: httpx.AsyncClient, bucket: TokenBucket, retry: RetryPolicy) -> None:
        self._client = client
        self._bucket = bucket
        self._retry = retry

    async def get_daily_bars(self, instrument: Instrument) -> list[Bar]:
        if instrument.kind is not Kind.US_STOCK:
            raise ProviderError("twelvedata (free plan) only serves US stocks")
        params: dict[str, str | int] = {
            "symbol": instrument.ticker,
            "interval": "1day",
            "outputsize": MAX_BARS,
        }

        async def send() -> httpx.Response:
            await self._bucket.acquire()
            return await self._client.get("/time_series", params=params)

        resp = await send_with_retry(send, self._retry)
        try:
            body = resp.json()
        except ValueError as exc:
            raise ProviderError("time_series: response is not JSON") from exc
        if isinstance(body, dict) and body.get("status") == "error":
            raise ProviderError(f"time_series: {body.get('code')}: {body.get('message')}")
        with expect_format(f"time_series {instrument.ticker}"):
            values = body["values"]
            if not values:
                raise ProviderError(f"no history for {instrument.ticker}")
            bars = [
                Bar(
                    instrument=instrument,
                    day=date.fromisoformat(v["datetime"][:10]),
                    open=dec(v["open"]),
                    high=dec(v["high"]),
                    low=dec(v["low"]),
                    close=dec(v["close"]),
                    volume=dec(v.get("volume") or 0),
                )
                for v in values
            ]
        return sorted(bars, key=lambda b: b.day)
