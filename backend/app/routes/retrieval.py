from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Repository, Snapshot, SourceFile
from app.db.session import get_db
from app.schemas.retrieval import SearchResponse, SourceResponse
from app.services.retrieval import SourceTooLarge, read_source, search_code

router = APIRouter(prefix='/snapshots/{snapshot_id}', tags=['retrieval'])
Database = Annotated[Session, Depends(get_db)]


def ready_snapshot(db: Session, snapshot_id: UUID) -> tuple[Snapshot, Repository]:
    snapshot = db.get(Snapshot, snapshot_id)
    if snapshot is None:
        raise HTTPException(404, 'Snapshot not found')
    if snapshot.status != 'ready':
        raise HTTPException(409, 'Snapshot structural index is not ready')
    return snapshot, db.get(Repository, snapshot.repository_id)


@router.get('/search', response_model=SearchResponse)
def search(snapshot_id: UUID, db: Database, q: str = Query(min_length=1, max_length=120),
           limit: int = Query(10, ge=1, le=20)) -> SearchResponse:
    q = q.strip()
    if not q or '\n' in q or '\r' in q:
        raise HTTPException(422, 'Use a nonempty, single-line search query')
    snapshot, repo = ready_snapshot(db, snapshot_id)
    return search_code(db, repo, snapshot, q, limit)


@router.get('/files/{file_id}/source', response_model=SourceResponse)
def source(snapshot_id: UUID, file_id: UUID, db: Database,
           start_line: int = Query(1, ge=1), limit: int = Query(80, ge=1, le=200)) -> SourceResponse:
    snapshot, repo = ready_snapshot(db, snapshot_id)
    file = db.scalar(select(SourceFile).where(SourceFile.id == file_id, SourceFile.snapshot_id == snapshot_id))
    if file is None:
        raise HTTPException(404, 'File not found in this snapshot')
    try:
        return read_source(repo, snapshot, file, start_line, limit)
    except SourceTooLarge as exc:
        raise HTTPException(413, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
