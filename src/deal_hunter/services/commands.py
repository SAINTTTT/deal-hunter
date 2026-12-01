"""Parse and format the bot's rule commands. Pure functions: no Telegram, no database.

Stage 3 adds natural language on top of the same Rule objects; these commands stay as a
precise fallback.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal, InvalidOperation

from deal_hunter.domain.instruments import Instrument
from deal_hunter.domain.rules import (
    Basis,
    Condition,
    Direction,
    DropFromHigh,
    PctChange,
    PriceBelow,
    Rsi,
    Rule,
)
from deal_hunter.services.messages import NOT_ADVICE

USAGE = "Usage: /alert TICKER CONDITION [usd]. See /help for examples."


class CommandError(Exception):
    """The user typed something we cannot use. The message is safe to show to them."""


def _number(token: str) -> Decimal:
    try:
        value = Decimal(token.replace(",", "."))  # Argentine users write 10,5
    except InvalidOperation:
        raise CommandError(f"'{token}' is not a number") from None
    if not value.is_finite():
        raise CommandError(f"'{token}' is not a number")
    return value


def _whole_number(token: str) -> int:
    if not token.isdigit():
        raise CommandError(f"'{token}' is not a whole number of days")
    return int(token)


def _condition(words: list[str]) -> Condition:
    """words: the tokens after the ticker, without the optional trailing 'usd'."""
    if not words:
        raise CommandError(USAGE)
    kind, args = words[0], words[1:]
    try:
        match kind:
            case "below":
                if len(args) != 1:
                    raise CommandError("Usage: /alert TICKER below PRICE")
                return PriceBelow(_number(args[0]))
            case "drop":
                if len(args) != 2:
                    raise CommandError("Usage: /alert TICKER drop PERCENT DAYS")
                return DropFromHigh(_number(args[0]), _whole_number(args[1]))
            case "rsi":
                if len(args) != 2:
                    raise CommandError("Usage: /alert TICKER rsi below|above LEVEL")
                if args[0] not in ("below", "above"):
                    raise CommandError("For rsi use below or above")
                return Rsi(Direction(args[0]), _number(args[1]))
            case "change":
                if len(args) != 2:
                    raise CommandError("Usage: /alert TICKER change PERCENT DAYS (negative = fall)")
                percent = _number(args[0])
                direction = Direction.BELOW if percent < 0 else Direction.ABOVE
                return PctChange(direction, abs(percent), _whole_number(args[1]))
            case _:
                raise CommandError(
                    f"Unknown condition '{kind}'. Use below, drop, rsi or change. See /help."
                )
    except ValueError as exc:  # raised by the domain validation (e.g. negative price)
        raise CommandError(f"Invalid rule: {exc}") from None


def parse_alert(args: str, owner_id: int, universe: Sequence[Instrument]) -> Rule:
    """Turn the text after /alert into a Rule, or raise CommandError with a helpful message."""
    tokens = args.lower().split()
    if len(tokens) < 2:
        raise CommandError(USAGE)
    ticker, words = tokens[0].upper(), tokens[1:]
    basis = Basis.ARS
    if words[-1] == "usd":
        basis, words = Basis.UNDERLYING_USD, words[:-1]
    instrument = next((i for i in universe if i.ticker == ticker), None)
    if instrument is None:
        tracked = ", ".join(sorted({i.ticker for i in universe}))
        raise CommandError(f"I do not track {ticker}. Tracked: {tracked}")
    condition = _condition(words)
    try:
        return Rule(owner_id=owner_id, instrument=instrument, condition=condition, basis=basis)
    except ValueError as exc:
        raise CommandError(f"Invalid rule: {exc}") from None


def parse_rule_id(args: str, command: str) -> int:
    text = args.strip()
    if not text.isdigit():
        raise CommandError(f"Usage: {command} RULE_ID")
    return int(text)


def _basis_label(rule: Rule) -> str:
    return "USD, US stock" if rule.basis is Basis.UNDERLYING_USD else "ARS"


def format_rules(rules: Sequence[Rule]) -> str:
    if not rules:
        return "You have no rules. Create one with /alert (see /help)."
    lines = [
        f"#{r.id} {r.instrument.ticker}: {r.condition.describe()} "
        f"({_basis_label(r)}) - {r.state.value}"
        for r in rules
    ]
    return "\n".join(lines)


def format_rule_created(rule: Rule) -> str:
    return (
        f"Rule #{rule.id} created: {rule.instrument.ticker} {rule.condition.describe()} "
        f"({_basis_label(rule)}).\n"
        f"After it fires, this rule stays quiet for {rule.cooldown_days} days.\n\n{NOT_ADVICE}"
    )
