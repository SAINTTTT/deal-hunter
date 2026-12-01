"""Shared HTTP helpers for data providers: rate limiting and retries.

Clock, sleep and random are injected so tests never really wait.
"""

from __future__ import annotations

import asyncio
import random as _random
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

import httpx

Sleep = Callable[[float], Awaitable[None]]
RETRY_STATUS = frozenset({429, 500, 502, 503, 504})


class ProviderError(Exception):
    """A data provider failed in a way retrying will not fix (or retries ran out)."""


class TokenBucket:
    """Allows short bursts (capacity) and a steady rate (tokens per second)."""

    def __init__(
        self,
        rate_per_sec: float,
        capacity: float,
        clock: Callable[[], float] = time.monotonic,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        if rate_per_sec <= 0 or capacity <= 0:
            raise ValueError("rate_per_sec and capacity must be positive")
        self._rate = rate_per_sec
        self._capacity = capacity
        self._clock = clock
        self._sleep = sleep
        self._tokens = capacity
        self._updated = clock()
        self._lock = asyncio.Lock()

    def _refill(self) -> None:
        now = self._clock()
        self._tokens = min(self._capacity, self._tokens + (now - self._updated) * self._rate)
        self._updated = now

    async def acquire(self) -> None:
        # The lock makes concurrent callers queue instead of all seeing the same token.
        async with self._lock:
            self._refill()
            if self._tokens < 1:
                await self._sleep((1 - self._tokens) / self._rate)
                self._refill()
            self._tokens -= 1


@dataclass
class RetryPolicy:
    max_retries: int = 3
    base_delay: float = 1.0
    max_delay: float = 30.0
    sleep: Sleep = asyncio.sleep
    # random() in [0, 1): "full jitter" spreads retries so clients do not sync up.
    random: Callable[[], float] = field(default=_random.random)

    def backoff(self, attempt: int) -> float:
        ceiling = min(self.max_delay, self.base_delay * 2**attempt)
        return float(ceiling * self.random())


def _retry_after(resp: httpx.Response) -> float | None:
    value = resp.headers.get("Retry-After")
    try:
        return float(value) if value is not None else None
    except ValueError:  # HTTP-date form: ignore, fall back to backoff
        return None


async def send_with_retry(
    send: Callable[[], Awaitable[httpx.Response]], policy: RetryPolicy
) -> httpx.Response:
    """Call `send` until it succeeds, retrying 429/5xx and network errors (bounded)."""
    last = "no attempt made"
    for attempt in range(policy.max_retries + 1):
        retry_after: float | None = None
        try:
            resp = await send()
        except httpx.TransportError as exc:
            last = f"{type(exc).__name__}: {exc}"
        else:
            if resp.status_code not in RETRY_STATUS:
                if resp.is_success:
                    return resp
                raise ProviderError(f"HTTP {resp.status_code} from {resp.request.url.host}")
            last = f"HTTP {resp.status_code}"
            retry_after = _retry_after(resp)
        if attempt == policy.max_retries:
            break
        delay = retry_after if retry_after is not None else policy.backoff(attempt)
        await policy.sleep(delay)  # Retry-After is the server's order: we honour it as is
    raise ProviderError(f"gave up after {policy.max_retries} retries: {last}")
