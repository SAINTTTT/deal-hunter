from datetime import UTC, date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from deal_hunter.domain.instruments import Instrument, Kind
from deal_hunter.domain.prices import Bar, FxSnapshot, Quote
from deal_hunter.services.messages import (
    HELP_TEXT,
    NOT_ADVICE,
    START_TEXT,
    format_price,
    last_closed_bar,
)

NVDA = Instrument("NVDA", Kind.CEDEAR)
AT = datetime(2026, 11, 30, 15, 30, tzinfo=UTC)
ART = ZoneInfo("America/Argentina/Buenos_Aires")  # UTC-3


def make_bar(day: date, close: str = "11000") -> Bar:
    c = Decimal(close)
    return Bar(NVDA, day, c, c + 10, c - 10, c, Decimal("5"))


def test_start_and_help_say_it_is_not_financial_advice() -> None:
    assert NOT_ADVICE in START_TEXT
    assert NOT_ADVICE in HELP_TEXT
    assert "not financial advice" in NOT_ADVICE.lower()


def test_price_message_shows_price_time_and_last_close() -> None:
    quote = Quote(NVDA, Decimal("11050"), AT)
    bar = Bar(
        NVDA, date(2026, 11, 27), Decimal("10900"), Decimal("11100"), Decimal("10800"),
        Decimal("11000"), Decimal("5"),
    )  # fmt: skip
    text = format_price(NVDA, quote, bar, None, UTC)
    assert "NVDA" in text and "11,050" in text and "11,000" in text
    assert "2026-11-27" in text and "15:30" in text
    assert NOT_ADVICE in text


def test_price_message_includes_dollar_when_known() -> None:
    quote = Quote(NVDA, Decimal("11050"), AT)
    text = format_price(NVDA, quote, None, FxSnapshot("ccl", Decimal("1746.4"), AT), UTC)
    assert "CCL" in text and "1,746.40" in text


def test_price_message_without_data_says_so_and_still_has_the_notice() -> None:
    text = format_price(NVDA, None, None, None, UTC)
    assert "No data yet" in text and NOT_ADVICE in text


def test_time_is_shown_in_the_configured_timezone() -> None:
    text = format_price(NVDA, Quote(NVDA, Decimal("11050"), AT), None, None, ART)
    assert "12:30" in text and "15:30" not in text  # 15:30 UTC is 12:30 in Argentina


def test_price_message_calls_the_bar_a_close_of_the_previous_session() -> None:
    text = format_price(NVDA, None, make_bar(date(2026, 11, 27)), None, UTC)
    assert "Last close" in text and "2026-11-27" in text


def test_last_closed_bar_ignores_todays_provisional_bar() -> None:
    bars = [
        make_bar(date(2026, 11, 26)),
        make_bar(date(2026, 11, 27)),
        make_bar(date(2026, 11, 30)),
    ]
    closed = last_closed_bar(bars, today=date(2026, 11, 30))
    assert closed is not None and closed.day == date(2026, 11, 27)


def test_last_closed_bar_is_none_when_there_is_only_todays_bar() -> None:
    assert last_closed_bar([make_bar(date(2026, 11, 30))], today=date(2026, 11, 30)) is None
    assert last_closed_bar([], today=date(2026, 11, 30)) is None
