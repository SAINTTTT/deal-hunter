"""Contract tests: data912 adapter against recorded (trimmed) real responses.

If data912 changes its format, re-record the fixtures and these tests tell us what broke.
"""

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from deal_hunter.adapters.providers.data912 import Data912Provider
from deal_hunter.adapters.providers.http import RetryPolicy, TokenBucket
from deal_hunter.domain.errors import ProviderError
from deal_hunter.domain.instruments import Instrument, Kind

FIXTURES = Path(__file__).parent / "fixtures" / "data912"
NOW = datetime(2026, 11, 30, 15, 0, tzinfo=UTC)


def fixture(name: str) -> object:
    return json.loads((FIXTURES / name).read_text())


def make_provider(routes: dict[str, object | int]) -> tuple[Data912Provider, list[str]]:
    """Fake server: path -> JSON body (or an int status code with empty body)."""
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        body = routes[request.url.path]
        if isinstance(body, int):
            return httpx.Response(body)
        return httpx.Response(200, json=body)

    async def no_sleep(_: float) -> None:
        return None

    client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://data912.test"
    )
    provider = Data912Provider(
        client,
        bucket=TokenBucket(rate_per_sec=1000, capacity=1000),
        retry=RetryPolicy(max_retries=1, sleep=no_sleep),
        now=lambda: NOW,
    )
    return provider, seen


async def test_quotes_are_parsed_per_panel_and_use_fetch_time() -> None:
    provider, seen = make_provider(
        {
            "/live/arg_stocks": fixture("live_arg_stocks.json"),
            "/live/arg_cedears": fixture("live_arg_cedears.json"),
        }
    )
    ggal, nvda = Instrument("GGAL", Kind.STOCK), Instrument("NVDA", Kind.CEDEAR)
    quotes = await provider.get_quotes([ggal, nvda])
    by_ticker = {q.instrument.ticker: q for q in quotes}
    assert set(by_ticker) == {"GGAL", "NVDA"}
    assert isinstance(by_ticker["GGAL"].price, Decimal) and by_ticker["GGAL"].price > 0
    assert by_ticker["NVDA"].as_of == NOW  # the API has no trade time: we use fetch time
    assert sorted(seen) == ["/live/arg_cedears", "/live/arg_stocks"]  # one call per panel


async def test_unknown_ticker_is_missing_from_quotes_not_an_error() -> None:
    provider, _ = make_provider({"/live/arg_stocks": fixture("live_arg_stocks.json")})
    quotes = await provider.get_quotes(
        [Instrument("GGAL", Kind.STOCK), Instrument("ZZZZ", Kind.STOCK)]
    )
    assert [q.instrument.ticker for q in quotes] == ["GGAL"]


async def test_empty_live_panel_is_an_error() -> None:
    # Lesson from BYMA in the spike: HTTP 200 with no data must not look like "no prices".
    provider, _ = make_provider({"/live/arg_stocks": []})
    with pytest.raises(ProviderError, match="empty"):
        await provider.get_quotes([Instrument("GGAL", Kind.STOCK)])


async def test_daily_bars_are_parsed_in_date_order() -> None:
    provider, seen = make_provider(
        {"/historical/cedears/NVDA": fixture("historical_cedears_nvda.json")}
    )
    bars = await provider.get_daily_bars(Instrument("NVDA", Kind.CEDEAR))
    assert seen == ["/historical/cedears/NVDA"]
    assert len(bars) == 6
    assert [b.day for b in bars] == sorted(b.day for b in bars)
    assert bars[0].day == date(2026, 11, 20)
    assert bars[0].high >= bars[0].low


async def test_unknown_history_ticker_is_an_error() -> None:
    provider, _ = make_provider({"/historical/stocks/ZZZZ": fixture("error_unknown_ticker.json")})
    with pytest.raises(ProviderError, match="no history"):
        await provider.get_daily_bars(Instrument("ZZZZ", Kind.STOCK))


async def test_fx_snapshots_use_median_of_most_traded_tickers() -> None:
    provider, _ = make_provider(
        {"/live/ccl": fixture("live_ccl.json"), "/live/mep": fixture("live_mep.json")}
    )
    snaps = {s.series: s for s in await provider.get_fx()}
    assert set(snaps) == {"ccl", "mep"}
    assert snaps["ccl"].value > snaps["mep"].value > 0  # CCL is above MEP in the recorded data
    assert snaps["ccl"].as_of == NOW


async def test_server_error_becomes_provider_error_after_retries() -> None:
    provider, seen = make_provider({"/live/arg_stocks": 503})
    with pytest.raises(ProviderError):
        await provider.get_quotes([Instrument("GGAL", Kind.STOCK)])
    assert len(seen) == 2  # 1 try + 1 retry (max_retries=1 in this test)


async def test_unexpected_format_becomes_provider_error_not_keyerror() -> None:
    provider, _ = make_provider({"/live/arg_stocks": [{"ticker": "GGAL", "last": 5000}]})
    with pytest.raises(ProviderError, match="unexpected format"):
        await provider.get_quotes([Instrument("GGAL", Kind.STOCK)])


def _history_rows(n: int) -> list[dict[str, object]]:
    return [
        {"date": f"2026-11-{d:02d}", "o": 10.0, "h": 11.0, "l": 9.0, "c": 10.5, "v": 5.0}
        for d in range(1, n + 1)
    ]


async def test_a_single_dirty_bar_is_skipped_and_logged_not_fatal(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Real case found in the first smoke test: GGAL 2012-03-30 has low > high.
    rows = _history_rows(25)
    rows[3]["l"], rows[3]["h"] = 12.0, 11.0
    provider, _ = make_provider({"/historical/stocks/GGAL": rows})
    bars = await provider.get_daily_bars(Instrument("GGAL", Kind.STOCK))
    assert len(bars) == 24
    assert date(2026, 11, 4) not in {b.day for b in bars}
    assert "skipped 1 invalid bar" in caplog.text


async def test_too_many_dirty_bars_means_the_source_is_broken() -> None:
    rows = _history_rows(20)
    for r in rows[:5]:  # 25% invalid
        r["l"], r["h"] = 12.0, 11.0
    provider, _ = make_provider({"/historical/stocks/GGAL": rows})
    with pytest.raises(ProviderError, match="invalid bars"):
        await provider.get_daily_bars(Instrument("GGAL", Kind.STOCK))


async def test_kinds_data912_does_not_serve_are_a_clear_error() -> None:
    provider, seen = make_provider({})
    us = Instrument("AAPL", Kind.US_STOCK)
    with pytest.raises(ProviderError, match="does not serve"):
        await provider.get_daily_bars(us)
    with pytest.raises(ProviderError, match="does not serve"):
        await provider.get_quotes([us])
    assert seen == []
