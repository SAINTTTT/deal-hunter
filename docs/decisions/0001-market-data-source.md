# ADR 0001: Market data source for BYMA

- **Status:** Accepted on 2026-11-30. Aaron read the terms of use of all four sources before accepting. The content of those terms is not summarized here (see the note in the follow-ups).
- **Date:** 2026-11-30
- **Evidence:** `spike/run_spike.py`, one run on 2026-11-30 (Monday, around 14:50 Argentina time). Raw summary in `spike/results/` (git-ignored, re-run to reproduce).

## Context

The bot needs, for Argentine instruments (BYMA stocks and CEDEARs):

1. A live or near-live price, for the intraday evaluation.
2. Daily history, for rules like "N% below the N-day high" and RSI.
3. CCL and MEP dollar, to explain CEDEAR moves.
4. The US price of the underlying stock, for rules with `underlying_usd`.

Scope is Argentina only (decision of 2026-11-30). Twelve Data and Finnhub (both free plans, real keys) were tested. IOL was **not** tested yet.

## What was measured

Instruments: GGAL, YPFD, PAMP (local), AAPL, NVDA, SPY, MELI (CEDEARs). Latency is the median of 3 requests.

| Criterion | data912 | BYMA Open Data |
|---|---|---|
| Probes OK | all live, history and dollar probes; only 1 failure, SPY in the US block (see below) | live OK (7/7); history failed (3/3) |
| Live price, local stocks | yes | yes (needs settlement terms T0, T1 and T2 all on; with T2 only, the panel came back empty) |
| Live price, CEDEARs | yes | yes |
| Daily history | yes. GGAL, YPFD since 2001; PAMP since 2007; AAPL since 2012; MELI since 2018; SPY since 2023; NVDA only 253 bars since 2025-11-12 | no (`no_data` with 5 symbol variants) |
| Freshness | history ends on the last closed session (2026-11-27) | quote with a time stamp, under 1 minute old |
| Latency | about 29 ms | about 324 ms |
| CCL / MEP | snapshot per ticker, no time series (median of the 15 most traded: CCL about 1746, MEP about 1652) | not tested |
| US underlying price | `/live/usa_stocks`: AAPL and NVDA found; SPY not found (VOO is). **No US history** | not applicable |
| Price agreement with the other source | within -0.09% and +0.29% on 7 tickers | (reference) |
| Rate-limit headers | none | none |
| Key needed | no | no |
| Official source | no (community project) | public endpoints of BYMA, but undocumented |
| Terms of use | Reviewed by Aaron (not summarized) | Reviewed by Aaron (not summarized) |

Sanity check for `underlying_usd`: `usd_price * CCL / cedear_ars` gave 20.0 for AAPL and 23.9 for NVDA, close to the round conversion ratios we expect. So the live US price and the CCL snapshot are usable to compute the underlying price basis. SPY could not be checked with data912.

### Twelve Data (free "Basic" plan, tested with a real key)

| Criterion | Result |
|---|---|
| BYMA stocks and CEDEARs | **Not on the free plan.** `GGAL` is listed on `BCBA` (MIC `XBUE`), but a `/time_series` call returns: "available starting with the Pro or Venture plan". The exchange name `BYMA` is not valid; use `mic_code=XBUE`. Because of this, the other 6 BYMA symbols were not called. |
| US underlying (AAPL, NVDA, SPY) | Yes. 5000 daily bars (since 2007-01-17) per call, last bar dated 2026-11-30 (today, so it may be an in-progress bar: check before using it as a close). SPY works here, unlike data912. |
| Latency | about 690 to 760 ms (single call) |
| Rate-limit info | headers `api-credits-used`, `api-credits-left`, `api-credits-request` (1 credit per symbol) |
| Terms | Reviewed by Aaron. Our earlier notes say: free plan is personal, non-commercial use, and data may not be shown or redistributed to third parties. |

### Finnhub (free plan, tested with a real key)

| Criterion | Result |
|---|---|
| US live quote (AAPL, NVDA, SPY) | Yes, all three, quote age under 1 hour at test time (market open). Prices agree with Twelve Data within about 0.1%. |
| Daily history (`/stock/candle`) | **No**: 403 on the free plan (as our notes said, now verified). |
| BYMA (`GGAL.BA`) | **No**: 403. |
| Latency | about 182 to 188 ms (median of 3) |
| Rate limit | Headers `x-ratelimit-limit: 60`, `x-ratelimit-remaining`, `x-ratelimit-reset`: 60 calls per minute, and the headers tell us how many are left. |
| Terms | Reviewed by Aaron (not summarized) |

Role: a real-time quote for the US underlying and a cross-check for Twelve Data. It is **not** a history source.

## Options considered

1. **data912 only.** Simple and fast, has history. Unofficial, so it can change or disappear, and no rate-limit information.
2. **BYMA Open Data only.** Closer to the source, but no history in what we tested, so RSI and N-day highs are not possible.
3. **data912 as primary, BYMA as cross-check and fallback for live prices.** Covers history and gives a second opinion on prices. More code (two adapters).
4. **Twelve Data as primary.** Rejected for BYMA data: not included in the free plan (tested). It remains a good candidate for the **US underlying**.
5. **IOL API.** Not evaluated yet (needs an IOL account).

## Decision

Option 3:

- `MarketDataProvider` implementation #1: data912, for live prices, daily history and CCL/MEP snapshots.
- Implementation #2: BYMA Open Data, for live prices only. Used to detect bad data (alert if the two sources differ by more than a configurable threshold) and as a fallback.
- Implementation #3: Twelve Data, for **US underlying** daily history (`underlying_usd` rules), including SPY.
- Finnhub: optional live quote for the US underlying (60 calls/min, headers show the remaining budget). Not needed if Twelve Data's bar is enough.
- All sit behind the same port, so another source can replace or join them without touching the domain.

## Consequences and open problems

- **No historical CCL/MEP.** We must store our own daily snapshots in PostgreSQL. Rules on the dollar only work from the day we start collecting. Alternative: find a source with a dollar time series.
- **US history now has a candidate** (Twelve Data free plan: 5000 daily bars, SPY included), so `underlying_usd` rules can use RSI and N-day highs. Costs: 1 credit per symbol per call, 8 per minute and 800 per day, so we must cache history in PostgreSQL and fetch only new bars. The free-plan terms (personal use, no redistribution) must be checked: an alert is a derived message, but this is a legal question for Aaron to settle, not a technical one.
- **Short history for some CEDEARs** (NVDA: one year). Likely a ticker or ratio change. The CEDEAR-to-underlying mapping with ratio history (already agreed) must handle this, and rules must say clearly when there is not enough history instead of failing silently.
- **BYMA silent empty responses.** A wrong request body returns `data: []` with HTTP 200. The adapter needs a contract test and must treat "empty when we expect data" as an error.
- **Unofficial dependency.** If data912 breaks, only history is lost (BYMA still gives live prices). We accept this for a personal portfolio project. We cache history in PostgreSQL, so a short outage does not stop evaluation.
- **Rate limits are unknown** for both. The per-provider token bucket must be conservative and configurable.
- **Single sample.** One run, one time of day, 3 requests per endpoint. These numbers are not a benchmark. Re-run at market open, close and a weekend before relying on freshness claims.

## Follow-ups (they do not block this decision)

- [x] Read the terms of use of data912, BYMA Open Data, Twelve Data and Finnhub (done by Aaron, 2026-11-30).
- [ ] Add a short summary of each source's terms (personal use, redistribution, alerts to third parties) and the links. It is a Hard Rule that the README and the ADR do not claim more than we know, so this stays open until written.
- [ ] Optional: test IOL for BYMA history (needs an account).
- [ ] Confirm that the Twelve Data bar dated today is a partial bar, and decide how to handle it.
- [ ] Re-run the spike at different times (open, close, weekend) and record the results.
- [ ] Revisit this ADR if a source changes its terms, breaks, or if the bot is opened to other users.

## Findings after building the adapter (stage 1)

Real data from data912 found two things the spike did not show:

- **Dirty daily bars.** GGAL, YPFD and PAMP each have one bar on 2012-03-30 with `low > high`. The adapter skips invalid bars and logs a warning, and fails only if more than 5% of a history is invalid.
- **Today's bar is provisional.** The history includes the current day while the market is open. Bars are stored with an upsert, so the final close replaces it. Rules that need a closed bar must ignore today's bar (stage 2).

## Interview sentence

"I did not choose a data provider from its docs: I measured coverage, history, freshness and latency of two free sources with one script, found that neither covers everything, and designed the provider port so the gaps can be filled without changing the domain."
