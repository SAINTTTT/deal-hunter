from datetime import UTC, date, datetime
from decimal import Decimal

from deal_hunter.domain.instruments import Instrument, Kind
from deal_hunter.domain.prices import Bar, FxSnapshot, Quote
from deal_hunter.services.messages import (
    HELP_TEXT,
    NOT_ADVICE,
    START_TEXT,
    format_price,
)

NVDA = Instrument("NVDA", Kind.CEDEAR)
AT = datetime(2026, 11, 30, 15, 30, tzinfo=UTC)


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
    text = format_price(NVDA, quote, bar, None)
    assert "NVDA" in text and "11,050" in text and "11,000" in text
    assert "2026-11-27" in text and "15:30" in text
    assert NOT_ADVICE in text


def test_price_message_includes_dollar_when_known() -> None:
    quote = Quote(NVDA, Decimal("11050"), AT)
    text = format_price(NVDA, quote, None, FxSnapshot("ccl", Decimal("1746.4"), AT))
    assert "CCL" in text and "1,746.40" in text


def test_price_message_without_data_says_so_and_still_has_the_notice() -> None:
    text = format_price(NVDA, None, None, None)
    assert "No data yet" in text and NOT_ADVICE in text
