"""Types for language model calls. The model only ever produces text; what to do with
that text is decided by code (see services/parser.py)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class LlmUsage:
    input_tokens: int
    output_tokens: int


@dataclass(frozen=True)
class LlmResponse:
    text: str
    model: str
    latency_ms: float
    usage: LlmUsage | None = None  # not every provider reports it
