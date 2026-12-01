"""Settings come from environment variables (or a local .env). No secrets in the repo."""

from __future__ import annotations

from datetime import tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from deal_hunter.domain.instruments import Instrument, Kind

DEFAULT_UNIVERSE = "stock:GGAL,stock:YPFD,stock:PAMP,cedear:AAPL,cedear:NVDA,cedear:SPY,cedear:MELI"


def parse_instruments(text: str) -> list[Instrument]:
    """Parse "stock:GGAL,cedear:NVDA" into instruments. Strict: a typo must not be skipped."""
    result: list[Instrument] = []
    for raw in text.split(","):
        entry = raw.strip()
        if not entry:
            continue
        kind_text, sep, ticker = entry.partition(":")
        if not sep or not ticker.strip():
            raise ValueError(f"bad instrument {entry!r}, expected kind:TICKER")
        try:
            kind = Kind(kind_text.strip().lower())
        except ValueError:
            raise ValueError(
                f"bad kind in {entry!r}, expected one of {[k.value for k in Kind]}"
            ) from None
        result.append(Instrument(ticker, kind))
    return result


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # SecretStr: secrets never show up in logs or repr.
    database_url: SecretStr
    telegram_bot_token: SecretStr | None = None
    # Comma separated Telegram user ids. Empty means nobody can use the bot.
    telegram_allowed_user_ids: str = ""
    tracked_instruments: str = DEFAULT_UNIVERSE
    # Used to show times to the user. Data and the database always use UTC.
    timezone: str = "America/Argentina/Buenos_Aires"

    def db_url(self) -> str:
        return self.database_url.get_secret_value()

    def allowed_user_ids(self) -> set[int]:
        return {int(p) for p in self.telegram_allowed_user_ids.split(",") if p.strip()}

    def tzinfo(self) -> tzinfo:
        try:
            return ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ModuleNotFoundError, ValueError):
            raise ValueError(f"unknown time zone {self.timezone!r}") from None

    def instruments(self) -> list[Instrument]:
        return parse_instruments(self.tracked_instruments)
