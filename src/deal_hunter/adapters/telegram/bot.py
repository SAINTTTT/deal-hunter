"""Telegram adapter (aiogram, long polling). Thin on purpose: logic lives in services.

Run:  uv run --env-file .env python -m deal_hunter.adapters.telegram.bot
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime, tzinfo
from typing import Any

from aiogram import BaseMiddleware, Bot, Dispatcher, F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    TelegramObject,
)

from deal_hunter.bootstrap import build_llm, build_session_factory
from deal_hunter.config import Settings
from deal_hunter.domain.instruments import Instrument
from deal_hunter.domain.lifecycle import mute, unmute
from deal_hunter.domain.ports import PriceRepository, RuleRepository
from deal_hunter.services.commands import (
    CommandError,
    format_rule_created,
    format_rules,
    parse_alert,
    parse_rule_id,
)
from deal_hunter.services.conversation import Ask, Confirm, Conversations
from deal_hunter.services.messages import (
    START_TEXT,
    format_price,
    help_text,
    last_closed_bar,
)
from deal_hunter.services.parser import RuleParser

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


def build_router(
    prices: PriceRepository,
    rules: RuleRepository,
    universe: Sequence[Instrument],
    tz: tzinfo,
    conversations: Conversations | None = None,
) -> Router:
    router = Router()

    @router.message(Command("start"))
    async def start(message: Message) -> None:
        await message.answer(START_TEXT)

    @router.message(Command("help"))
    async def help_(message: Message) -> None:
        await message.answer(help_text(conversations is not None))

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
        bars = await prices.get_bars(instrument, limit=3)  # a few, in case today's is provisional
        today = datetime.now(UTC).astimezone(tz).date()
        text = format_price(
            instrument,
            await prices.get_latest_quote(instrument),
            last_closed_bar(bars, today),
            await prices.get_latest_fx("ccl"),
            tz,
        )
        await message.answer(text)

    @router.message(Command("alert"))
    async def alert(message: Message, command: CommandObject) -> None:
        assert message.from_user is not None
        try:
            rule = parse_alert(command.args or "", message.from_user.id, universe)
        except CommandError as exc:
            await message.answer(str(exc))
            return
        await message.answer(format_rule_created(await rules.add(rule)))

    @router.message(Command("rules"))
    async def list_rules(message: Message) -> None:
        assert message.from_user is not None
        await message.answer(format_rules(await rules.list_for_owner(message.from_user.id)))

    @router.message(Command("mute"))
    async def mute_rule(message: Message, command: CommandObject) -> None:
        await _change_state(message, command, "/mute", mute, "muted")

    @router.message(Command("unmute"))
    async def unmute_rule(message: Message, command: CommandObject) -> None:
        await _change_state(message, command, "/unmute", unmute, "active again")

    async def _change_state(
        message: Message, command: CommandObject, name: str, change: Any, done: str
    ) -> None:
        assert message.from_user is not None
        try:
            rule_id = parse_rule_id(command.args or "", name)
        except CommandError as exc:
            await message.answer(str(exc))
            return
        rule = await rules.get(rule_id)
        if rule is None or rule.owner_id != message.from_user.id:
            await message.answer(f"Rule #{rule_id} not found.")
            return
        await rules.save(change(rule))
        await message.answer(f"Rule #{rule_id} is {done}.")

    @router.message(Command("delete"))
    async def delete_rule(message: Message, command: CommandObject) -> None:
        assert message.from_user is not None
        try:
            rule_id = parse_rule_id(command.args or "", "/delete")
        except CommandError as exc:
            await message.answer(str(exc))
            return
        deleted = await rules.delete(rule_id, message.from_user.id)
        await message.answer(
            f"Rule #{rule_id} deleted." if deleted else f"Rule #{rule_id} not found."
        )

    @router.message(F.text & ~F.text.startswith("/"))
    async def free_text(message: Message) -> None:
        assert message.from_user is not None and message.text is not None
        if conversations is None:
            await message.answer("Natural language rules are off. Use /alert (see /help).")
            return
        reply = await conversations.handle_text(message.from_user.id, message.text)
        if isinstance(reply, Ask):
            await message.answer(reply.question)
        elif isinstance(reply, Confirm):
            await message.answer(
                f"I understood: {reply.summary}\nCreate this rule?",
                reply_markup=InlineKeyboardMarkup(
                    inline_keyboard=[
                        [
                            InlineKeyboardButton(
                                text="Create", callback_data=f"nl:ok:{reply.token}"
                            ),
                            InlineKeyboardButton(
                                text="Cancel", callback_data=f"nl:no:{reply.token}"
                            ),
                        ]
                    ]
                ),
            )
        else:
            await message.answer(reply.text)

    @router.callback_query(F.data.startswith("nl:"))
    async def confirm_rule(query: CallbackQuery) -> None:
        message = query.message
        if conversations is None or not isinstance(message, Message) or not query.data:
            await query.answer()
            return
        _, action, raw_token = query.data.split(":", 2)
        await query.answer()
        if action == "no":
            conversations.cancel(query.from_user.id)
            await message.edit_text("Cancelled. Nothing was saved.")
            return
        rule = (
            conversations.confirm(query.from_user.id, int(raw_token))
            if raw_token.isdigit()
            else None
        )
        if rule is None:
            await message.edit_text("That proposal expired. Write the rule again.")
            return
        await message.edit_text(format_rule_created(await rules.add(rule)))

    return router


async def run() -> None:
    from deal_hunter.adapters.db.repositories import PostgresPriceRepository
    from deal_hunter.adapters.db.rule_repository import PostgresRuleRepository

    settings = Settings()  # type: ignore[call-arg]
    if settings.telegram_bot_token is None:
        raise SystemExit("TELEGRAM_BOT_TOKEN is not set")
    if not settings.allowed_user_ids():
        raise SystemExit("TELEGRAM_ALLOWED_USER_IDS is empty: nobody could use the bot")
    sessions = build_session_factory(settings)
    universe = settings.instruments()
    llm = build_llm(settings)  # None = natural language off
    conversations = Conversations(RuleParser(llm, universe)) if llm is not None else None
    dp = Dispatcher()
    dp.message.outer_middleware(AllowListMiddleware(settings.allowed_user_ids()))
    dp.callback_query.outer_middleware(AllowListMiddleware(settings.allowed_user_ids()))
    dp.include_router(
        build_router(
            PostgresPriceRepository(sessions),
            PostgresRuleRepository(sessions),
            universe,
            settings.tzinfo(),
            conversations,
        )
    )
    bot = Bot(settings.telegram_bot_token.get_secret_value())
    await dp.start_polling(bot)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    asyncio.run(run())
