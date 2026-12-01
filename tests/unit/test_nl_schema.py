"""The LLM output is untrusted input: strict parsing, then conversion to a domain Rule."""

import json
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
)
from deal_hunter.services.nl_schema import (
    CandidateRejectedError,
    ClarificationAnswer,
    InvalidAnswerError,
    RuleAnswer,
    UnsupportedAnswer,
    parse_answer,
    to_rule,
)

NVDA = Instrument("NVDA", Kind.CEDEAR)
GGAL = Instrument("GGAL", Kind.STOCK)
UNIVERSE = [NVDA, GGAL]
D = Decimal


def rule_json(condition: dict[str, object], ticker: str = "NVDA", **extra: object) -> str:
    return json.dumps(
        {"status": "rule", "rule": {"ticker": ticker, "condition": condition, **extra}}
    )


# ---- parsing: valid answers ----------------------------------------------------------
def test_price_below_answer() -> None:
    answer = parse_answer(rule_json({"type": "price_below", "threshold": 10000.5}))
    assert isinstance(answer, RuleAnswer)
    assert answer.rule.ticker == "NVDA" and answer.rule.basis == "ars"
    assert answer.rule.condition.threshold == D("10000.5")  # type: ignore[union-attr]


@pytest.mark.parametrize(
    "condition",
    [
        {"type": "drop_from_high", "percent": 10, "window_days": 90},
        {"type": "rsi", "direction": "below", "threshold": 30},
        {"type": "rsi", "direction": "above", "threshold": 70, "period": 14},
        {"type": "pct_change", "direction": "below", "percent": 10, "window_days": 30},
    ],
)
def test_every_condition_type_parses(condition: dict[str, object]) -> None:
    assert isinstance(parse_answer(rule_json(condition)), RuleAnswer)


def test_clarification_and_unsupported_answers() -> None:
    clarify = parse_answer(
        json.dumps(
            {
                "status": "needs_clarification",
                "question": "Below which price?",
                "missing": ["threshold"],
            }
        )
    )
    assert isinstance(clarify, ClarificationAnswer) and clarify.question == "Below which price?"
    unsupported = parse_answer(
        json.dumps({"status": "unsupported", "reason": "bonds are not tracked"})
    )
    assert isinstance(unsupported, UnsupportedAnswer)


def test_markdown_code_fences_around_the_json_are_tolerated() -> None:
    fenced = "```json\n" + rule_json({"type": "price_below", "threshold": 5}) + "\n```"
    assert isinstance(parse_answer(fenced), RuleAnswer)


# ---- parsing: everything suspicious is rejected -------------------------------------
@pytest.mark.parametrize(
    "text",
    [
        "not json at all",
        "",
        "[1, 2, 3]",
        json.dumps({"status": "rule"}),  # no rule
        json.dumps({"status": "launch_missiles"}),
        rule_json({"type": "moon_phase", "threshold": 1}),  # unknown condition
        rule_json({"type": "price_below"}),  # missing field
        rule_json({"type": "price_below", "threshold": 10, "stop_loss": 5}),  # invented field
        rule_json({"type": "price_below", "threshold": 10}, leverage=3),  # invented field
        rule_json({"type": "price_below", "threshold": -5}),
        rule_json({"type": "price_below", "threshold": 0}),
        rule_json({"type": "price_below", "threshold": "ten"}),
        rule_json({"type": "drop_from_high", "percent": 150, "window_days": 90}),
        rule_json({"type": "drop_from_high", "percent": 10, "window_days": 0}),
        rule_json({"type": "drop_from_high", "percent": 10, "window_days": 100000}),
        rule_json({"type": "rsi", "direction": "sideways", "threshold": 30}),
        rule_json({"type": "rsi", "direction": "below", "threshold": 130}),
        rule_json({"type": "price_below", "threshold": 10}, basis="euro"),
        json.dumps({"status": "needs_clarification", "question": ""}),
        json.dumps({"status": "needs_clarification", "question": "x" * 1000}),
    ],
)
def test_bad_answers_raise_invalid_answer(text: str) -> None:
    with pytest.raises(InvalidAnswerError):
        parse_answer(text)


def test_the_error_message_is_short_enough_to_feed_back_to_the_model() -> None:
    with pytest.raises(InvalidAnswerError) as info:
        parse_answer(rule_json({"type": "price_below", "threshold": -5}))
    assert 0 < len(str(info.value)) < 400


# ---- conversion to a domain rule ------------------------------------------------------
def convert(condition: dict[str, object], ticker: str = "NVDA", **extra: object):  # type: ignore[no-untyped-def]
    answer = parse_answer(rule_json(condition, ticker=ticker, **extra))
    assert isinstance(answer, RuleAnswer)
    return to_rule(answer.rule, owner_id=42, universe=UNIVERSE, source_text="my sentence")


def test_conversion_builds_the_domain_condition_and_keeps_the_source_text() -> None:
    rule = convert({"type": "drop_from_high", "percent": 10, "window_days": 90})
    assert rule.condition == DropFromHigh(D(10), 90)
    assert rule.instrument == NVDA and rule.owner_id == 42
    assert rule.basis is Basis.ARS and rule.source_text == "my sentence"


def test_all_condition_types_convert() -> None:
    assert convert({"type": "price_below", "threshold": 100}).condition == PriceBelow(D(100))
    assert convert({"type": "rsi", "direction": "below", "threshold": 30}).condition == Rsi(
        Direction.BELOW, D(30)
    )
    assert convert(
        {"type": "pct_change", "direction": "below", "percent": 10, "window_days": 30}
    ).condition == PctChange(Direction.BELOW, D(10), 30)


def test_underlying_basis_and_lowercase_ticker() -> None:
    rule = convert({"type": "price_below", "threshold": 120}, ticker="nvda", basis="underlying_usd")
    assert rule.basis is Basis.UNDERLYING_USD and rule.instrument == NVDA


def test_a_ticker_we_do_not_track_is_rejected_even_if_it_looks_real() -> None:
    with pytest.raises(CandidateRejectedError, match="do not track TSLA"):
        convert({"type": "price_below", "threshold": 100}, ticker="TSLA")


def test_domain_rules_still_apply_to_what_the_model_proposed() -> None:
    with pytest.raises(CandidateRejectedError, match="underlying"):
        convert({"type": "price_below", "threshold": 100}, ticker="GGAL", basis="underlying_usd")


# ---- combined conditions (all_of) -------------------------------------------------------
DROP = {"type": "drop_from_high", "percent": 10, "window_days": 90}
RSI = {"type": "rsi", "direction": "below", "threshold": 30}
PRICE = {"type": "price_below", "threshold": 100}


def all_of(*parts: dict[str, object]) -> dict[str, object]:
    return {"type": "all_of", "conditions": list(parts)}


def test_all_of_converts_to_the_domain_condition() -> None:
    from deal_hunter.domain.rules import AllOf

    rule = convert(all_of(DROP, RSI))
    assert rule.condition == AllOf((DropFromHigh(D(10), 90), Rsi(Direction.BELOW, D(30))))


@pytest.mark.parametrize(
    "bad",
    [
        all_of(DROP),  # one part
        all_of(
            DROP,
            RSI,
            PRICE,
            {"type": "pct_change", "direction": "below", "percent": 5, "window_days": 7},
        ),
        all_of(DROP, all_of(RSI, PRICE)),  # nested
        {"type": "all_of", "conditions": [DROP, RSI], "operator": "or"},  # invented field
        {"type": "any_of", "conditions": [DROP, RSI]},  # OR is not supported
        {"type": "all_of"},
    ],
)
def test_bad_combinations_are_invalid_answers(bad: dict[str, object]) -> None:
    with pytest.raises(InvalidAnswerError):
        parse_answer(rule_json(bad))


def test_a_combination_that_repeats_a_type_is_rejected_by_the_domain() -> None:
    other_drop = {"type": "drop_from_high", "percent": 20, "window_days": 30}
    with pytest.raises(CandidateRejectedError, match="repeat"):
        convert(all_of(DROP, other_drop))
