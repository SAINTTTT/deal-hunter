import re
from decimal import Decimal

import pytest

from deal_hunter.domain.instruments import Instrument, Kind
from deal_hunter.domain.rules import (
    Basis,
    Direction,
    DropFromHigh,
    PctChange,
    PriceBelow,
    Rsi,
    Rule,
    RuleState,
)
from deal_hunter.services.commands import (
    CommandError,
    format_rule_created,
    format_rules,
    parse_alert,
    parse_rule_id,
)
from deal_hunter.services.messages import HELP_TEXT, NOT_ADVICE

NVDA = Instrument("NVDA", Kind.CEDEAR)
GGAL = Instrument("GGAL", Kind.STOCK)
UNIVERSE = [NVDA, GGAL]
D = Decimal


def parse(text: str) -> Rule:
    return parse_alert(text, owner_id=42, universe=UNIVERSE)


def test_price_below() -> None:
    rule = parse("NVDA below 10000")
    assert rule.condition == PriceBelow(D(10000))
    assert rule.instrument == NVDA and rule.owner_id == 42 and rule.basis is Basis.ARS


def test_drop_from_high() -> None:
    assert parse("NVDA drop 10 90").condition == DropFromHigh(D(10), 90)


def test_rsi_below_and_above() -> None:
    assert parse("NVDA rsi below 30").condition == Rsi(Direction.BELOW, D(30))
    assert parse("NVDA rsi above 70").condition == Rsi(Direction.ABOVE, D(70))


def test_change_sign_gives_the_direction() -> None:
    assert parse("NVDA change -10 30").condition == PctChange(Direction.BELOW, D(10), 30)
    assert parse("NVDA change +10 30").condition == PctChange(Direction.ABOVE, D(10), 30)
    assert parse("NVDA change 10 30").condition == PctChange(Direction.ABOVE, D(10), 30)


def test_usd_suffix_switches_to_the_underlying() -> None:
    rule = parse("NVDA below 120 usd")
    assert rule.basis is Basis.UNDERLYING_USD and rule.condition == PriceBelow(D(120))


def test_input_is_case_insensitive_and_accepts_decimal_comma() -> None:
    rule = parse("  nvda BELOW 10000,5 ")
    assert rule.instrument == NVDA and rule.condition == PriceBelow(D("10000.5"))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", "Usage"),
        ("NVDA", "Usage"),
        ("TSLA below 10", "do not track TSLA"),
        ("NVDA sideways 10", "Unknown condition"),
        ("NVDA below", "Usage"),
        ("NVDA below abc", "number"),
        ("NVDA below -5", "Invalid rule"),
        ("NVDA drop 10", "Usage"),
        ("NVDA drop 10 many", "whole number"),
        ("NVDA rsi 30", "Usage"),
        ("NVDA rsi under 30", "below or above"),
        ("NVDA rsi below 130", "Invalid rule"),
        ("NVDA change 0 30", "Invalid rule"),
        ("GGAL below 5000 usd", "underlying"),  # a local stock has no underlying
        ("NVDA below 100 euro", "Usage"),
    ],
)
def test_bad_commands_give_a_helpful_error(text: str, expected: str) -> None:
    with pytest.raises(CommandError, match=expected):
        parse(text)


def test_parse_rule_id() -> None:
    assert parse_rule_id("7", "/mute") == 7
    for bad in ("", "x", "1 2", "-3"):
        with pytest.raises(CommandError, match="Usage: /mute"):
            parse_rule_id(bad, "/mute")


def test_rules_list_shows_id_condition_basis_and_state() -> None:
    rules = [
        Rule(42, NVDA, PriceBelow(D(10000)), id=1),
        Rule(42, NVDA, PriceBelow(D(120)), basis=Basis.UNDERLYING_USD, state=RuleState.MUTED, id=2),
    ]
    text = format_rules(rules)
    assert "#1 NVDA: price below 10,000 (ARS) - armed" in text
    assert "#2 NVDA: price below 120 (USD, US stock) - muted" in text


def test_empty_rules_list_points_to_help() -> None:
    assert "/help" in format_rules([])


def test_created_message_confirms_the_rule_and_the_cooldown() -> None:
    text = format_rule_created(Rule(42, NVDA, PriceBelow(D(10000)), id=3))
    assert "#3" in text and "price below 10,000" in text and "7 days" in text
    assert NOT_ADVICE in text


# ---- /help documents every command, and its examples really work ----------------------------
def test_help_documents_every_command() -> None:
    for command in ("/price", "/alert", "/rules", "/mute", "/unmute", "/delete", "/help"):
        assert command in HELP_TEXT, command
    assert NOT_ADVICE in HELP_TEXT


def test_every_alert_example_in_help_is_accepted_by_the_parser() -> None:
    examples = re.findall(r"^\s*/alert ([A-Za-z].+?) - ", HELP_TEXT, flags=re.MULTILINE)
    assert len(examples) >= 5
    for example in examples:
        assert parse(example).owner_id == 42, example


def test_help_mentions_natural_language_and_privacy_only_when_it_is_on() -> None:
    from deal_hunter.services.messages import help_text

    off, on = help_text(False), help_text(True)
    assert "Natural language" not in off
    assert "Natural language" in on and "Google" in on and "personal data" in on
    assert on.endswith(NOT_ADVICE) and off.endswith(NOT_ADVICE)
    assert off == HELP_TEXT
