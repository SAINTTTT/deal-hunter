"""When should the worker run next? Pure function: the caller passes the clock in."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, time, timedelta, tzinfo

WEEKDAYS = range(5)  # Monday..Friday. Holidays are not handled: a run then finds no new data.


def next_run(now: datetime, times: Sequence[time], tz: tzinfo) -> datetime:
    """The next weekday moment (in `tz`) at one of `times`, strictly after `now`."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    if not times:
        raise ValueError("need at least one run time")
    local = now.astimezone(tz)
    for offset in range(8):  # a week is always enough to find a weekday
        day = (local + timedelta(days=offset)).date()
        if day.weekday() not in WEEKDAYS:
            continue
        for t in sorted(times):
            candidate = datetime.combine(day, t, tzinfo=tz)
            if candidate > local:
                return candidate
    raise AssertionError("unreachable: a weekday is always within 8 days")
