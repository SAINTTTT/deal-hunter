"""Strict schema for what the language model may answer, and its conversion to a Rule.

The model output is untrusted input. Pydantic rejects anything that does not match the
schema exactly (unknown fields, unknown condition types, numbers out of range). Only then
do we build a domain Rule, which applies its own validation again. The model never
executes anything and never decides whether an alert fires.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from deal_hunter.domain.instruments import Instrument
from deal_hunter.domain.rules import (
    AllOf,
    Basis,
    Condition,
    Direction,
    DropFromHigh,
    PctChange,
    PriceBelow,
    Rsi,
    Rule,
    SimpleCondition,
)

MAX_WINDOW_DAYS = 1825  # five years: beyond that we would not have the history anyway
MAX_TEXT = 300

PositiveDecimal = Annotated[Decimal, Field(gt=0, allow_inf_nan=False)]
Percent = Annotated[Decimal, Field(gt=0, le=100, allow_inf_nan=False)]
Days = Annotated[int, Field(ge=1, le=MAX_WINDOW_DAYS)]
Dir = Literal["below", "above"]


class _Strict(BaseModel):
    # forbid: an invented field (stop_loss, leverage...) is an error, not something to ignore
    model_config = ConfigDict(extra="forbid", frozen=True)


class PriceBelowC(_Strict):
    type: Literal["price_below"]
    threshold: PositiveDecimal


class DropFromHighC(_Strict):
    type: Literal["drop_from_high"]
    percent: Percent
    window_days: Days


class RsiC(_Strict):
    type: Literal["rsi"]
    direction: Dir
    threshold: Annotated[Decimal, Field(ge=0, le=100, allow_inf_nan=False)]
    period: Annotated[int, Field(ge=2, le=100)] = 14


class PctChangeC(_Strict):
    type: Literal["pct_change"]
    direction: Dir
    percent: Annotated[Decimal, Field(gt=0, le=1000, allow_inf_nan=False)]
    window_days: Days


SimpleCandidate = Annotated[
    PriceBelowC | DropFromHighC | RsiC | PctChangeC, Field(discriminator="type")
]


class AllOfC(_Strict):
    """Several simple conditions that must all hold. No nesting: parts are simple only."""

    type: Literal["all_of"]
    conditions: Annotated[list[SimpleCandidate], Field(min_length=2, max_length=3)]


CandidateCondition = Annotated[
    PriceBelowC | DropFromHighC | RsiC | PctChangeC | AllOfC, Field(discriminator="type")
]


class CandidateRule(_Strict):
    ticker: Annotated[str, Field(min_length=1, max_length=12)]
    basis: Literal["ars", "underlying_usd"] = "ars"
    condition: CandidateCondition


class RuleAnswer(_Strict):
    status: Literal["rule"]
    rule: CandidateRule


class ClarificationAnswer(_Strict):
    status: Literal["needs_clarification"]
    question: Annotated[str, Field(min_length=1, max_length=MAX_TEXT)]
    missing: Annotated[list[str], Field(max_length=10)] = []


class UnsupportedAnswer(_Strict):
    status: Literal["unsupported"]
    reason: Annotated[str, Field(min_length=1, max_length=MAX_TEXT)]


Answer = Annotated[
    RuleAnswer | ClarificationAnswer | UnsupportedAnswer, Field(discriminator="status")
]
_ANSWER = TypeAdapter(Answer)
_FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)


class InvalidAnswerError(Exception):
    """The model's text is not a valid answer. The message is short: it can be sent back."""


class CandidateRejectedError(Exception):
    """A well-formed candidate that we still refuse (unknown ticker, domain rule broken)."""


def parse_answer(text: str) -> RuleAnswer | ClarificationAnswer | UnsupportedAnswer:
    stripped = text.strip()
    fenced = _FENCE.match(stripped)
    if fenced:  # some models wrap JSON in a markdown block even when told not to
        stripped = fenced.group(1)
    try:
        data = json.loads(stripped)
    except ValueError:
        raise InvalidAnswerError("the answer is not valid JSON") from None
    try:
        return _ANSWER.validate_python(data)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()[:3]
        )
        raise InvalidAnswerError(problems[:350]) from None


def _condition(c: CandidateCondition) -> Condition:
    if isinstance(c, AllOfC):
        return AllOf(tuple(_simple(p) for p in c.conditions))
    return _simple(c)


def _simple(c: PriceBelowC | DropFromHighC | RsiC | PctChangeC) -> SimpleCondition:
    match c:
        case PriceBelowC():
            return PriceBelow(c.threshold)
        case DropFromHighC():
            return DropFromHigh(c.percent, c.window_days)
        case RsiC():
            return Rsi(Direction(c.direction), c.threshold, c.period)
        case PctChangeC():
            return PctChange(Direction(c.direction), c.percent, c.window_days)


def to_rule(
    candidate: CandidateRule, owner_id: int, universe: Sequence[Instrument], source_text: str
) -> Rule:
    ticker = candidate.ticker.strip().upper()
    instrument = next((i for i in universe if i.ticker == ticker), None)
    if instrument is None:
        raise CandidateRejectedError(f"I do not track {ticker}")
    try:
        return Rule(
            owner_id=owner_id,
            instrument=instrument,
            condition=_condition(candidate.condition),
            basis=Basis(candidate.basis),
            source_text=source_text,
        )
    except ValueError as exc:  # the domain applies its own rules again
        raise CandidateRejectedError(str(exc)) from None
