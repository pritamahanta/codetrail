from uuid import UUID

from pydantic import BaseModel


class SearchHit(BaseModel):
    file_id: UUID
    path: str
    line: int
    snippet: str
    source_url: str


class SearchResponse(BaseModel):
    snapshot_id: UUID
    commit_sha: str
    query: str
    items: list[SearchHit]
    has_more: bool


class SourceResponse(BaseModel):
    file_id: UUID
    snapshot_id: UUID
    commit_sha: str
    path: str
    start_line: int
    end_line: int
    total_lines: int
    content: str
    source_url: str
