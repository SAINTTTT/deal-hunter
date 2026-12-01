"""data912.com adapter (free, community-run, unofficial: see ADR 0001).

Known quirks, found in the stage 0 spike:
- Unknown history ticker: HTTP 200 with {"Error": "..."} instead of a 404.
- Live endpoints carry no timestamp, so Quote.as_of is our fetch time.
- No dollar history, only a per-ticker snapshot: we take the median of the most traded.
"""

from __future__ import annotations

import logging
import statistics
from collections import defaultdict
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import httpx

from deal_hunter.adapters.providers.http import (
    RetryPolicy,
    TokenBucket,
    send_with_retry,
)
from deal_hunter.domain.errors import ProviderError
from deal_hunter.domain.instruments import Instrument, Kind
from deal_hunter.domain.prices import Bar, FxSnapshot, Quote

LIVE_PANEL = {Kind.STOCK: "arg_stocks", Kind.CEDEAR: "arg_cedears"}
HISTORY_PATH = {Kind.STOCK: "stocks", Kind.CEDEAR: "cedears"}
# series -> (price field, volume field)
FX_FIELDS = {"ccl": ("CCL_mark", "ars_volume"), "mep": ("mark", "v_ars")}
FX_TOP_N = 15
# Above this share of dirty rows we stop trusting the source instead of silently dropping data.
MAX_INVALID_BAR_RATIO = 0.05

log = logging.getLogger(__name__)


@contextmanager
def _expect_format(what: str) -> Iterator[None]:
    """Turn parsing errors (API changed shape) into one clear ProviderError."""
    try:
        yield
    except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
        raise ProviderError(f"{what}: unexpected format ({type(exc).__name__}: {exc})") from exc


def _dec(value: Any) -> Decimal:
    return Decimal(str(value))  # via str: Decimal(float) would keep binary noise


class Data912Provider:
    def __init__(
        self,
        client: httpx.AsyncClient,
        bucket: TokenBucket,
        retry: RetryPolicy,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._client = client
        self._bucket = bucket
        self._retry = retry
        self._now = now

    async def _get_json(self, path: str) -> Any:
        async def send() -> httpx.Response:
            await self._bucket.acquire()  # every attempt, retries included, spends a token
            return await self._client.get(path)

        resp = await send_with_retry(send, self._retry)
        try:
            return resp.json()
        except ValueError as exc:
            raise ProviderError(f"{path}: response is not JSON") from exc

    async def get_quotes(self, instruments: Sequence[Instrument]) -> list[Quote]:
        wanted: dict[Kind, set[str]] = defaultdict(set)
        for inst in instruments:
            wanted[inst.kind].add(inst.ticker)
        fetched_at = self._now()
        quotes: list[Quote] = []
        for kind, tickers in wanted.items():
            rows = await self._get_json(f"/live/{LIVE_PANEL[kind]}")
            if not isinstance(rows, list) or not rows:
                raise ProviderError(f"live panel {LIVE_PANEL[kind]} is empty")
            with _expect_format(f"live panel {LIVE_PANEL[kind]}"):
                for row in rows:
                    if row["symbol"] in tickers and row.get("c"):
                        inst = Instrument(row["symbol"], kind)
                        quotes.append(Quote(inst, _dec(row["c"]), fetched_at))
        return quotes

    async def get_daily_bars(self, instrument: Instrument) -> list[Bar]:
        path = f"/historical/{HISTORY_PATH[instrument.kind]}/{instrument.ticker}"
        rows = await self._get_json(path)
        if not isinstance(rows, list) or not rows:
            raise ProviderError(f"no history for {instrument.ticker}")
        bars: list[Bar] = []
        invalid = 0
        with _expect_format(path):
            for r in rows:
                try:
                    bars.append(
                        Bar(
                            instrument=instrument,
                            day=date.fromisoformat(r["date"]),
                            open=_dec(r["o"]),
                            high=_dec(r["h"]),
                            low=_dec(r["l"]),
                            close=_dec(r["c"]),
                            volume=_dec(r["v"]),
                        )
                    )
                except (ValueError, ArithmeticError):
                    invalid += 1  # a dirty row (e.g. low > high): drop it, keep the rest
        if invalid:
            if invalid / len(rows) > MAX_INVALID_BAR_RATIO:
                raise ProviderError(f"{path}: {invalid} of {len(rows)} invalid bars")
            log.warning("%s: skipped %d invalid bar(s) of %d", path, invalid, len(rows))
        return sorted(bars, key=lambda b: b.day)

    async def get_fx(self) -> list[FxSnapshot]:
        fetched_at = self._now()
        snapshots: list[FxSnapshot] = []
        for series, (price_key, volume_key) in FX_FIELDS.items():
            rows = await self._get_json(f"/live/{series}")
            if not isinstance(rows, list) or not rows:
                raise ProviderError(f"fx series {series} is empty")
            with _expect_format(f"fx series {series}"):
                liquid = sorted(rows, key=lambda r: r.get(volume_key) or 0, reverse=True)
                values = [_dec(r[price_key]) for r in liquid[:FX_TOP_N] if r.get(price_key)]
            if not values:
                raise ProviderError(f"fx series {series} has no usable prices")
            snapshots.append(FxSnapshot(series, statistics.median(values), fetched_at))
        return snapshots
