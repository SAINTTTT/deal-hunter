import pytest

from deal_hunter.adapters.llm.limited import DailyLimitedLlm
from deal_hunter.bootstrap import build_llm
from deal_hunter.config import Settings


def settings(**kw: str) -> Settings:
    return Settings(_env_file=None, database_url="postgresql+asyncpg://u:p@h/d", **kw)  # type: ignore[call-arg,arg-type]


def test_no_provider_means_natural_language_is_off() -> None:
    assert build_llm(settings()) is None


def test_gemini_is_wrapped_by_the_daily_limit() -> None:
    llm = build_llm(settings(llm_provider="gemini", llm_model="m", gemini_api_key="k"))
    assert isinstance(llm, DailyLimitedLlm)


@pytest.mark.parametrize(
    "kw",
    [
        {"llm_provider": "gemini", "gemini_api_key": "k"},  # no model
        {"llm_provider": "gemini", "llm_model": "m"},  # no key
        {"llm_provider": "nope", "llm_model": "m", "gemini_api_key": "k"},
    ],
)
def test_bad_llm_settings_fail_loudly(kw: dict[str, str]) -> None:
    with pytest.raises(ValueError):
        build_llm(settings(**kw))
