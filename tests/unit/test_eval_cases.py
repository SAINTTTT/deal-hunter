"""The eval seed file must stay well formed. This does NOT measure accuracy: the runner with
real model results belongs to stage 4."""

import json
from pathlib import Path

from deal_hunter.config import DEFAULT_UNIVERSE, parse_instruments
from deal_hunter.services.nl_schema import RuleAnswer

CASES = Path(__file__).parents[2] / "evals" / "parser_cases.jsonl"
STATUSES = {"rule", "needs_clarification", "unsupported"}
TRACKED = {i.ticker for i in parse_instruments(DEFAULT_UNIVERSE)}


def load() -> list[dict[str, object]]:
    return [json.loads(line) for line in CASES.read_text().splitlines() if line.strip()]


def test_cases_have_unique_ids_and_a_known_expected_status() -> None:
    cases = load()
    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids))
    assert all(c["expected_status"] in STATUSES for c in cases)
    assert all(isinstance(c["text"], str) and c["text"] for c in cases)


def test_every_status_has_several_cases() -> None:
    cases = load()
    for status in STATUSES:
        assert sum(c["expected_status"] == status for c in cases) >= 3, status


def test_expected_rules_are_valid_for_the_schema_and_the_universe() -> None:
    for case in load():
        if case["expected_status"] != "rule":
            assert "expected_rule" not in case, case["id"]
            continue
        answer = RuleAnswer.model_validate({"status": "rule", "rule": case["expected_rule"]})
        assert answer.rule.ticker in TRACKED, case["id"]


def test_cases_cover_spanish_and_english_and_every_condition_type() -> None:
    cases = load()
    types = {c["expected_rule"]["condition"]["type"] for c in cases if "expected_rule" in c}  # type: ignore[index]
    assert types == {"price_below", "drop_from_high", "rsi", "pct_change", "all_of"}
    assert any(c["lang"] == "en" for c in cases) and any(c["lang"] == "es" for c in cases)
