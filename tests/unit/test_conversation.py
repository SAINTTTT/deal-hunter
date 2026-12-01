import json
from datetime import UTC, datetime, timedelta

from deal_hunter.adapters.llm.fake import FakeLlm
from deal_hunter.domain.instruments import Instrument, Kind
from deal_hunter.services.conversation import Ask, Confirm, Conversations, Info
from deal_hunter.services.parser import RuleParser

NVDA = Instrument("NVDA", Kind.CEDEAR)
USER = 1
OTHER = 2

RULE = json.dumps(
    {
        "status": "rule",
        "rule": {
            "ticker": "NVDA",
            "condition": {"type": "drop_from_high", "percent": 10, "window_days": 90},
        },
    }
)
ASK = json.dumps(
    {"status": "needs_clarification", "question": "Which price?", "missing": ["price"]}
)
NO = json.dumps({"status": "unsupported", "reason": "I cannot combine conditions."})


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 1, 15, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


def make(*script: str) -> tuple[Conversations, FakeLlm, Clock]:
    llm = FakeLlm(script)
    clock = Clock()
    return Conversations(RuleParser(llm, [NVDA]), now=clock), llm, clock


async def test_clear_message_asks_for_confirmation_and_does_not_save() -> None:
    conv, _, _ = make(RULE)
    reply = await conv.handle_text(USER, "avisame si NVDA cae 10%")
    assert isinstance(reply, Confirm)
    assert "NVDA" in reply.summary
    rule = conv.confirm(USER, reply.token)
    assert rule is not None and rule.owner_id == USER


async def test_confirm_works_once() -> None:
    conv, _, _ = make(RULE)
    reply = await conv.handle_text(USER, "x")
    assert isinstance(reply, Confirm)
    assert conv.confirm(USER, reply.token) is not None
    assert conv.confirm(USER, reply.token) is None


async def test_cancel_discards_the_pending_rule() -> None:
    conv, _, _ = make(RULE)
    reply = await conv.handle_text(USER, "x")
    assert isinstance(reply, Confirm)
    conv.cancel(USER)
    assert conv.confirm(USER, reply.token) is None


async def test_old_button_does_not_confirm_a_newer_proposal() -> None:
    conv, _, _ = make(RULE, RULE)
    first = await conv.handle_text(USER, "x")
    second = await conv.handle_text(USER, "y")
    assert isinstance(first, Confirm) and isinstance(second, Confirm)
    assert first.token != second.token
    assert conv.confirm(USER, first.token) is None
    assert conv.confirm(USER, second.token) is not None


async def test_confirmation_expires() -> None:
    conv, _, clock = make(RULE)
    reply = await conv.handle_text(USER, "x")
    assert isinstance(reply, Confirm)
    clock.now += timedelta(minutes=11)
    assert conv.confirm(USER, reply.token) is None


async def test_users_do_not_share_state() -> None:
    conv, _, _ = make(RULE)
    reply = await conv.handle_text(USER, "x")
    assert isinstance(reply, Confirm)
    assert conv.confirm(OTHER, reply.token) is None


async def test_clarification_keeps_the_conversation_for_the_next_message() -> None:
    conv, llm, _ = make(ASK, RULE)
    first = await conv.handle_text(USER, "avisame si NVDA baja")
    assert isinstance(first, Ask) and first.question == "Which price?"
    second = await conv.handle_text(USER, "a 10000")
    assert isinstance(second, Confirm)
    _, user_prompt = llm.calls[1]
    assert "avisame si NVDA baja" in user_prompt and "Which price?" in user_prompt


async def test_after_two_clarifications_it_gives_up_and_points_to_alert() -> None:
    conv, _, _ = make(ASK, ASK, ASK)
    assert isinstance(await conv.handle_text(USER, "a"), Ask)
    assert isinstance(await conv.handle_text(USER, "b"), Ask)
    third = await conv.handle_text(USER, "c")
    assert isinstance(third, Info) and "/alert" in third.text


async def test_old_clarification_is_forgotten_after_the_ttl() -> None:
    conv, llm, clock = make(ASK, RULE)
    await conv.handle_text(USER, "avisame si NVDA baja")
    clock.now += timedelta(minutes=11)
    await conv.handle_text(USER, "a 10000")
    assert "avisame si NVDA baja" not in llm.calls[1][1]


async def test_unsupported_and_failures_clear_the_state() -> None:
    conv, llm, _ = make(ASK, NO, RULE)
    await conv.handle_text(USER, "a")
    reply = await conv.handle_text(USER, "b")
    assert isinstance(reply, Info) and "combine" in reply.text and "/alert" in reply.text
    await conv.handle_text(USER, "c")
    assert "[user] a" not in llm.calls[2][1]  # fresh conversation
