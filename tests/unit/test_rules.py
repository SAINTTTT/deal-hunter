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

NVDA = Instrument("NVDA", Kind.CEDEAR)
GGAL = Instrument("GGAL", Kind.STOCK)


# ---- condition validation -----------------------------------------------------
@pytest.mark.parametrize(
    "build",
    [
        lambda: PriceBelow(Decimal(0)),
        lambda: PriceBelow(Decimal(-5)),
        lambda: DropFromHigh(Decimal(0), 90),
        lambda: DropFromHigh(Decimal(101), 90),
        lambda: DropFromHigh(Decimal(10), 0),
        lambda: Rsi(Direction.BELOW, Decimal(-1)),
        lambda: Rsi(Direction.BELOW, Decimal(101)),
        lambda: Rsi(Direction.BELOW, Decimal(30), period=1),
        lambda: PctChange(Direction.BELOW, Decimal(0), 30),
        lambda: PctChange(Direction.BELOW, Decimal(10), 0),
    ],
)
def test_invalid_conditions_are_rejected(build) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ValueError):
        build()


def test_conditions_describe_themselves_for_the_rules_list() -> None:
    assert PriceBelow(Decimal(10000)).describe() == "price below 10,000"
    assert DropFromHigh(Decimal(10), 90).describe() == "falls 10% from its 90-day high"
    assert Rsi(Direction.BELOW, Decimal(30)).describe() == "RSI(14) below 30"
    assert PctChange(Direction.ABOVE, Decimal(5), 7).describe() == "rises 5% over 7 days"
    assert PctChange(Direction.BELOW, Decimal(10), 30).describe() == "falls 10% over 30 days"


# ---- rule ----------------------------------------------------------------------
def make_rule(**kw: object) -> Rule:
    values: dict[str, object] = {
        "owner_id": 1,
        "instrument": NVDA,
        "condition": PriceBelow(Decimal(10000)),
    }
    values.update(kw)
    return Rule(**values)  # type: ignore[arg-type]


def test_new_rule_defaults() -> None:
    rule = make_rule()
    assert rule.basis is Basis.ARS
    assert rule.state is RuleState.ARMED
    assert rule.cooldown_days == 7
    assert rule.last_fired_at is None


def test_underlying_usd_is_only_for_cedears() -> None:
    assert make_rule(basis=Basis.UNDERLYING_USD).basis is Basis.UNDERLYING_USD
    with pytest.raises(ValueError, match="underlying"):
        make_rule(instrument=GGAL, basis=Basis.UNDERLYING_USD)


def test_cooldown_cannot_be_negative() -> None:
    with pytest.raises(ValueError, match="cooldown"):
        make_rule(cooldown_days=-1)


# ---- AllOf (several conditions, all must hold) ----------------------------------------
from deal_hunter.domain.rules import AllOf  # noqa: E402

DROP = DropFromHigh(Decimal(10), 90)
RSI_LOW = Rsi(Direction.BELOW, Decimal(30))


def test_all_of_describes_every_part() -> None:
    text = AllOf((DROP, RSI_LOW)).describe()
    assert text == "falls 10% from its 90-day high AND RSI(14) below 30"


@pytest.mark.parametrize(
    "parts",
    [
        (DROP,),  # one is not a combination
        (DROP, RSI_LOW, PriceBelow(Decimal(5)), PctChange(Direction.BELOW, Decimal(5), 7)),  # 4
        (DROP, DropFromHigh(Decimal(20), 30)),  # same type twice
        (DROP, AllOf((RSI_LOW, PriceBelow(Decimal(5))))),  # nested
    ],
)
def test_invalid_all_of_is_rejected(parts: tuple[object, ...]) -> None:
    with pytest.raises(ValueError):
        AllOf(parts)  # type: ignore[arg-type]


def test_all_of_is_hashable_and_comparable() -> None:
    assert AllOf((DROP, RSI_LOW)) == AllOf((DROP, RSI_LOW))
    assert len({AllOf((DROP, RSI_LOW)), AllOf((DROP, RSI_LOW))}) == 1
