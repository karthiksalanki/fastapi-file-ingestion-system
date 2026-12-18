"""Settings, loaded from environment variables or a .env file."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite+aiosqlite:///./data/app.db"

    s3_endpoint_url: str | None = None  # leave empty for real AWS
    s3_bucket: str = "website-bucket"
    aws_region: str = "us-east-1"
    aws_access_key_id: str | None = None  # empty: use the default AWS credential chain
    aws_secret_access_key: str | None = None
    s3_concurrency: int = Field(8, ge=1, le=64)
    max_file_size_bytes: int = Field(20 * 1024 * 1024, ge=1)

    workspace_dir: Path = Path("./data/site")
    render_timeout_ms: int = Field(15_000, ge=1_000)
    max_interactions: int = Field(25, ge=0, le=200)

    change_window_hours: int = Field(24, ge=1)
    log_level: str = "INFO"

    @field_validator("s3_endpoint_url", "aws_access_key_id", "aws_secret_access_key", mode="before")
    @classmethod
    def empty_as_none(cls, value: str | None) -> str | None:
        return value or None


@lru_cache
def get_settings() -> Settings:
    return Settings()
