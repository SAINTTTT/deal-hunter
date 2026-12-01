"""Per-user conversation state for natural language rules. No Telegram, no database.

Flow: text -> parser -> (question | confirmation | message). A rule is saved only after the
user confirms. State is in memory with a time limit: a restart just means "start again", which
is fine for one user (trade-off: no persistence, simpler and nothing sensitive is stored).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from deal_hunter.domain.rules import Rule
from deal_hunter.services.parser import (
    Clarification,
    Failed,
    Proposal,
    RuleParser,
    Turn,
    Unsupported,
)

MAX_CLARIFICATIONS = 2
STATE_TTL = timedelta(minutes=10)
_FALLBACK = "You can use /alert for a precise rule (see /help)."


@dataclass(frozen=True)
class Ask:
    question: str


@dataclass(frozen=True)
class Confirm:
    summary: str
    token: int  # goes in the button: an old button must not confirm a newer proposal


@dataclass(frozen=True)
class Info:
    text: str


Reply = Ask | Confirm | Info


@dataclass
class _State:
    updated: datetime
    history: list[Turn] = field(default_factory=list)
    questions: int = 0
    pending: tuple[int, Rule] | None = None


class Conversations:
    def __init__(
        self,
        parser: RuleParser,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        ttl: timedelta = STATE_TTL,
    ) -> None:
        self._parser = parser
        self._now = now
        self._ttl = ttl
        self._states: dict[int, _State] = {}
        self._next_token = 1

    def _state(self, user_id: int) -> _State | None:
        state = self._states.get(user_id)
        if state is not None and self._now() - state.updated > self._ttl:
            del self._states[user_id]
            return None
        return state

    async def handle_text(self, user_id: int, text: str) -> Reply:
        state = self._state(user_id)
        history = tuple(state.history) if state else ()
        questions = state.questions if state else 0
        result = await self._parser.parse(text, user_id, history)
        match result:
            case Proposal():
                token = self._next_token
                self._next_token += 1
                self._states[user_id] = _State(self._now(), pending=(token, result.rule))
                return Confirm(result.summary, token)
            case Clarification():
                if questions >= MAX_CLARIFICATIONS:
                    self._states.pop(user_id, None)
                    return Info(f"I still could not understand the rule. {_FALLBACK}")
                turns: list[Turn] = [*history, ("user", text), ("assistant", result.question)]
                self._states[user_id] = _State(self._now(), turns, questions + 1)
                return Ask(result.question)
            case Unsupported():
                self._states.pop(user_id, None)
                return Info(f"{result.reason} {_FALLBACK}")
            case Failed():
                self._states.pop(user_id, None)
                return Info(result.reason)

    def confirm(self, user_id: int, token: int) -> Rule | None:
        """Return the pending rule once (and forget it), or None if stale or expired."""
        state = self._state(user_id)
        if state is None or state.pending is None or state.pending[0] != token:
            return None
        del self._states[user_id]
        return state.pending[1]

    def cancel(self, user_id: int) -> None:
        self._states.pop(user_id, None)
