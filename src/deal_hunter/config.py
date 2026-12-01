"""Settings come from environment variables (or a local .env). No secrets in the repo."""

from __future__ import annotations

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: SecretStr  # SecretStr: the password never shows up in logs or repr

    def db_url(self) -> str:
        return self.database_url.get_secret_value()
