"""Runtime configuration loaded from environment variables."""

from functools import lru_cache
from typing import Literal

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
    sentiment_model: Literal["vader", "hf_pretrained", "finetuned", "llm"] = "vader"
    sentiment_confidence_threshold: float = Field(default=0.5, ge=0.0, le=1.0)
    sentiment_model_ref: str | None = None
    sentiment_model_version: str | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
