from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from deal_hunter.domain.instruments import Instrument, Kind
from deal_hunter.domain.prices import Bar, FxSnapshot, Quote


def test_ticker_is_normalized_to_uppercase_and_stripped() -> None:
    assert Instrument(" ggal ", Kind.STOCK).ticker == "GGAL"


def test_empty_ticker_is_rejected() -> None:
    with pytest.raises(ValueError, match="ticker"):
        Instrument("  ", Kind.STOCK)


def test_instruments_with_same_ticker_and_kind_are_equal() -> None:
    assert Instrument("nvda", Kind.CEDEAR) == Instrument("NVDA", Kind.CEDEAR)


def test_same_ticker_with_different_kind_is_a_different_instrument() -> None:
    assert Instrument("AAPL", Kind.CEDEAR) != Instrument("AAPL", Kind.STOCK)


def _bar(**overrides: object) -> Bar:
    values: dict[str, object] = {
        "instrument": Instrument("GGAL", Kind.STOCK),
        "day": date(2026, 11, 27),
        "open": Decimal("4900"),
        "high": Decimal("5000"),
        "low": Decimal("4800"),
        "close": Decimal("4980"),
        "volume": Decimal("1000"),
    }
    values.update(overrides)
    return Bar(**values)  # type: ignore[arg-type]


def test_valid_bar_is_created() -> None:
    assert _bar().close == Decimal("4980")


def test_bar_with_low_above_high_is_rejected() -> None:
    with pytest.raises(ValueError, match="low"):
        _bar(low=Decimal("5100"))


def test_bar_with_non_positive_price_is_rejected() -> None:
    with pytest.raises(ValueError, match="positive"):
        _bar(close=Decimal("0"))


def test_quote_requires_timezone_aware_time() -> None:
    inst = Instrument("GGAL", Kind.STOCK)
    with pytest.raises(ValueError, match="timezone"):
        Quote(inst, Decimal("5000"), datetime(2026, 11, 30, 15, 0))
    assert Quote(inst, Decimal("5000"), datetime(2026, 11, 30, 15, 0, tzinfo=UTC))


def test_fx_snapshot_only_accepts_known_series() -> None:
    now = datetime(2026, 11, 30, 15, 0, tzinfo=UTC)
    assert FxSnapshot("ccl", Decimal("1746.4"), now).series == "ccl"
    with pytest.raises(ValueError, match="series"):
        FxSnapshot("blue", Decimal("1500"), now)
