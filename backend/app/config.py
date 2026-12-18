"""Validated settings loaded from environment variables and the root .env file."""
from pathlib import Path
from typing import Literal
from uuid import UUID

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="CODETRAIL_",
        env_file=ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = Field(default="CodeTrail", min_length=1)
    environment: Literal["development", "test", "production"] = "development"
    database_url: SecretStr = SecretStr(
        "postgresql+psycopg://codetrail:codetrail@localhost:5434/codetrail"
    )
    redis_url: SecretStr = SecretStr("redis://localhost:6380/0")
    github_token: SecretStr = SecretStr('')
    gemini_api_key: SecretStr = SecretStr('')
    agent_model: str = Field(default='gemini-4-hydrogen', min_length=1, max_length=100)
    agent_request_timeout: int = Field(default=25, ge=5, le=60)
    write_token: SecretStr = SecretStr('')
    frontend_dir: Path | None = None
    demo_snapshot_id: UUID | None = None
    public_access_enabled: bool = False
    public_daily_analyses: int = Field(default=5, ge=1, le=100)
    public_daily_investigations: int = Field(default=10, ge=1, le=200)
    public_client_daily_analyses: int = Field(default=2, ge=1, le=20)
    public_client_daily_investigations: int = Field(default=2, ge=1, le=20)
