"""Natural language -> candidate rule. The model proposes; code validates and the user confirms.

Decision order (structure first, not the model's own confidence, which is badly calibrated):
valid schema -> known ticker -> domain validation -> confirmation by the user.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from deal_hunter.domain.errors import LlmError
from deal_hunter.domain.instruments import Instrument
from deal_hunter.domain.ports import LlmClient
from deal_hunter.domain.rules import Rule
from deal_hunter.services.commands import basis_label
from deal_hunter.services.nl_schema import (
    CandidateRejectedError,
    ClarificationAnswer,
    InvalidAnswerError,
    RuleAnswer,
    parse_answer,
    to_rule,
)
from deal_hunter.services.prompts import build_system_prompt

log = logging.getLogger(__name__)

MAX_INPUT_CHARS = 500
Turn = tuple[Literal["user", "assistant"], str]


@dataclass(frozen=True)
class Proposal:
    rule: Rule  # not saved yet: the user must confirm
    summary: str


@dataclass(frozen=True)
class Clarification:
    question: str


@dataclass(frozen=True)
class Unsupported:
    reason: str


@dataclass(frozen=True)
class Failed:
    reason: str  # safe to show to the user


ParseResult = Proposal | Clarification | Unsupported | Failed

_LLM_DOWN = "I could not reach the language model right now. Use /alert instead (see /help)."
_NOT_UNDERSTOOD = "I could not understand that. Try rephrasing, or use /alert (see /help)."


class RuleParser:
    def __init__(self, llm: LlmClient, universe: Sequence[Instrument]) -> None:
        self._llm = llm
        self._universe = list(universe)
        self._system = build_system_prompt(universe)

    async def parse(self, text: str, owner_id: int, history: Sequence[Turn] = ()) -> ParseResult:
        message = text.strip()
        if not message:
            return Failed(
                "Please write the rule you want, for example: alert me if NVDA drops 10%."
            )
        if len(message) > MAX_INPUT_CHARS:
            return Failed(f"That message is too long (max {MAX_INPUT_CHARS} characters).")

        user = _user_prompt(message, history)
        answer = None
        error = ""
        for attempt in range(2):  # the first try plus ONE repair attempt
            prompt = user if attempt == 0 else _repair_prompt(user, error)
            try:
                response = await self._llm.complete_json(self._system, prompt)
            except LlmError as exc:
                # Provider errors (quota, outage) are not retried: retries also count as usage.
                log.warning("llm call failed: %s", exc)
                return Failed(_LLM_DOWN)
            log.info(
                "llm model=%s latency_ms=%.0f usage=%s",
                response.model,
                response.latency_ms,
                response.usage,
            )
            try:
                answer = parse_answer(response.text)
                break
            except InvalidAnswerError as exc:
                error = str(exc)
                log.warning("invalid model answer (attempt %d): %s", attempt + 1, error)
        if answer is None:
            return Failed(_NOT_UNDERSTOOD)

        if isinstance(answer, ClarificationAnswer):
            return Clarification(answer.question)
        if not isinstance(answer, RuleAnswer):
            return Unsupported(answer.reason)
        try:
            rule = to_rule(answer.rule, owner_id, self._universe, source_text=message)
        except CandidateRejectedError as exc:
            return Unsupported(str(exc))
        return Proposal(
            rule, f"{rule.instrument.ticker}: {rule.condition.describe()} ({basis_label(rule)})"
        )


def _user_prompt(message: str, history: Sequence[Turn]) -> str:
    parts = []
    if history:
        parts.append("Previous turns of this conversation:")
        parts += [f"[{role}] {content}" for role, content in history]
    parts.append("Current message:")
    parts.append(f"<user_message>{message}</user_message>")
    return "\n".join(parts)


def _repair_prompt(user: str, error: str) -> str:
    return (
        f"{user}\n\nYour previous answer was invalid: {error}. "
        "Reply again with ONLY a valid JSON object in one of the three shapes."
    )
