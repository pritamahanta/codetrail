import re
from datetime import datetime
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class RepositoryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(max_length=300)

    @field_validator("url")
    @classmethod
    def normalize_url(cls, value: str) -> str:
        parts = urlsplit(value.strip())
        if parts.scheme.lower() != "https" or parts.netloc.lower() != "github.com":
            raise ValueError("Use an HTTPS github.com repository URL.")
        if parts.query or parts.fragment:
            raise ValueError("Use a repository URL without a query or fragment.")
        segments = parts.path.removesuffix("/").split("/")
        if len(segments) != 3 or segments[0] != "":
            raise ValueError("Expected https://github.com/owner/repository.")
        owner, name = segments[1:]
        if name.lower().endswith(".git"):
            name = name[:-4]
        if not re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,37}[a-zA-Z0-9])?", owner):
            raise ValueError("Invalid GitHub owner.")
        if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,100}", name) or name in {".", ".."}:
            raise ValueError("Invalid repository name.")
        return f"https://github.com/{owner.lower()}/{name.lower()}"


class RepositoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    owner: str
    name: str
    created_at: datetime
