"""Scripted language model for tests, evals and the demo: no network, no randomness."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from deal_hunter.domain.llm import LlmResponse, LlmUsage


class FakeLlm:
    def __init__(self, script: Sequence[str | Exception]) -> None:
        self._script = list(script)
        self.calls: list[tuple[str, str]] = []  # (system, user) of every call

    async def complete_json(
        self, system: str, user: str, json_schema: dict[str, Any] | None = None
    ) -> LlmResponse:
        self.calls.append((system, user))
        assert self._script, "no scripted response left for this call"
        item = self._script.pop(0)
        if isinstance(item, Exception):
            raise item
        return LlmResponse(text=item, model="fake", latency_ms=0.0, usage=LlmUsage(0, 0))
