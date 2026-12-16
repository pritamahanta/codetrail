from uuid import UUID

from typing import Literal

from pydantic import BaseModel, Field, field_validator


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


class ChunkSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    mode: Literal['semantic', 'hybrid'] = 'hybrid'
    limit: int = Field(default=5, ge=1, le=10)

    @field_validator('query')
    @classmethod
    def normalize_query(cls, value: str) -> str:
        value = ' '.join(value.split())
        if not value:
            raise ValueError('Query must not be blank')
        return value


class RankedChunk(ChunkResponse):
    rank_score: float
    matched_by: list[Literal['semantic', 'keyword']]
    cosine_distance: float | None


class ChunkSearchResponse(BaseModel):
    snapshot_id: UUID
    commit_sha: str
    query: str
    mode: Literal['semantic', 'hybrid']
    semantic_used: bool
    total_chunks: int
    embedded_chunks: int
    warnings: list[str]
    items: list[RankedChunk]
