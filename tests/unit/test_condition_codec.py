from decimal import Decimal

import pytest

from deal_hunter.adapters.db.condition_codec import condition_from_json, condition_to_json
from deal_hunter.domain.rules import (
    AllOf,
    Condition,
    Direction,
    DropFromHigh,
    PctChange,
    PriceBelow,
    Rsi,
)

CASES: list[Condition] = [
    PriceBelow(Decimal("10000.50")),
    DropFromHigh(Decimal(10), 90),
    Rsi(Direction.BELOW, Decimal(30), period=14),
    PctChange(Direction.ABOVE, Decimal("7.5"), 30),
    AllOf((DropFromHigh(Decimal(10), 90), Rsi(Direction.BELOW, Decimal(30)))),
    AllOf((PriceBelow(Decimal("10000.50")), PctChange(Direction.BELOW, Decimal(5), 7))),
]


@pytest.mark.parametrize("condition", CASES)
def test_every_condition_survives_a_round_trip(condition: Condition) -> None:
    assert condition_from_json(condition_to_json(condition)) == condition


def test_json_is_plain_and_has_a_type_tag() -> None:
    data = condition_to_json(PriceBelow(Decimal("10000.50")))
    assert data == {"type": "price_below", "threshold": "10000.50"}  # Decimal as string: no float


def test_unknown_type_is_an_error_not_a_guess() -> None:
    with pytest.raises(ValueError, match="unknown condition type"):
        condition_from_json({"type": "moon_phase"})


def test_stored_values_are_validated_again_when_loaded() -> None:
    with pytest.raises(ValueError):
        condition_from_json({"type": "price_below", "threshold": "-1"})


def test_all_of_json_keeps_the_order_and_types_of_its_parts() -> None:
    data = condition_to_json(
        AllOf((DropFromHigh(Decimal(10), 90), Rsi(Direction.BELOW, Decimal(30))))
    )
    assert data["type"] == "all_of"
    assert [c["type"] for c in data["conditions"]] == ["drop_from_high", "rsi"]


def test_rows_stored_before_all_of_existed_still_load() -> None:
    old = {"type": "drop_from_high", "percent": "10", "window_days": 90}
    assert condition_from_json(old) == DropFromHigh(Decimal(10), 90)


def test_nested_all_of_in_stored_data_is_rejected() -> None:
    inner = condition_to_json(
        AllOf((DropFromHigh(Decimal(10), 90), Rsi(Direction.BELOW, Decimal(30))))
    )
    bad = {"type": "all_of", "conditions": [inner, {"type": "price_below", "threshold": "5"}]}
    with pytest.raises(ValueError):
        condition_from_json(bad)


def test_all_of_with_a_single_part_in_stored_data_is_rejected() -> None:
    with pytest.raises(ValueError):
        condition_from_json(
            {"type": "all_of", "conditions": [{"type": "price_below", "threshold": "5"}]}
        )
