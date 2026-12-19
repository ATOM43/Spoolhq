"""Settings from ``APP_*`` environment variables or the repository's ``.env`` file."""

import os
from functools import lru_cache
from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).resolve().parents[3] / ".env"
DATA_DIR_VAR = "SPOOLHQ_DATA_DIR"
"""Set by SpoolHQ's gates to a new, empty folder: all mutable state goes there."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="APP_", env_file=ENV_FILE, extra="ignore")

    database_url: str = "sqlite:///./app.db"

    @model_validator(mode="after")
    def _keep_state_in_the_data_dir(self) -> "Settings":
        # It wins over APP_DATABASE_URL and .env, so a gate run never reuses app.db.
        if data_dir := os.environ.get(DATA_DIR_VAR):
            self.database_url = f"sqlite:///{(Path(data_dir) / 'app.db').as_posix()}"
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
