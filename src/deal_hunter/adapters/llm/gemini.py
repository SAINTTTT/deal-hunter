"""Gemini adapter (Google AI Studio, free tier first: see ADR 0003).

- The API key goes in the `x-goog-api-key` header, never in the URL.
- The model id comes from settings (LLM_MODEL): model names change often.
- `json_schema` is accepted by the port but not sent: Gemini supports only a subset of JSON
  Schema, and our own Pydantic validation is the real check (LLM output is untrusted).
- Every HTTP attempt spends quota, also 4xx and 5xx, so retries are few (see RetryPolicy).
"""

from __future__ import annotations

import time
from typing import Any

import httpx

from deal_hunter.adapters.providers.http import RetryPolicy, TokenBucket, send_with_retry
from deal_hunter.domain.errors import LlmError, ProviderError
from deal_hunter.domain.llm import LlmResponse, LlmUsage

BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


class GeminiClient:
    def __init__(
        self,
        client: httpx.AsyncClient,
        api_key: str,
        model: str,
        bucket: TokenBucket,
        retry: RetryPolicy,
    ) -> None:
        self._client = client
        self._api_key = api_key
        self._model = model
        self._bucket = bucket
        self._retry = retry

    async def complete_json(
        self, system: str, user: str, json_schema: dict[str, Any] | None = None
    ) -> LlmResponse:
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0},
        }

        async def send() -> httpx.Response:
            await self._bucket.acquire()  # every attempt spends a token and quota
            return await self._client.post(
                f"/models/{self._model}:generateContent",
                json=body,
                headers={"x-goog-api-key": self._api_key},
            )

        started = time.monotonic()
        try:
            resp = await send_with_retry(send, self._retry)
        except ProviderError as exc:
            raise LlmError(f"gemini request failed: {exc}") from exc
        latency_ms = (time.monotonic() - started) * 1000
        return self._parse(resp, latency_ms)

    def _parse(self, resp: httpx.Response, latency_ms: float) -> LlmResponse:
        try:
            data = resp.json()
        except ValueError as exc:
            raise LlmError("gemini: response is not JSON") from exc
        if not isinstance(data, dict):
            raise LlmError("gemini: unexpected response shape")
        block = (data.get("promptFeedback") or {}).get("blockReason")
        if block:
            raise LlmError(f"gemini blocked the prompt: {block}")
        candidates = data.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            raise LlmError("gemini: no candidates in the answer")
        candidate = candidates[0]
        finish = candidate.get("finishReason")
        if finish not in (None, "STOP"):
            # MAX_TOKENS would give cut JSON; SAFETY and others give nothing usable.
            raise LlmError(f"gemini stopped early: {finish}")
        try:
            text = candidate["content"]["parts"][0]["text"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LlmError("gemini: answer has no text") from exc
        if not isinstance(text, str) or not text.strip():
            raise LlmError("gemini: empty answer")
        return LlmResponse(
            text=text,
            model=str(data.get("modelVersion") or self._model),
            latency_ms=latency_ms,
            usage=_usage(data.get("usageMetadata")),
        )


def _usage(meta: object) -> LlmUsage | None:
    if not isinstance(meta, dict):
        return None
    try:
        return LlmUsage(int(meta["promptTokenCount"]), int(meta["candidatesTokenCount"]))
    except (KeyError, TypeError, ValueError):
        return None
