"""Contract tests: Twelve Data adapter against a recorded (trimmed) real response."""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from deal_hunter.adapters.providers.http import RetryPolicy, TokenBucket
from deal_hunter.adapters.providers.twelvedata import TwelveDataProvider
from deal_hunter.domain.errors import ProviderError
from deal_hunter.domain.instruments import Instrument, Kind

FIXTURES = Path(__file__).parent / "fixtures" / "twelvedata"
AAPL_US = Instrument("AAPL", Kind.US_STOCK)
API_KEY = "test-key-123"


def fixture(name: str) -> dict[str, object]:
    data: dict[str, object] = json.loads((FIXTURES / name).read_text())
    return data


def make_provider(status: int, body: object) -> tuple[TwelveDataProvider, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, json=body)

    async def no_sleep(_: float) -> None:
        return None

    client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url="https://twelvedata.test",
        headers={"Authorization": f"apikey {API_KEY}"},
    )
    provider = TwelveDataProvider(
        client,
        bucket=TokenBucket(rate_per_sec=1000, capacity=1000),
        retry=RetryPolicy(max_retries=1, sleep=no_sleep),
    )
    return provider, seen


async def test_daily_bars_are_parsed_oldest_first_as_us_stock() -> None:
    provider, _ = make_provider(200, fixture("time_series_aapl.json"))
    bars = await provider.get_daily_bars(AAPL_US)
    assert len(bars) == 6
    assert [b.day for b in bars] == sorted(b.day for b in bars)  # API sends newest first
    assert bars[-1].day == date(2026, 11, 30)
    assert bars[-1].close == Decimal("354")
    assert all(b.instrument == AAPL_US and b.high >= b.low for b in bars)


async def test_the_api_key_travels_in_a_header_never_in_the_url() -> None:
    provider, seen = make_provider(200, fixture("time_series_aapl.json"))
    await provider.get_daily_bars(AAPL_US)
    (request,) = seen
    assert API_KEY not in str(request.url)  # URLs end up in logs and error messages
    assert request.headers["Authorization"] == f"apikey {API_KEY}"
    assert request.url.params["symbol"] == "AAPL"
    assert request.url.params["interval"] == "1day"


async def test_http_error_becomes_provider_error() -> None:
    recorded = fixture("error_unknown_symbol.json")
    provider, _ = make_provider(404, recorded["body"])
    with pytest.raises(ProviderError):
        await provider.get_daily_bars(AAPL_US)


async def test_error_inside_a_200_response_becomes_provider_error() -> None:
    body = {"code": 429, "message": "run out of API credits", "status": "error"}
    provider, _ = make_provider(200, body)
    with pytest.raises(ProviderError, match="credits"):
        await provider.get_daily_bars(AAPL_US)


async def test_empty_values_is_an_error() -> None:
    provider, _ = make_provider(200, {"meta": {}, "values": [], "status": "ok"})
    with pytest.raises(ProviderError, match="no history"):
        await provider.get_daily_bars(AAPL_US)


async def test_only_us_stocks_are_served() -> None:
    provider, seen = make_provider(200, fixture("time_series_aapl.json"))
    with pytest.raises(ProviderError, match="US stocks"):
        await provider.get_daily_bars(Instrument("GGAL", Kind.STOCK))
    assert seen == []  # no credit spent


async def test_unexpected_format_becomes_provider_error() -> None:
    provider, _ = make_provider(200, {"values": [{"date": "2026-11-30"}], "status": "ok"})
    with pytest.raises(ProviderError, match="unexpected format"):
        await provider.get_daily_bars(AAPL_US)
