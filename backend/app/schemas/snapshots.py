from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class SnapshotResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    repository_id: UUID
    commit_sha: str
    status: Literal["pending", "indexing", "ready", "failed"]
    error: str | None
    created_at: datetime
