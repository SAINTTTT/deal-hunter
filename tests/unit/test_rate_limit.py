"""Token bucket and retry policy, tested with a fake clock (no real sleeping)."""

from collections.abc import Awaitable, Callable, Sequence

import httpx
import pytest

from deal_hunter.adapters.providers.http import (
    RetryPolicy,
    TokenBucket,
    send_with_retry,
)
from deal_hunter.domain.errors import ProviderError


class FakeTime:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


# ---- token bucket ----------------------------------------------------------


async def test_bucket_allows_a_burst_up_to_capacity_without_waiting() -> None:
    t = FakeTime()
    bucket = TokenBucket(rate_per_sec=1, capacity=3, clock=t.clock, sleep=t.sleep)
    for _ in range(3):
        await bucket.acquire()
    assert t.sleeps == []


async def test_bucket_waits_when_empty() -> None:
    t = FakeTime()
    bucket = TokenBucket(rate_per_sec=2, capacity=1, clock=t.clock, sleep=t.sleep)
    await bucket.acquire()  # uses the only token
    await bucket.acquire()  # must wait 0.5 s (rate 2/s)
    assert t.sleeps == [pytest.approx(0.5)]


async def test_bucket_refills_over_time_but_never_above_capacity() -> None:
    t = FakeTime()
    bucket = TokenBucket(rate_per_sec=1, capacity=2, clock=t.clock, sleep=t.sleep)
    await bucket.acquire()
    await bucket.acquire()
    t.now += 100  # long idle: refill is capped at capacity (2)
    await bucket.acquire()
    await bucket.acquire()
    assert t.sleeps == []
    await bucket.acquire()  # third in a row must wait
    assert t.sleeps == [pytest.approx(1.0)]


def test_bucket_rejects_invalid_configuration() -> None:
    with pytest.raises(ValueError):
        TokenBucket(rate_per_sec=0, capacity=1)
    with pytest.raises(ValueError):
        TokenBucket(rate_per_sec=1, capacity=0)


# ---- retry -----------------------------------------------------------------


def _resp(status: int, headers: dict[str, str] | None = None) -> httpx.Response:
    return httpx.Response(status, headers=headers, request=httpx.Request("GET", "http://x"))


def _sender(
    outcomes: Sequence[httpx.Response | Exception],
) -> tuple[Callable[[], Awaitable[httpx.Response]], dict[str, int]]:
    calls = {"n": 0}

    async def send() -> httpx.Response:
        outcome = outcomes[calls["n"]]
        calls["n"] += 1
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    return send, calls


def _policy(t: FakeTime, **kw: float) -> RetryPolicy:
    # jitter fixed at 1.0 (the maximum) so delays are predictable
    return RetryPolicy(sleep=t.sleep, random=lambda: 1.0, **kw)  # type: ignore[arg-type]


async def test_success_on_first_try_does_not_sleep() -> None:
    t = FakeTime()
    send, calls = _sender([_resp(200)])
    resp = await send_with_retry(send, _policy(t))
    assert resp.status_code == 200 and calls["n"] == 1 and t.sleeps == []


async def test_retries_on_5xx_with_exponential_backoff() -> None:
    t = FakeTime()
    send, calls = _sender([_resp(503), _resp(500), _resp(200)])
    resp = await send_with_retry(send, _policy(t, base_delay=1.0, max_retries=3))
    assert resp.status_code == 200 and calls["n"] == 3
    assert t.sleeps == [1.0, 2.0]  # base * 2**attempt, full jitter fixed at 1.0


async def test_429_respects_retry_after_header() -> None:
    t = FakeTime()
    send, _ = _sender([_resp(429, {"Retry-After": "7"}), _resp(200)])
    await send_with_retry(send, _policy(t, base_delay=1.0))
    assert t.sleeps == [7.0]


async def test_does_not_retry_on_4xx_other_than_429() -> None:
    t = FakeTime()
    send, calls = _sender([_resp(404)])
    with pytest.raises(ProviderError, match="404"):
        await send_with_retry(send, _policy(t))
    assert calls["n"] == 1


async def test_gives_up_after_max_retries() -> None:
    t = FakeTime()
    send, calls = _sender([_resp(503)] * 4)
    with pytest.raises(ProviderError, match="503"):
        await send_with_retry(send, _policy(t, max_retries=3))
    assert calls["n"] == 4  # 1 try + 3 retries


async def test_retries_on_network_errors() -> None:
    t = FakeTime()
    send, calls = _sender([httpx.ConnectTimeout("slow"), _resp(200)])
    resp = await send_with_retry(send, _policy(t))
    assert resp.status_code == 200 and calls["n"] == 2


async def test_delay_is_capped() -> None:
    t = FakeTime()
    send, _ = _sender([_resp(503)] * 5 + [_resp(200)])
    await send_with_retry(send, _policy(t, base_delay=10.0, max_delay=15.0, max_retries=5))
    assert max(t.sleeps) == 15.0
