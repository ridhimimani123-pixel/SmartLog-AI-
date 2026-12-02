"""Application settings loaded from the environment and ``.env``.

Every path is resolved against the project root so the API can be started from
any working directory (uvicorn with ``--app-dir backend``, pytest, scripts).
"""

from __future__ import annotations

import os
import warnings
from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT: Path = Path(__file__).resolve().parents[3]
DEFAULT_DB_PATH: Path = PROJECT_ROOT / "backend" / "smartlog.db"


def _generate_secret_key() -> str:
    """Generate a temporary secret key and emit one warning if SECRET_KEY is missing or too short."""
    from secrets import token_urlsafe

    key = token_urlsafe(48)
    warnings.warn(
        "SECRET_KEY not set or too short; generated a temporary key. "
        "Sessions will be invalidated on restart.",
        stacklevel=2,
    )
    return key


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "SmartLog AI"
    app_version: str = "0.3.0"
    environment: str = "development"
    api_prefix: str = "/api/v1"

    secret_key: str = ""
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 60
    refresh_token_days: int = 7

    database_url: str = f"sqlite:///{DEFAULT_DB_PATH.as_posix()}"
    artifacts_dir: str = str(PROJECT_ROOT / "artifacts")

    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    rate_limit_per_minute: int = 240
    seed_on_startup: bool = True

    # First-run bootstrap: one admin is created when both are set and no user exists.
    admin_email: str | None = None
    admin_password: str | None = None

    max_upload_bytes: int = 5_000_000
    max_upload_rows: int = 5_000

    # Shared secret for the X-API-Key path of POST /api/v1/ingest. Empty disables it.
    ingest_api_key: str = ""

    llm_provider: str = "none"
    llm_api_key: str | None = None
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4o-mini"

    # Stage-3 batch clustering: cosine DBSCAN over the embeddings of the lines a
    # batch would otherwise leave abstained (Unknown Anomaly).
    dbscan_eps: float = 0.25
    dbscan_min_samples: int = 5

    # Optional SMTP delivery for email alert channels. All default empty/unset.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    alert_email_to: str = ""

    @field_validator("secret_key")
    @classmethod
    def _validate_secret_key(cls, v: str) -> str:
        """Ensure secret_key is at least 32 characters; generate one in memory if not."""
        if not v or len(v) < 32:
            # Warning already emitted by _generate_secret_key; just return the generated key.
            return _generate_secret_key()
        return v

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def artifacts_path(self) -> Path:
        return Path(self.artifacts_dir)

    @property
    def database_path(self) -> Path | None:
        if not self.database_url.startswith("sqlite:///"):
            return None
        return Path(self.database_url.removeprefix("sqlite:///"))

@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
