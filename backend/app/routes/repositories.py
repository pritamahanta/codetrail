from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.db.models import Repository
from app.db.session import get_db
from app.schemas.repositories import RepositoryCreate, RepositoryResponse
from app.services.repositories import register_repository

router = APIRouter(prefix="/repositories", tags=["repositories"])
Database = Annotated[Session, Depends(get_db)]


@router.post("", response_model=RepositoryResponse, status_code=201,
             responses={200: {"model": RepositoryResponse, "description": "Already registered"}})
def create_repository(payload: RepositoryCreate, response: Response, db: Database) -> Repository:
    """Register a URL locally. Does not verify GitHub existence or start indexing."""
    repository, created = register_repository(db, payload.url)
    if not created:
        response.status_code = 200
    response.headers["Location"] = f"/repositories/{repository.id}"
    return repository


@router.get("/{repository_id}", response_model=RepositoryResponse)
def get_repository(repository_id: UUID, db: Database) -> Repository:
    repository = db.get(Repository, repository_id)
    if repository is None:
        raise HTTPException(status_code=404, detail="Repository not found")
    return repository
