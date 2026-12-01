"""Daily call cap around any LlmClient (decorator).

Why: the free tier has a daily request quota, and a bug or a flood of messages must not burn
it. The counter is in memory: a restart resets it, which is fine for one user and one process
(trade-off: a restart loop could spend more than the cap; the provider quota still protects us).
Failed calls count too, because the provider counts them.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, tzinfo
from typing import Any

from deal_hunter.domain.errors import LlmError
from deal_hunter.domain.llm import LlmResponse
from deal_hunter.domain.ports import LlmClient


class DailyLimitedLlm:
    def __init__(
        self,
        inner: LlmClient,
        limit: int,
        tz: tzinfo,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        if limit < 1:
            raise ValueError("daily limit must be at least 1")
        self._inner = inner
        self._limit = limit
        self._tz = tz
        self._now = now
        self._day: date | None = None
        self._count = 0

    async def complete_json(
        self, system: str, user: str, json_schema: dict[str, Any] | None = None
    ) -> LlmResponse:
        today = self._now().astimezone(self._tz).date()
        if today != self._day:
            self._day, self._count = today, 0
        if self._count >= self._limit:
            raise LlmError(f"daily limit of {self._limit} language model calls reached")
        self._count += 1  # before the call: a failure still spends quota
        return await self._inner.complete_json(system, user, json_schema)
