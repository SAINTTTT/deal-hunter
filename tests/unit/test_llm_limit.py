from datetime import UTC, datetime, timedelta, timezone

import pytest

from deal_hunter.adapters.llm.fake import FakeLlm
from deal_hunter.adapters.llm.limited import DailyLimitedLlm
from deal_hunter.domain.errors import LlmError

AR = timezone(timedelta(hours=-3))


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def make(limit: int, clock: Clock, script: int = 10) -> tuple[DailyLimitedLlm, FakeLlm]:
    fake = FakeLlm(["{}"] * script)
    return DailyLimitedLlm(fake, limit, AR, clock), fake


async def test_calls_pass_through_until_the_limit() -> None:
    llm, fake = make(2, Clock(datetime(2026, 12, 1, 15, tzinfo=UTC)))
    await llm.complete_json("s", "u")
    await llm.complete_json("s", "u")
    with pytest.raises(LlmError, match="daily"):
        await llm.complete_json("s", "u")
    assert len(fake.calls) == 2  # the blocked call never reached the provider


async def test_failed_calls_also_count() -> None:
    # A provider error still spends quota, so it must count against the limit.
    fake = FakeLlm([LlmError("boom"), "{}"])
    llm = DailyLimitedLlm(fake, 1, AR, Clock(datetime(2026, 12, 1, 15, tzinfo=UTC)))
    with pytest.raises(LlmError, match="boom"):
        await llm.complete_json("s", "u")
    with pytest.raises(LlmError, match="daily"):
        await llm.complete_json("s", "u")


async def test_counter_resets_on_the_next_local_day() -> None:
    clock = Clock(datetime(2026, 12, 1, 14, tzinfo=UTC))  # 11:00 in Argentina
    llm, _ = make(1, clock)
    await llm.complete_json("s", "u")
    clock.now = datetime(2026, 12, 2, 1, tzinfo=UTC)  # 22:00 Dec 1 in Argentina: same day
    with pytest.raises(LlmError):
        await llm.complete_json("s", "u")
    clock.now = datetime(2026, 12, 2, 4, tzinfo=UTC)  # 01:00 Dec 2 in Argentina: new day
    await llm.complete_json("s", "u")


def test_limit_must_be_positive() -> None:
    with pytest.raises(ValueError):
        DailyLimitedLlm(FakeLlm([]), 0, AR)
