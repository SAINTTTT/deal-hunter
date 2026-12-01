import pytest

from deal_hunter.config import Settings, parse_instruments
from deal_hunter.domain.instruments import Instrument, Kind


def settings(**kw: str) -> Settings:
    # _env_file=None: tests must not depend on the developer's .env
    return Settings(_env_file=None, database_url="postgresql+asyncpg://u:p@h/d", **kw)  # type: ignore[call-arg,arg-type]


def test_parse_instruments_normalizes_and_ignores_spaces() -> None:
    assert parse_instruments("stock:ggal, cedear:NVDA") == [
        Instrument("GGAL", Kind.STOCK),
        Instrument("NVDA", Kind.CEDEAR),
    ]


@pytest.mark.parametrize("bad", ["GGAL", "bond:AL30", "stock:", ":GGAL"])
def test_parse_instruments_rejects_bad_entries(bad: str) -> None:
    with pytest.raises(ValueError):
        parse_instruments(bad)


def test_allowed_user_ids_are_parsed() -> None:
    assert settings(telegram_allowed_user_ids="10, 20").allowed_user_ids() == {10, 20}


def test_no_allowed_ids_means_nobody_is_allowed() -> None:
    assert settings().allowed_user_ids() == set()


def test_secrets_are_hidden_in_repr() -> None:
    s = settings(telegram_bot_token="123:SECRET")
    assert "SECRET" not in repr(s) and "p@h" not in repr(s)


def test_default_universe_covers_the_spike_instruments() -> None:
    tickers = {i.ticker for i in settings().instruments()}
    assert {"GGAL", "YPFD", "NVDA"} <= tickers


def test_timezone_defaults_to_argentina_and_must_be_valid() -> None:
    assert str(settings().tzinfo()) == "America/Argentina/Buenos_Aires"
    with pytest.raises(ValueError):
        settings(timezone="Mars/Olympus").tzinfo()


def test_llm_is_off_by_default_and_has_a_daily_limit() -> None:
    s = settings()
    assert s.llm_provider == "" and s.llm_model is None
    assert s.llm_daily_call_limit == 200


def test_llm_key_is_hidden_in_repr() -> None:
    s = settings(gemini_api_key="AIza-SECRET")
    assert "AIza-SECRET" not in repr(s)
