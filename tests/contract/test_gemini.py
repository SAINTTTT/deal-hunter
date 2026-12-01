"""Contract tests: Gemini adapter against recorded real responses (the key is never recorded)."""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from deal_hunter.adapters.llm.gemini import GeminiClient
from deal_hunter.adapters.providers.http import RetryPolicy, TokenBucket
from deal_hunter.domain.errors import LlmError

FIXTURES = Path(__file__).parent / "fixtures" / "gemini"
API_KEY = "test-key-123"
MODEL = "test-model"


def fixture(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / name).read_text())
    return data


def make_client(
    responses: list[httpx.Response | Exception],
) -> tuple[GeminiClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    async def no_sleep(_: float) -> None:
        return None

    http = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://gemini.test/v1beta"
    )
    client = GeminiClient(
        http,
        api_key=API_KEY,
        model=MODEL,
        bucket=TokenBucket(rate_per_sec=1000, capacity=1000),
        retry=RetryPolicy(max_retries=1, sleep=no_sleep),
    )
    return client, seen


def recorded(name: str) -> httpx.Response:
    data = fixture(name)
    return httpx.Response(data["http_status"], json=data["body"])


async def test_success_returns_text_usage_and_model() -> None:
    client, _ = make_client([recorded("generate_rule.json")])
    result = await client.complete_json("system text", "user text")
    assert json.loads(result.text)["status"] == "rule"
    assert result.usage is not None
    assert result.usage.input_tokens == 872
    assert result.usage.output_tokens == 51
    assert result.model == "gemini-3.5-flash-lite"
    assert result.latency_ms >= 0


async def test_request_uses_header_key_json_mode_and_zero_temperature() -> None:
    client, seen = make_client([recorded("generate_rule.json")])
    await client.complete_json("system text", "user text")
    request = seen[0]
    assert request.headers["x-goog-api-key"] == API_KEY
    assert API_KEY not in str(request.url)  # keys in URLs end up in logs
    assert request.url.path.endswith(f"/models/{MODEL}:generateContent")
    body = json.loads(request.content)
    assert body["systemInstruction"]["parts"][0]["text"] == "system text"
    assert body["contents"][0]["parts"][0]["text"] == "user text"
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    assert body["generationConfig"]["temperature"] == 0


@pytest.mark.parametrize("name", ["error_invalid_key.json", "error_model_not_found.json"])
async def test_client_errors_become_llm_error_without_retry(name: str) -> None:
    client, seen = make_client([recorded(name)])
    with pytest.raises(LlmError):
        await client.complete_json("s", "u")
    assert len(seen) == 1


async def test_error_message_does_not_leak_the_key() -> None:
    client, _ = make_client([httpx.Response(400, json={"error": {"message": f"bad {API_KEY}"}})])
    with pytest.raises(LlmError) as info:
        await client.complete_json("s", "u")
    assert API_KEY not in str(info.value)


async def test_one_retry_on_429_then_success() -> None:
    client, seen = make_client([httpx.Response(429, json={}), recorded("generate_rule.json")])
    result = await client.complete_json("s", "u")
    assert result.text
    assert len(seen) == 2


async def test_gives_up_after_bounded_retries() -> None:
    client, seen = make_client([httpx.Response(503, json={})] * 2)
    with pytest.raises(LlmError):
        await client.complete_json("s", "u")
    assert len(seen) == 2


async def test_network_error_becomes_llm_error() -> None:
    client, _ = make_client([httpx.ConnectError("boom")] * 2)
    with pytest.raises(LlmError):
        await client.complete_json("s", "u")


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"candidates": []},
        {"promptFeedback": {"blockReason": "SAFETY"}},
        {"candidates": [{"finishReason": "SAFETY"}]},
        {"candidates": [{"content": {"parts": [{"text": ""}]}, "finishReason": "STOP"}]},
        {"candidates": [{"content": {"parts": [{"text": "{}"}]}, "finishReason": "MAX_TOKENS"}]},
    ],
)
async def test_blocked_empty_or_truncated_answers_are_errors(body: dict[str, Any]) -> None:
    client, _ = make_client([httpx.Response(200, json=body)])
    with pytest.raises(LlmError):
        await client.complete_json("s", "u")


async def test_missing_usage_is_allowed() -> None:
    body = fixture("generate_rule.json")["body"]
    del body["usageMetadata"]
    client, _ = make_client([httpx.Response(200, json=body)])
    result = await client.complete_json("s", "u")
    assert result.usage is None


async def test_non_json_response_is_error() -> None:
    client, _ = make_client([httpx.Response(200, text="<html>")])
    with pytest.raises(LlmError):
        await client.complete_json("s", "u")
