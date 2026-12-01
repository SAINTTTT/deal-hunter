import json
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from deal_hunter.adapters.llm.fake import FakeLlm
from deal_hunter.domain.alerts import Alert
from deal_hunter.domain.errors import LlmError
from deal_hunter.domain.instruments import Instrument, Kind
from deal_hunter.domain.rules import DropFromHigh, PriceBelow, Rule
from deal_hunter.services.explain import AlertExplainer, allowed_numbers, is_grounded

D = Decimal
OWNER = 987654321
NOW = datetime(2026, 12, 1, 15, tzinfo=UTC)
DROP_RULE = Rule(OWNER, Instrument("NVDA", Kind.CEDEAR), DropFromHigh(D(10), 90), id=7)
DROP_FACTS = {"high": D("12000.00"), "last_close": D("10560.00"), "drop_pct": D("12.0")}
DROP_ALERT = Alert(7, "k", NOW, DROP_FACTS)


def answer(text: str) -> str:
    return json.dumps({"explanation": text})


def explainer(*script: str | Exception) -> tuple[AlertExplainer, FakeLlm]:
    llm = FakeLlm(script)
    return AlertExplainer(llm), llm


def test_numbers_that_come_from_facts_or_the_rule_are_grounded() -> None:
    allowed = allowed_numbers(DROP_RULE, DROP_ALERT)
    ok = "The last close of 10,560 is 12.0% below its 90-day high of 12,000.00; the rule asked 10%."
    assert is_grounded(ok, allowed)
    assert is_grounded("It fell 12% from its high.", allowed)  # rounding of 12.0 is fine


@pytest.mark.parametrize(
    "text",
    [
        "It fell 15% from its high.",  # invented number
        "The last close of 10,000 is low.",
        "It is 12.0% below the high of 11,000.",
    ],
)
def test_invented_numbers_are_rejected(text: str) -> None:
    assert not is_grounded(text, allowed_numbers(DROP_RULE, DROP_ALERT))


def test_text_without_numbers_is_fine() -> None:
    assert is_grounded("The price fell below its recent high.", set())


async def test_a_grounded_explanation_is_returned() -> None:
    e, _ = explainer(answer("The last close is 12.0% below its 90-day high of 12,000."))
    text = await e(DROP_RULE, DROP_ALERT)
    assert text == "The last close is 12.0% below its 90-day high of 12,000."


@pytest.mark.parametrize(
    "bad",
    [
        answer("It fell 15% from its high."),  # invented number
        answer("It is down 12.0%, so you should buy now."),  # advice
        answer("Es hora de comprar, bajó 12.0%."),  # advice in Spanish
        answer("x" * 400),  # too long
        answer(""),
        "not json at all",
        json.dumps({"other": "field"}),
        json.dumps({"explanation": "ok", "extra": 1}),
    ],
)
async def test_bad_explanations_fall_back_to_none(bad: str) -> None:
    e, _ = explainer(bad)
    assert await e(DROP_RULE, DROP_ALERT) is None


async def test_provider_failure_falls_back_to_none() -> None:
    e, _ = explainer(LlmError("quota"))
    assert await e(DROP_RULE, DROP_ALERT) is None


async def test_the_prompt_has_the_facts_and_no_owner_id() -> None:
    e, llm = explainer(answer("ok"))
    await e(DROP_RULE, DROP_ALERT)
    system, user = llm.calls[0]
    assert "NVDA" in user and "12000" in user and "falls 10%" in user
    assert str(OWNER) not in system + user
    assert "not advice" in system.lower() or "never" in system.lower()


async def test_price_rule_numbers_are_grounded_too() -> None:
    rule = Rule(OWNER, Instrument("NVDA", Kind.CEDEAR), PriceBelow(D(10000)), id=1)
    alert = Alert(1, "k", NOW, {"price": D("9000.00"), "threshold": D(10000)})
    e, _ = explainer(answer("The price of 9,000 is under the 10,000 threshold."))
    assert await e(rule, alert) is not None


async def test_all_of_numbers_from_every_part_are_grounded() -> None:
    from deal_hunter.domain.rules import AllOf, Direction, Rsi

    rule = Rule(
        OWNER,
        Instrument("NVDA", Kind.CEDEAR),
        AllOf((DropFromHigh(D(10), 90), Rsi(Direction.BELOW, D(30)))),
        id=1,
    )
    alert = Alert(
        1,
        "k",
        NOW,
        {"high": D(12000), "last_close": D(10500), "drop_pct": D("12.5"), "rsi": D("28.4")},
    )
    e, _ = explainer(answer("It fell 12.5% from its 90-day high and RSI(14) is 28.4, under 30."))
    assert await e(rule, alert) is not None
