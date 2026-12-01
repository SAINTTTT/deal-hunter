import pytest

from deal_hunter.adapters.llm.fake import FakeLlm
from deal_hunter.domain.errors import LlmError


async def test_returns_scripted_responses_in_order_and_records_the_prompts() -> None:
    llm = FakeLlm(['{"a": 1}', '{"b": 2}'])
    first = await llm.complete_json("system 1", "user 1")
    second = await llm.complete_json("system 2", "user 2")
    assert (first.text, second.text) == ('{"a": 1}', '{"b": 2}')
    assert llm.calls == [("system 1", "user 1"), ("system 2", "user 2")]


async def test_a_scripted_exception_is_raised() -> None:
    llm = FakeLlm([LlmError("rate limited")])
    with pytest.raises(LlmError, match="rate limited"):
        await llm.complete_json("s", "u")


async def test_running_out_of_script_is_a_loud_failure() -> None:
    llm = FakeLlm([])
    with pytest.raises(AssertionError, match="no scripted response"):
        await llm.complete_json("s", "u")


async def test_responses_carry_model_usage_and_latency_fields() -> None:
    response = await FakeLlm(["{}"]).complete_json("s", "u")
    assert response.model == "fake" and response.latency_ms >= 0
    assert response.usage is not None and response.usage.input_tokens >= 0
