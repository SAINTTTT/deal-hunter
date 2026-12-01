from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from deal_hunter.domain.alerts import Alert, dedupe_key
from deal_hunter.domain.instruments import Instrument, Kind
from deal_hunter.domain.mapping import CedearUnderlying, underlying_for

NVDA = Instrument("NVDA", Kind.CEDEAR)
NVDA_US = Instrument("NVDA", Kind.US_STOCK)
AAPL = Instrument("AAPL", Kind.CEDEAR)
NOW = datetime(2026, 12, 1, 15, 0, tzinfo=UTC)


# ---- dedupe key --------------------------------------------------------------
def test_same_rule_and_session_give_the_same_key() -> None:
    assert dedupe_key(7, date(2026, 12, 1)) == dedupe_key(7, date(2026, 12, 1))


def test_different_rule_or_session_give_different_keys() -> None:
    assert dedupe_key(7, date(2026, 12, 1)) != dedupe_key(8, date(2026, 12, 1))
    assert dedupe_key(7, date(2026, 12, 1)) != dedupe_key(7, date(2026, 12, 2))


def test_alert_requires_a_timezone_aware_time() -> None:
    with pytest.raises(ValueError, match="timezone"):
        Alert(rule_id=1, dedupe_key="k", fired_at=datetime(2026, 12, 1, 15, 0), facts={})
    assert Alert(rule_id=1, dedupe_key="k", fired_at=NOW, facts={"price": Decimal(1)}).id is None


# ---- cedear -> underlying mapping with ratio history ------------------------------
def mapping(valid_from: date, ratio: int, cedear: Instrument = NVDA) -> CedearUnderlying:
    return CedearUnderlying(cedear, NVDA_US, Decimal(ratio), valid_from)


def test_mapping_validates_kinds_and_ratio() -> None:
    with pytest.raises(ValueError, match="CEDEAR"):
        CedearUnderlying(Instrument("GGAL", Kind.STOCK), NVDA_US, Decimal(24), date(2026, 1, 1))
    with pytest.raises(ValueError, match="US stock"):
        CedearUnderlying(NVDA, NVDA, Decimal(24), date(2026, 1, 1))
    with pytest.raises(ValueError, match="ratio"):
        CedearUnderlying(NVDA, NVDA_US, Decimal(0), date(2026, 1, 1))


def test_underlying_for_picks_the_ratio_valid_on_that_date() -> None:
    # a split changed the ratio from 12 to 24 on 2026-06-01
    history = [mapping(date(2025, 1, 1), 12), mapping(date(2026, 6, 1), 24)]
    assert underlying_for(history, NVDA, on=date(2026, 3, 1)).ratio == Decimal(12)  # type: ignore[union-attr]
    assert underlying_for(history, NVDA, on=date(2026, 6, 1)).ratio == Decimal(24)  # type: ignore[union-attr]


def test_underlying_for_is_none_before_any_mapping_or_for_other_cedears() -> None:
    history = [mapping(date(2026, 6, 1), 24)]
    assert underlying_for(history, NVDA, on=date(2026, 1, 1)) is None
    assert underlying_for(history, AAPL, on=date(2026, 12, 1)) is None
