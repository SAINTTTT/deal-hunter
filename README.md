# Deal Hunter

A Telegram bot that alerts you when an asset is at a good price. First market: Argentina (BYMA stocks and CEDEARs).

> **Not financial advice.** Deal Hunter is an alerter, not an advisor. It tells you that a rule you wrote was met. It does not tell you to buy or sell anything. Prices may be delayed or wrong. Decisions and risks are yours.

## Idea

1. You write a rule in natural language, for example: "alert me if NVDA falls 10% from its 3-month high and RSI drops below 30".
2. An LLM turns it into a structured rule. The output is validated with a schema. If the model is not sure, the bot asks a follow-up question instead of guessing.
3. A scheduled worker fetches prices, evaluates the rules and sends an alert with a short explanation.

The LLM only proposes a rule. It never decides if an alert fires.

## Status

Early work. This is a portfolio project, built stage by stage.

| Stage | Status |
|---|---|
| 0. Data spike (choose the data sources) | Done. See [ADR 0001](docs/decisions/0001-market-data-source.md) |
| 1. Foundations (bot, API, database, prices) | Built, waiting for review |
| 2. Rules engine | Not started |
| 3. Natural language rules | Not started |
| 4. Quality and delivery (evals, traces, Docker) | Not started |

Eval accuracy, latency and test coverage: **TBD** (not measured yet).

## Data sources (decision of stage 0)

| Source | Use |
|---|---|
| data912 (unofficial, community) | ARS prices, daily history, CCL and MEP snapshots |
| BYMA Open Data | Cross-check and fallback for live prices |
| Twelve Data (free plan) | Daily history of the US underlying stock |
| Finnhub (free plan) | Optional live quote of the US underlying stock |

Why these and not others, with measurements and trade-offs: [docs/decisions/0001-market-data-source.md](docs/decisions/0001-market-data-source.md). Each source has its own terms of use and rate limits; check them before using the data for anything beyond personal use.

## Run it locally

Requires Python 3.12+, [uv](https://docs.astral.sh/uv/) and Docker.

```bash
cp .env.example .env                  # set POSTGRES_PASSWORD and DATABASE_URL (same password)
docker-compose up -d db               # PostgreSQL only (use `docker compose` on newer Docker)
uv sync
uv run --env-file .env alembic upgrade head          # create the tables
uv run --env-file .env python -m deal_hunter.sync_job   # load prices from data912
uv run --env-file .env uvicorn deal_hunter.api.main:app  # GET /health
# Telegram bot: set TELEGRAM_BOT_TOKEN and TELEGRAM_ALLOWED_USER_IDS in .env, then:
uv run --env-file .env python -m deal_hunter.adapters.telegram.bot
```

Checks:

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy
uv run pytest                          # unit and contract tests, no network
uv run --env-file .env pytest -m integration   # needs the database
```

Test coverage: **TBD** (not measured yet).

## Architecture (stage 1)

```
domain/      pure Python: instruments, prices, ports (interfaces)
services/    use cases (price sync, bot messages), depend only on the domain
adapters/    data912 + fake provider, PostgreSQL repositories, Telegram bot
bootstrap.py the only place that wires adapters together
```

The domain does not import any framework. Data sources and storage are adapters behind
interfaces, so a source can be replaced without touching the logic. Every request to a
data source goes through a token bucket and a bounded retry with exponential backoff and jitter.

## Run the stage 0 spike

The spike compares the data sources. It is throwaway code.

```bash
cp .env.example .env        # then add your API keys (optional)
uv run --env-file .env spike/run_spike.py
```

Sources without a key are skipped. Results are written to `spike/results/` (git-ignored). Requires [uv](https://docs.astral.sh/uv/).

## Configuration

All configuration comes from environment variables. See [.env.example](.env.example). Never commit `.env`.

## License

MIT. See [LICENSE](LICENSE).
