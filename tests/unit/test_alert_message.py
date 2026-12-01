from datetime import UTC, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from deal_hunter.domain.alerts import Alert
from deal_hunter.domain.instruments import Instrument, Kind
from deal_hunter.domain.rules import (
    Basis,
    Direction,
    DropFromHigh,
    PctChange,
    PriceBelow,
    Rsi,
    Rule,
)
from deal_hunter.services.messages import NOT_ADVICE, format_alert

ART = ZoneInfo("America/Argentina/Buenos_Aires")
AT = datetime(2026, 12, 1, 15, 30, tzinfo=UTC)
D = Decimal


def alert(facts: dict[str, Decimal]) -> Alert:
    return Alert(rule_id=1, dedupe_key="k", fired_at=AT, facts=facts)


def rule(condition: object, basis: Basis = Basis.ARS) -> Rule:
    return Rule(
        owner_id=1,
        instrument=Instrument("NVDA", Kind.CEDEAR),
        condition=condition,  # type: ignore[arg-type]
        basis=basis,
        id=1,
    )


def test_every_alert_ends_with_the_not_advice_notice() -> None:
    text = format_alert(
        rule(PriceBelow(D(10000))), alert({"price": D(9000), "threshold": D(10000)}), ART
    )
    assert text.rstrip().endswith(NOT_ADVICE)


def test_price_below_message_quotes_the_numbers_and_local_time() -> None:
    text = format_alert(
        rule(PriceBelow(D(10000))), alert({"price": D(9000), "threshold": D(10000)}), ART
    )
    assert "NVDA" in text and "price below 10,000" in text
    assert "ARS 9,000.00" in text and "12:30" in text  # 15:30 UTC is 12:30 in Argentina


def test_drop_from_high_message() -> None:
    facts = {"high": D(100), "last_close": D("88.5"), "drop_pct": D("11.5")}
    text = format_alert(rule(DropFromHigh(D(10), 90)), alert(facts), ART)
    assert "11.5%" in text and "90-day high" in text and "100.00" in text and "88.50" in text


def test_rsi_message() -> None:
    text = format_alert(rule(Rsi(Direction.BELOW, D(30))), alert({"rsi": D("27.456")}), ART)
    assert "RSI(14)" in text and "27.5" in text


def test_pct_change_message() -> None:
    text = format_alert(
        rule(PctChange(Direction.BELOW, D(10), 30)), alert({"change_pct": D("-12.34")}), ART
    )
    assert "-12.3%" in text and "30 days" in text


def test_underlying_alerts_say_the_price_is_the_us_stock_in_dollars() -> None:
    text = format_alert(
        rule(PriceBelow(D(100)), Basis.UNDERLYING_USD),
        alert({"price": D("95.5"), "threshold": D(100)}),
        ART,
    )
    assert "USD 95.50" in text and "US stock" in text


def test_explanation_goes_before_the_notice_and_is_optional() -> None:
    r, a = rule(PriceBelow(D(10000))), alert({"price": D(9000), "threshold": D(10000)})
    plain = format_alert(r, a, ART)
    with_why = format_alert(r, a, ART, explanation="It is under the threshold.")
    assert "Why:" not in plain
    assert "Why: It is under the threshold." in with_why
    assert with_why.index("Why:") < with_why.index(NOT_ADVICE)
    assert with_why.rstrip().endswith(NOT_ADVICE)


def test_all_of_alert_quotes_the_numbers_of_every_part() -> None:
    from deal_hunter.domain.rules import AllOf

    cond = AllOf((DropFromHigh(D(10), 90), Rsi(Direction.BELOW, D(30))))
    facts = {"high": D(12000), "last_close": D(10500), "drop_pct": D("12.5"), "rsi": D("28.4")}
    text = format_alert(rule(cond), alert(facts), ART)
    assert "falls 10% from its 90-day high AND RSI(14) below 30" in text
    assert "12.5% below its 90-day high" in text and "RSI(14) is 28.4" in text
