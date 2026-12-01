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
| 1. Foundations (bot, API, database, prices) | Done |
| 2. Rules engine (rules, alerts without duplicates, scheduled worker) | Done. See [ADR 0002](docs/decisions/0002-alerts-and-rule-lifecycle.md) |
| 3. Natural language rules | Built, waiting for review. See [ADR 0003](docs/decisions/0003-natural-language-rules.md) |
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
# Rules on a CEDEAR's US stock need the ratio mapping and a Twelve Data key (optional):
uv run --env-file .env python -m deal_hunter.seed
# The worker syncs prices, evaluates rules and sends alerts at RUN_TIMES (weekdays):
uv run --env-file .env python -m deal_hunter.worker          # on schedule
uv run --env-file .env python -m deal_hunter.worker --once   # one cycle now
```

The bot and the worker are two separate processes. Run times default to 11:15 and 17:30
(Argentina time) and are configurable with `RUN_TIMES`: check the current BYMA hours on the
BYMA site, they have changed before.

## Bot commands

Send `/help` in the bot for the same list.

| Command | What it does |
|---|---|
| `/price NVDA` | latest price I have, last close and CCL dollar |
| `/alert NVDA below 10000` | alert when the price is below 10,000 pesos |
| `/alert NVDA drop 10 90` | falls 10% from its 90-day high |
| `/alert NVDA rsi below 30` | RSI(14) below 30 (also `above`) |
| `/alert NVDA change -10 30` | falls 10% over 30 days (`+10` for a rise) |
| `/alert NVDA below 120 usd` | same rules on the US stock in dollars (CEDEARs only) |
| `/rules` | your rules, with id and state |
| `/mute ID`, `/unmute ID` | pause or resume a rule |
| `/delete ID` | delete a rule |

After an alert fires, that rule stays quiet for 7 days. History rules use closed trading days only.

## Natural language rules (optional)

Write the rule in your own words, in Spanish or English, for example
`avisame si NVDA cae 10% desde su maximo de 3 meses`. The bot shows what it understood and
saves the rule only after you tap **Create**. If something is missing it asks (at most 2
questions). The model only proposes a rule: the schema and the domain validate it, and it never
decides if an alert fires. Alerts may carry a one-line `Why:` written by the model, and it is
dropped if any number in it is not in the stored facts.

- Needs `LLM_PROVIDER=gemini`, `LLM_MODEL` and `GEMINI_API_KEY` (free tier). Without them the
  feature is off and `/alert` works as before.
- **Privacy:** on the Gemini free tier, Google may use the text you send to improve its
  products and people may review it. Do not write personal data.
- **Combining:** 2 or 3 conditions of different types with AND, for example "falls 10% from its
  3-month high **and** RSI below 30". OR is not supported: create one rule for each. `/alert`
  takes one condition only.
- Parser accuracy: **TBD**. `evals/parser_cases.jsonl` holds 23 seed cases; the runner that
  measures them comes in stage 4.

Checks:

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy
uv run pytest                          # unit and contract tests, no network
uv run --env-file .env pytest -m integration   # needs the database
```

Test coverage: **TBD** (not measured yet).

## Architecture

```
domain/      pure Python: instruments, prices, indicators (RSI...), rules, rule evaluation,
             rule state machine, alerts, ports (interfaces)
services/    use cases (price sync, rule evaluation, worker cycle, schedule, commands, messages,
             rule parser, conversation state, alert explanations)
adapters/    data912, Twelve Data and fake providers, Gemini and fake LLM, PostgreSQL repositories,
             Telegram bot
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
