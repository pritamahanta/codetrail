from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Repository, Snapshot, SourceFile
from app.db.session import get_db
from app.schemas.snapshots import SnapshotResponse
from app.schemas.analysis import FilePage, FileResponse
from app.services.github import GitHubClient, GitHubError, get_github
from app.services.snapshots import save_snapshot

router = APIRouter(tags=["snapshots"])
Database = Annotated[Session, Depends(get_db)]
GitHub = Annotated[GitHubClient, Depends(get_github)]


@router.post("/repositories/{repository_id}/snapshots", response_model=SnapshotResponse,
             status_code=201, responses={200: {"model": SnapshotResponse}})
def create_snapshot(repository_id: UUID, db: Database, github: GitHub, response: Response) -> Snapshot:
    """Resolve the default branch and save its commit. Indexing is not started yet."""
    repository = db.get(Repository, repository_id)
    if repository is None:
        raise HTTPException(404, "Repository not found")
    try:
        sha = github.latest_commit(repository.owner, repository.name)
    except GitHubError as exc:
        raise HTTPException(exc.status, exc.message) from exc
    snapshot, created = save_snapshot(db, repository, sha)
    if not created:
        response.status_code = 200
    response.headers["Location"] = f"/snapshots/{snapshot.id}"
    return snapshot


@router.get("/snapshots/{snapshot_id}", response_model=SnapshotResponse)
def get_snapshot(snapshot_id: UUID, db: Database) -> Snapshot:
    snapshot = db.get(Snapshot, snapshot_id)
    if snapshot is None:
        raise HTTPException(404, "Snapshot not found")
    return snapshot


@router.get('/snapshots/{snapshot_id}/files', response_model=FilePage)
def get_files(snapshot_id: UUID, db: Database, offset: int = Query(0, ge=0),
              limit: int = Query(50, ge=1, le=100)) -> FilePage:
    snapshot = db.get(Snapshot, snapshot_id)
    if snapshot is None:
        raise HTTPException(404, 'Snapshot not found')
    if snapshot.status != 'ready':
        raise HTTPException(409, 'Snapshot structural index is not ready')
    rows = db.scalars(select(SourceFile).where(SourceFile.snapshot_id == snapshot_id)
                      .order_by(SourceFile.path).offset(offset).limit(limit)).all()
    return FilePage(items=[FileResponse.model_validate(row) for row in rows], offset=offset, limit=limit)
