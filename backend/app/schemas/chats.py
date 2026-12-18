from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ChatSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    snapshot_id: UUID
    title: str
    created_at: datetime
    updated_at: datetime


class ChatPage(BaseModel):
    items: list[ChatSummary]
    offset: int
    limit: int
    has_more: bool


class RenameChat(BaseModel):
    title: str = Field(min_length=1, max_length=120)

    @field_validator('title')
    @classmethod
    def normalize_title(cls, title):
        title = ' '.join(title.split())
        if not title:
            raise ValueError('Chat title must not be empty')
        return title
