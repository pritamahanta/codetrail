"""Validated settings loaded from environment variables and the root .env file."""
from pathlib import Path
from typing import Literal
from uuid import UUID
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator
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
    public_guest_daily_limits_enabled: bool = True
    public_daily_analyses: int = Field(default=5, ge=1, le=100)
    public_daily_investigations: int = Field(default=20, ge=1, le=200)
    public_client_daily_analyses: int = Field(default=2, ge=1, le=20)
    public_client_daily_investigations: int = Field(default=2, ge=1, le=20)
    public_account_daily_analyses: int = Field(default=2, ge=1, le=20)
    public_account_daily_investigations: int = Field(default=5, ge=1, le=50)
    # Separate bounded registration and GitHub commit lookups; these do not
    # consume analysis admissions when an existing snapshot is reused.
    public_daily_setup: int = Field(default=30, ge=1, le=500)
    public_account_daily_setup: int = Field(default=10, ge=1, le=100)

    # Optional Google OpenID Connect login. All four values must be set together.
    google_oauth_client_id: str = ''
    google_oauth_client_secret: SecretStr = SecretStr('')
    auth_origin: str = ''
    auth_flow_secret: SecretStr = SecretStr('')

    @property
    def auth_enabled(self) -> bool:
        return bool(self.google_oauth_client_id)

    @model_validator(mode='after')
    def validate_auth_config(self):
        values = (self.google_oauth_client_id, self.google_oauth_client_secret.get_secret_value(),
                  self.auth_origin, self.auth_flow_secret.get_secret_value())
        if not any(values):
            return self
        if not all(values):
            raise ValueError('Google login requires client ID, client secret, auth origin and flow secret')
        origin = urlsplit(self.auth_origin)
        if (origin.scheme not in {'http', 'https'} or not origin.hostname or origin.username
                or origin.password or origin.path or origin.query or origin.fragment
                or self.auth_origin != f'{origin.scheme}://{origin.netloc}'):
            raise ValueError('Auth origin must be an origin without a trailing slash, path or query')
        if origin.scheme != 'https' and (self.environment == 'production'
                or origin.hostname not in {'127.0.0.1', 'localhost', '::1'}):
            raise ValueError('Google login requires HTTPS except on local development origins')
        if len(self.auth_flow_secret.get_secret_value()) < 32:
            raise ValueError('Auth flow secret must contain at least 32 characters')
        return self
