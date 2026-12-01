from __future__ import annotations

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError

from deal_hunter.domain.errors import NotificationError


class TelegramNotifier:
    """Implements the Notifier port with a Telegram bot."""

    def __init__(self, bot: Bot) -> None:
        self._bot = bot

    async def send(self, chat_id: int, text: str) -> None:
        try:
            await self._bot.send_message(chat_id, text)
        except TelegramAPIError as exc:  # blocked bot, network error, flood limit...
            raise NotificationError(f"telegram: {exc}") from exc
