"""Telegram adapter (aiogram, long polling). Thin on purpose: logic lives in services.

Run:  uv run --env-file .env python -m deal_hunter.adapters.telegram.bot
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime, tzinfo
from typing import Any

from aiogram import BaseMiddleware, Bot, Dispatcher, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message, TelegramObject

from deal_hunter.bootstrap import build_session_factory
from deal_hunter.config import Settings
from deal_hunter.domain.instruments import Instrument
from deal_hunter.domain.ports import PriceRepository
from deal_hunter.services.messages import HELP_TEXT, START_TEXT, format_price, last_closed_bar

log = logging.getLogger(__name__)


class AllowListMiddleware(BaseMiddleware):
    """Single-user bot: anyone not in the allow-list is ignored (and logged by id only)."""

    def __init__(self, allowed: set[int]) -> None:
        self._allowed = allowed

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = getattr(event, "from_user", None)
        if user is None or user.id not in self._allowed:
            log.warning("ignored message from user id %s", getattr(user, "id", None))
            return None
        return await handler(event, data)


def build_router(repo: PriceRepository, universe: Sequence[Instrument], tz: tzinfo) -> Router:
    router = Router()

    @router.message(Command("start"))
    async def start(message: Message) -> None:
        await message.answer(START_TEXT)

    @router.message(Command("help"))
    async def help_(message: Message) -> None:
        await message.answer(HELP_TEXT)

    @router.message(Command("price"))
    async def price(message: Message, command: CommandObject) -> None:
        ticker = (command.args or "").strip().upper()
        if not ticker:
            await message.answer("Usage: /price TICKER (example: /price NVDA)")
            return
        instrument = next((i for i in universe if i.ticker == ticker), None)
        if instrument is None:
            tracked = ", ".join(sorted({i.ticker for i in universe}))
            await message.answer(f"I do not track {ticker}. Tracked: {tracked}")
            return
        bars = await repo.get_bars(instrument, limit=3)  # a few, in case today's is provisional
        today = datetime.now(UTC).astimezone(tz).date()
        text = format_price(
            instrument,
            await repo.get_latest_quote(instrument),
            last_closed_bar(bars, today),
            await repo.get_latest_fx("ccl"),
            tz,
        )
        await message.answer(text)

    return router


async def run() -> None:
    from deal_hunter.adapters.db.repositories import PostgresPriceRepository

    settings = Settings()  # type: ignore[call-arg]
    if settings.telegram_bot_token is None:
        raise SystemExit("TELEGRAM_BOT_TOKEN is not set")
    if not settings.allowed_user_ids():
        raise SystemExit("TELEGRAM_ALLOWED_USER_IDS is empty: nobody could use the bot")
    repo = PostgresPriceRepository(build_session_factory(settings))
    dp = Dispatcher()
    dp.message.outer_middleware(AllowListMiddleware(settings.allowed_user_ids()))
    dp.include_router(build_router(repo, settings.instruments(), settings.tzinfo()))
    bot = Bot(settings.telegram_bot_token.get_secret_value())
    await dp.start_polling(bot)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run())
