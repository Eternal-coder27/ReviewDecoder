"""Runtime configuration loaded from environment variables."""

from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "ReviewPulse"
    database_url: str = "postgresql+psycopg://reviewpulse:local-development-only@localhost:5432/reviewpulse"
    redis_url: str = "redis://localhost:6379/0"
    log_level: str = "INFO"
    ingest_dev_mode: bool = False
    ingest_dev_token: SecretStr | None = None
    ingest_dev_tenant_id: int | None = Field(default=None, ge=1)
    raw_text_retention_days: int = Field(default=30, ge=1)


@lru_cache
def get_settings() -> Settings:
    return Settings()
