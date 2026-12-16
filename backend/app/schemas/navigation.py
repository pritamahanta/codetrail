from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.schemas.analysis import FunctionInfo


class FunctionItem(FunctionInfo):
    index: int
    source_url: str


class FunctionPage(BaseModel):
    snapshot_id: UUID
    commit_sha: str
    file_id: UUID
    path: str
    items: list[FunctionItem]
    total: int
    offset: int
    limit: int


class ImportRelation(BaseModel):
    source_file_id: UUID
    source_path: str
    target_file_id: UUID | None
    target_path: str | None
    kind: Literal['imports'] = 'imports'
    specifier: str
    line: int
    resolved: bool
    source_url: str


class NeighborPage(BaseModel):
    snapshot_id: UUID
    commit_sha: str
    file_id: UUID
    path: str
    direction: Literal['incoming', 'outgoing', 'both']
    items: list[ImportRelation]
    total: int
    offset: int
    limit: int
