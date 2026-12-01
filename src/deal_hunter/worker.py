"""The scheduled worker: runs a cycle (sync, evaluate, deliver) at the configured times.

uv run --env-file .env python -m deal_hunter.worker           # forever, on schedule
uv run --env-file .env python -m deal_hunter.worker --once    # one cycle now, then exit
"""

from __future__ import annotations

import argparse
import asyncio
import logging
from datetime import UTC, datetime

from aiogram import Bot

from deal_hunter.adapters.db.repositories import PostgresPriceRepository
from deal_hunter.adapters.db.rule_repository import (
    PostgresAlertRepository,
    PostgresMappingRepository,
    PostgresRuleRepository,
)
from deal_hunter.adapters.telegram.notifier import TelegramNotifier
from deal_hunter.bootstrap import (
    build_http_client,
    build_llm,
    build_provider,
    build_session_factory,
    build_twelvedata_client,
    build_twelvedata_provider,
)
from deal_hunter.config import Settings
from deal_hunter.services.cycle import Cycle, CycleReport
from deal_hunter.services.evaluation import EvaluationService
from deal_hunter.services.explain import AlertExplainer
from deal_hunter.services.schedule import next_run
from deal_hunter.services.sync import HistorySyncService, PriceSyncService

log = logging.getLogger(__name__)


def summarize(report: CycleReport) -> str:
    return (
        f"fired={report.evaluation.fired} already={report.evaluation.already_fired} "
        f"skipped={report.evaluation.skipped} sent={report.delivery.sent} "
        f"delivery_failed={report.delivery.failed} sync_failed="
        f"{ {**report.sync_daily.failed, **report.sync_live.failed, **report.sync_us.failed} } "
        f"errors={report.errors}"
    )


async def run(once: bool) -> None:
    settings = Settings()  # type: ignore[call-arg]
    if settings.telegram_bot_token is None:
        raise SystemExit("TELEGRAM_BOT_TOKEN is not set")
    tz = settings.tzinfo()
    sessions = build_session_factory(settings)
    prices = PostgresPriceRepository(sessions)
    rules = PostgresRuleRepository(sessions)
    mappings = PostgresMappingRepository(sessions)
    bot = Bot(settings.telegram_bot_token.get_secret_value())
    data_client = build_http_client()
    us_client = (
        build_twelvedata_client(settings.twelvedata_api_key.get_secret_value())
        if settings.twelvedata_api_key
        else None
    )

    def now() -> datetime:
        return datetime.now(UTC)

    llm = build_llm(settings)  # None = plain alert texts, no language model
    evaluation = EvaluationService(
        rules,
        PostgresAlertRepository(sessions),
        prices,
        mappings,
        now,
        tz,
        explainer=AlertExplainer(llm) if llm is not None else None,
    )
    cycle = Cycle(
        price_sync=PriceSyncService(build_provider(data_client), prices, settings.instruments()),
        us_sync=(
            HistorySyncService(build_twelvedata_provider(us_client), prices) if us_client else None
        ),
        rules=rules,
        mappings=mappings,
        evaluation=evaluation,
        notifier=TelegramNotifier(bot),
        now=now,
        tz=tz,
    )
    try:
        while True:
            if not once:
                moment = next_run(now(), settings.schedule(), tz)
                log.info("next cycle at %s", moment.isoformat(timespec="minutes"))
                await asyncio.sleep(max(0.0, (moment - now()).total_seconds()))
            log.info("cycle: %s", summarize(await cycle.run()))
            if once:
                return
    finally:
        await data_client.aclose()
        if us_client:
            await us_client.aclose()
        await bot.session.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="run one cycle now and exit")
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    asyncio.run(run(parser.parse_args().once))
