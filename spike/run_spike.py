# /// script
# requires-python = ">=3.12"
# dependencies = ["httpx"]
# ///
"""Stage 0 data spike: compare keyless market data sources for BYMA.

Throwaway script. Nothing in src/ depends on it. Run:

    uv run spike/run_spike.py

Keyed sources (Twelve Data, Finnhub, IOL) are skipped for now.
Writes spike/results/results.json and spike/results/comparison.md.
We store only small summaries, never full responses (some terms forbid
redistributing data).
"""

from __future__ import annotations

import json
import os
import statistics
import time
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

OUT_DIR = Path(__file__).parent / "results"
LOCAL_STOCKS = ["GGAL", "YPFD", "PAMP"]  # YPFD = BYMA ticker; "YPF" is the NYSE ADR
CEDEARS = ["AAPL", "NVDA", "SPY", "MELI"]
REPEATS = 3
TIMEOUT = 20.0
HEADERS = {"User-Agent": "deal-hunter-spike/0.1 (personal research)"}
BYMA_BASE = "https://open.bymadata.com.ar/vanoms-be-core/rest/api/bymadata/free"
# All settlement terms on: with only T2 the local-stock panels came back empty.
BYMA_BODY = {"excludeZeroPxAndQty": False, "T2": True, "T1": True, "T0": True}


@dataclass
class Probe:
    source: str
    what: str  # e.g. "live cedear NVDA"
    ok: bool = False
    latency_ms: float | None = None  # median of REPEATS
    detail: dict[str, Any] = field(default_factory=dict)
    error: str | None = None


def timed(client: httpx.Client, method: str, url: str, **kw: Any) -> tuple[httpx.Response, float]:
    """Call REPEATS times (sequentially) and return the last response + median latency."""
    times: list[float] = []
    resp: httpx.Response | None = None
    for _ in range(REPEATS):
        t0 = time.perf_counter()
        resp = client.request(method, url, **kw)
        times.append((time.perf_counter() - t0) * 1000)
        time.sleep(0.5)  # be polite: these are free community/public APIs
    assert resp is not None
    return resp, statistics.median(times)


def rate_headers(resp: httpx.Response) -> dict[str, str]:
    return {
        k: v
        for k, v in resp.headers.items()
        if "ratelimit" in k.lower() or k.lower() == "retry-after"
    }


def run(probes: list[Probe], source: str, what: str, fn: Any) -> None:
    p = Probe(source=source, what=what)
    try:
        p.latency_ms, p.detail = fn()
        p.ok = True
    except Exception as exc:  # a failure is data for the ADR, not a crash
        p.error = f"{type(exc).__name__}: {exc}"[:200]
    probes.append(p)
    status = "OK " if p.ok else "ERR"
    print(f"[{status}] {source:10} {what:28} {p.error or p.detail}")


def bars_summary(rows: list[dict[str, Any]], date_key: str, close_key: str) -> dict[str, Any]:
    first, last = rows[0][date_key][:10], rows[-1][date_key][:10]
    age = (date.today() - date.fromisoformat(last)).days
    return {
        "bars": len(rows),
        "first_date": first,
        "last_date": last,
        "last_bar_age_days": age,
        "last_close": rows[-1][close_key],
    }


# ---------------------------------------------------------------- data912
def probe_data912(client: httpx.Client, probes: list[Probe]) -> dict[str, float]:
    base = "https://data912.com"
    live_px: dict[str, float] = {}
    dollar_px: dict[str, float] = {}

    for panel, tickers in (("arg_stocks", LOCAL_STOCKS), ("arg_cedears", CEDEARS)):
        resp, lat = timed(client, "GET", f"{base}/live/{panel}")
        resp.raise_for_status()
        by_symbol = {r["symbol"]: r for r in resp.json()}
        for t in tickers:

            def live(t: str = t, lat: float = lat, by_symbol: dict = by_symbol, resp: httpx.Response = resp):
                row = by_symbol.get(t)
                if row is None:
                    raise LookupError("symbol not in panel")
                live_px[t] = row["c"]
                return lat, {"price_ars": row["c"], "pct_change": row["pct_change"],
                             "rate_headers": rate_headers(resp)}

            run(probes, "data912", f"live {panel} {t}", live)

    for kind, tickers in (("stocks", LOCAL_STOCKS), ("cedears", CEDEARS)):
        for t in tickers:

            def hist(kind: str = kind, t: str = t):
                r, lat = timed(client, "GET", f"{base}/historical/{kind}/{t}")
                r.raise_for_status()
                rows = r.json()
                if not rows:
                    raise LookupError("empty history")
                return lat, bars_summary(rows, "date", "c")

            run(probes, "data912", f"history {kind} {t}", hist)

    # CCL / MEP: only per-ticker snapshots. Build one number = median over liquid tickers.
    for series, key in (("ccl", "CCL_mark"), ("mep", "mark")):

        def dollar(series: str = series, key: str = key):
            r, lat = timed(client, "GET", f"{base}/live/{series}")
            r.raise_for_status()
            rows = sorted(r.json(), key=lambda x: x.get("ars_volume") or x.get("v_ars") or 0, reverse=True)[:15]
            vals = [x[key] for x in rows if x.get(key)]
            dollar_px[series] = statistics.median(vals)
            return lat, {"median_top15_by_volume": round(statistics.median(vals), 2),
                         "has_history": False, "note": "per-ticker snapshot, no time series endpoint"}

        run(probes, "data912", f"dollar {series}", dollar)

    # US underlying prices (for `underlying_usd` rules). Sanity check: the
    # implied ratio = usd_price * CCL / cedear_ars should be close to a
    # round number (the CEDEAR conversion ratio).
    resp, lat = timed(client, "GET", f"{base}/live/usa_stocks")
    us = {r["symbol"]: r for r in resp.json()} if resp.is_success else {}
    for t in CEDEARS[:3]:  # AAPL, NVDA, SPY

        def usa(t: str = t, lat: float = lat, us: dict = us):
            row = us.get(t)
            if row is None:
                raise LookupError("symbol not in usa_stocks")
            ccl = dollar_px.get("ccl")
            implied = row["c"] * ccl / live_px[t] if ccl and t in live_px else None
            return lat, {"price_usd": row["c"], "pct_change": row["pct_change"],
                         "implied_ratio": round(implied, 1) if implied else None,
                         "note": "implied ratio = usd * CCL / cedear_ars"}

        run(probes, "data912", f"live usa_stocks {t}", usa)
    return live_px


# ------------------------------------------------------------- BYMA Open Data
def probe_byma(client: httpx.Client, probes: list[Probe]) -> dict[str, float]:
    live_px: dict[str, float] = {}
    for panel, tickers in (("leading-equity", LOCAL_STOCKS), ("cedears", CEDEARS)):
        try:
            resp, lat = timed(client, "POST", f"{BYMA_BASE}/{panel}", json=BYMA_BODY)
            resp.raise_for_status()
            rows = resp.json()
            rows = rows["data"] if isinstance(rows, dict) else rows
            err = None
        except Exception as exc:
            rows, lat, resp, err = [], 0.0, None, f"{type(exc).__name__}: {exc}"[:200]
        for t in tickers:

            def live(t: str = t, rows: list = rows, lat: float = lat, resp: Any = resp, err: Any = err):
                if err:
                    raise RuntimeError(err)
                mine = [r for r in rows if r.get("symbol") == t]
                if not mine:
                    raise LookupError("symbol not in panel")
                # one row per settlement term; take the most traded one
                row = max(mine, key=lambda r: r.get("tradeVolume") or 0)
                live_px[t] = row["trade"]
                return lat, {"price_ars": row["trade"], "trade_hour": row.get("tradeHour"),
                             "settlement_rows": len(mine), "rate_headers": rate_headers(resp)}

            run(probes, "byma", f"live {panel} {t}", live)

    # History: community clients use this TradingView-style endpoint. Not documented.
    now = int(time.time())
    start = int((datetime.now() - timedelta(days=400)).timestamp())
    for t in LOCAL_STOCKS[:1] + CEDEARS[:2]:

        def hist(t: str = t):
            url = f"{BYMA_BASE}/chart/historical-series/history"
            r, lat = timed(client, "GET", url,
                           params={"symbol": f"{t} 48hs", "resolution": "D", "from": start, "to": now})
            r.raise_for_status()
            d = r.json()
            if d.get("s") != "ok":
                raise LookupError(f"status={d.get('s')!r}")
            ts, close = d["t"], d["c"]
            return lat, {"bars": len(ts),
                         "first_date": datetime.fromtimestamp(ts[0]).date().isoformat(),
                         "last_date": datetime.fromtimestamp(ts[-1]).date().isoformat(),
                         "last_close": close[-1]}

        run(probes, "byma", f"history {t}", hist)
    return live_px


# ----------------------------------------------------------------- Twelve Data
def probe_twelvedata(client: httpx.Client, probes: list[Probe]) -> None:
    """Free plan: 8 credits/min, 800/day. 1 credit per symbol per call.

    We call each endpoint ONCE (no repeats) and pause so we never pass 8
    credits per minute. If the first BYMA call says the plan does not
    include BYMA, we stop and do not waste credits.
    """
    key = os.environ.get("TWELVEDATA_API_KEY", "")
    if not key:
        print("[SKIP] twelvedata: TWELVEDATA_API_KEY is empty")
        return
    url = "https://api.twelvedata.com/time_series"
    used = {"n": 0}
    state = {"byma_blocked": None}

    def one(symbol: str, exchange: str | None):
        if used["n"] and used["n"] % 8 == 0:
            print("  (pausing 62 s for the 8 credits/min limit)")
            time.sleep(62)
        used["n"] += 1
        params = {"symbol": symbol, "interval": "1day", "outputsize": 5000,
                  "apikey": key}
        if exchange == "BYMA":
            # "exchange=BYMA" is not valid in Twelve Data; BYMA is listed as
            # BCBA with MIC XBUE (found with /stocks?symbol=GGAL).
            params["mic_code"] = "XBUE"
        elif exchange:
            params["exchange"] = exchange
        t0 = time.perf_counter()
        r = client.get(url, params=params)
        ms = (time.perf_counter() - t0) * 1000
        d = r.json()
        hdr = {k: v for k, v in r.headers.items()
               if "credit" in k.lower() or "ratelimit" in k.lower()}
        if d.get("status") == "error" or "values" not in d:
            raise LookupError(f"{d.get('code')}: {d.get('message')}"[:200])
        vals = d["values"]  # newest first
        rows = [{"date": v["datetime"], "c": float(v["close"])}
                for v in reversed(vals)]
        out = bars_summary(rows, "date", "c")
        out["rate_headers"] = hdr
        out["currency"] = d.get("meta", {}).get("currency")
        return ms, out

    targets = [("BYMA", t, "local stock") for t in LOCAL_STOCKS] + \
              [("BYMA", t, "cedear") for t in CEDEARS] + \
              [(None, t, "US underlying") for t in CEDEARS[:3]]
    for exchange, t, kind in targets:
        if exchange == "BYMA" and state["byma_blocked"]:
            p = Probe("twelvedata", f"history {kind} {t}",
                      error=f"not called: {state['byma_blocked']}")
            probes.append(p)
            print(f"[SKIP] twelvedata history {kind} {t}: {p.error}")
            continue

        def fn(t: str = t, exchange: str | None = exchange):
            try:
                return one(t, exchange)
            except LookupError as exc:
                if exchange == "BYMA" and state["byma_blocked"] is None:
                    state["byma_blocked"] = str(exc)
                raise

        run(probes, "twelvedata", f"history {kind} {t}", fn)


# --------------------------------------------------------------------- Finnhub
def probe_finnhub(client: httpx.Client, probes: list[Probe]) -> None:
    """Free plan: 60 calls/min. Key goes in a header, not in the URL, so it
    cannot leak through logs or error messages."""
    key = os.environ.get("FINNHUB_API_KEY", "")
    if not key:
        print("[SKIP] finnhub: FINNHUB_API_KEY is empty")
        return
    auth = {"X-Finnhub-Token": key}
    base = "https://finnhub.io/api/v1"

    for t in CEDEARS[:3]:  # AAPL, NVDA, SPY

        def quote(t: str = t):
            r, lat = timed(client, "GET", f"{base}/quote",
                           params={"symbol": t}, headers=auth)
            r.raise_for_status()
            d = r.json()
            if not d.get("c"):
                raise LookupError("empty quote")
            age = (datetime.now() - datetime.fromtimestamp(d["t"])).total_seconds() / 3600
            return lat, {"price_usd": d["c"], "pct_change": d["dp"],
                         "quote_age_hours": round(age, 1),
                         "rate_headers": rate_headers(r)}

        run(probes, "finnhub", f"quote US {t}", quote)

    def candles():  # we expect this to be premium (CLAUDE.md says so): verify
        now = int(time.time())
        r = client.get(f"{base}/stock/candle", headers=auth,
                       params={"symbol": "AAPL", "resolution": "D",
                               "from": now - 90 * 86400, "to": now})
        r.raise_for_status()
        d = r.json()
        if d.get("s") != "ok":
            raise LookupError(f"status={d.get('s')!r}")
        return 0.0, {"bars": len(d["t"])}

    run(probes, "finnhub", "history US AAPL (candle)", candles)

    def bcba():  # does the free plan know any BYMA symbol?
        r = client.get(f"{base}/quote", headers=auth, params={"symbol": "GGAL.BA"})
        r.raise_for_status()
        if not r.json().get("c"):
            raise LookupError("no quote for GGAL.BA")
        return 0.0, {"price": r.json()["c"]}

    run(probes, "finnhub", "quote BYMA GGAL.BA", bcba)


def cross_check(a: dict[str, float], b: dict[str, float]) -> dict[str, float]:
    """% difference of the same ticker between data912 (a) and BYMA (b)."""
    return {t: round((a[t] / b[t] - 1) * 100, 2) for t in a if t in b and b[t]}


# -------------------------------------------------------------------- output
def write_outputs(probes: list[Probe], diffs: dict[str, float]) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "results.json").write_text(json.dumps(
        {"run_at": datetime.now().isoformat(timespec="seconds"),
         "price_diff_pct_data912_vs_byma": diffs,
         "probes": [asdict(p) for p in probes]}, indent=2, ensure_ascii=False))

    lines = [f"# Spike results ({date.today()})", "",
             "## Per probe", "",
             "| Source | Probe | OK | Median ms | Bars | First | Last | Age (d) | Last close / price | Notes |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for p in probes:
        d = p.detail
        lines.append("| {} | {} | {} | {} | {} | {} | {} | {} | {} | {} |".format(
            p.source, p.what, "yes" if p.ok else "NO",
            f"{p.latency_ms:.0f}" if p.latency_ms else "-",
            d.get("bars", "-"), d.get("first_date", "-"), d.get("last_date", "-"),
            d.get("last_bar_age_days", "-"), d.get("last_close", d.get("price_ars", d.get("median_top15_by_volume", "-"))),
            (p.error or d.get("note") or d.get("rate_headers") or "") if not p.ok or d.get("note") or d.get("rate_headers") else ""))

    lines += ["", "## Summary per source (for the ADR)", "",
              "| Source | Probes OK | Median latency ms | Needs key | Rate limit seen | Terms of use | Works from AR | Official? |",
              "|---|---|---|---|---|---|---|---|"]
    for src in sorted({p.source for p in probes}):
        mine = [p for p in probes if p.source == src]
        lat = [p.latency_ms for p in mine if p.latency_ms]
        rl = {k for p in mine for k in p.detail.get("rate_headers", {})}
        lines.append(f"| {src} | {sum(p.ok for p in mine)}/{len(mine)} | "
                     f"{statistics.median(lat) if lat else 0:.0f} | {'yes' if src in ('twelvedata', 'finnhub') else 'no'} | {', '.join(sorted(rl)) or 'no headers'} | "
                     f"TBD (read and link) | yes (this run) | TBD |")
        # TBD cells are manual: a script cannot read terms of use.

    lines += ["", "## Price cross-check, data912 vs BYMA (same ticker, % diff)", ""]
    lines += [f"- {t}: {v:+}%" for t, v in diffs.items()] or ["- no common tickers"]
    lines += ["", "Keyed sources skipped in this run: IOL.", ""]
    (OUT_DIR / "comparison.md").write_text("\n".join(lines))


def main() -> None:
    probes: list[Probe] = []
    with httpx.Client(timeout=TIMEOUT, headers=HEADERS, follow_redirects=True) as client:
        d912 = probe_data912(client, probes)
        byma = probe_byma(client, probes)
        probe_twelvedata(client, probes)
        probe_finnhub(client, probes)
    write_outputs(probes, cross_check(d912, byma))
    print(f"\nWrote {OUT_DIR}/results.json and comparison.md")


if __name__ == "__main__":
    main()
