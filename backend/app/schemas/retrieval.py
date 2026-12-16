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


class ChunkResponse(BaseModel):
    id: UUID
    file_id: UUID
    path: str
    name: str | None
    kind: str
    start_line: int
    end_line: int
    content: str
    source_url: str
    chunker_version: str


class ChunkPage(BaseModel):
    snapshot_id: UUID
    commit_sha: str
    items: list[ChunkResponse]
    offset: int
    limit: int
    has_more: bool
