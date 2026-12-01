from datetime import UTC, datetime, time
from zoneinfo import ZoneInfo

import pytest

from deal_hunter.config import parse_run_times
from deal_hunter.services.schedule import next_run

ART = ZoneInfo("America/Argentina/Buenos_Aires")  # UTC-3
RUNS = [time(11, 15), time(17, 30)]


def at(y: int, m: int, d: int, hh: int, mm: int) -> datetime:
    """A moment given in Argentina local time."""
    return datetime(y, m, d, hh, mm, tzinfo=ART)


def test_before_the_first_run_of_the_day_picks_the_first() -> None:
    assert next_run(at(2026, 12, 1, 9, 0), RUNS, ART) == at(2026, 12, 1, 11, 15)  # Tuesday


def test_between_runs_picks_the_second() -> None:
    assert next_run(at(2026, 12, 1, 12, 0), RUNS, ART) == at(2026, 12, 1, 17, 30)


def test_after_the_last_run_picks_the_next_weekday() -> None:
    assert next_run(at(2026, 12, 1, 18, 0), RUNS, ART) == at(2026, 12, 2, 11, 15)


def test_friday_evening_goes_to_monday() -> None:
    assert next_run(at(2026, 12, 4, 18, 0), RUNS, ART) == at(2026, 12, 7, 11, 15)


def test_weekends_are_skipped() -> None:
    assert next_run(at(2026, 12, 5, 12, 0), RUNS, ART) == at(2026, 12, 7, 11, 15)  # Saturday


def test_a_run_exactly_now_is_not_repeated() -> None:
    assert next_run(at(2026, 12, 1, 11, 15), RUNS, ART) == at(2026, 12, 1, 17, 30)


def test_accepts_utc_input_and_unsorted_times() -> None:
    now_utc = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)  # 09:00 in Argentina
    assert next_run(now_utc, [time(17, 30), time(11, 15)], ART) == at(2026, 12, 1, 11, 15)


def test_naive_now_is_rejected() -> None:
    with pytest.raises(ValueError, match="timezone"):
        next_run(datetime(2026, 12, 1, 9, 0), RUNS, ART)


def test_empty_schedule_is_rejected() -> None:
    with pytest.raises(ValueError, match="at least one"):
        next_run(at(2026, 12, 1, 9, 0), [], ART)


def test_parse_run_times() -> None:
    assert parse_run_times("11:15, 17:30") == [time(11, 15), time(17, 30)]


@pytest.mark.parametrize("bad", ["", "25:00", "11:60", "noon", "11"])
def test_parse_run_times_rejects_bad_values(bad: str) -> None:
    with pytest.raises(ValueError):
        parse_run_times(bad)
