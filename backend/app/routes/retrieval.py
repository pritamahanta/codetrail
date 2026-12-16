from typing import Annotated, Literal
from collections.abc import Callable
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Repository, Snapshot, SourceFile, CodeChunk
from app.db.session import get_db
from app.schemas.retrieval import SearchResponse, SourceResponse, ChunkPage, ChunkResponse
from app.services.retrieval import SourceTooLarge, read_source, search_code, source_url
from app.services.embedding_store import embedding_counts
from app.services.embeddings import MODEL, DIMENSIONS, PROFILE
from app.services.embeddings import EmbeddingError, GeminiEmbeddings
from app.services.hybrid import NoEmbeddingsError, retrieve_chunks
from app.schemas.retrieval import ChunkSearchRequest, ChunkSearchResponse
from app.schemas.navigation import FunctionPage, NeighborPage
from app.services.navigation import file_functions, file_neighbors, navigation_file

router = APIRouter(prefix='/snapshots/{snapshot_id}', tags=['retrieval'])
Database = Annotated[Session, Depends(get_db)]


def get_query_embedder(request: Request) -> Callable[[str], list[float]]:
    def embed(text: str) -> list[float]:
        with httpx.Client(timeout=30) as client:
            return GeminiEmbeddings(request.app.state.settings.gemini_api_key.get_secret_value(), client).query(text)
    return embed


QueryEmbedder = Annotated[Callable[[str], list[float]], Depends(get_query_embedder)]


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


@router.get('/chunks', response_model=ChunkPage)
def chunks(snapshot_id: UUID, db: Database, offset: int = Query(0, ge=0),
           limit: int = Query(10, ge=1, le=20)) -> ChunkPage:
    snapshot, repo = ready_snapshot(db, snapshot_id)
    rows = db.execute(select(CodeChunk, SourceFile.path).join(SourceFile, CodeChunk.file_id == SourceFile.id)
                      .where(SourceFile.snapshot_id == snapshot_id)
                      .order_by(SourceFile.path, CodeChunk.start_line, CodeChunk.end_line)
                      .offset(offset).limit(limit + 1)).all()
    return ChunkPage(snapshot_id=snapshot_id, commit_sha=snapshot.commit_sha, offset=offset,
                     limit=limit, has_more=len(rows) > limit, items=[ChunkResponse(
                         id=chunk.id, file_id=chunk.file_id, path=path, name=chunk.name, kind=chunk.kind,
                         start_line=chunk.start_line, end_line=chunk.end_line, content=chunk.content,
                         chunker_version=chunk.chunker_version,
                         source_url=source_url(repo, snapshot, path, chunk.start_line, chunk.end_line),
                     ) for chunk, path in rows[:limit]])


@router.get('/embeddings')
def embeddings(snapshot_id: UUID, db: Database) -> dict:
    ready_snapshot(db, snapshot_id)
    total, embedded = embedding_counts(db, snapshot_id)
    return {'snapshot_id': snapshot_id, 'model': MODEL, 'dimensions': DIMENSIONS,
            'profile': PROFILE, 'total_chunks': total, 'embedded_chunks': embedded,
            'pending_chunks': total - embedded}


@router.post('/search', response_model=ChunkSearchResponse)
def ranked_search(snapshot_id: UUID, payload: ChunkSearchRequest, db: Database,
                  embed_query: QueryEmbedder) -> ChunkSearchResponse:
    """Retrieve code chunks. Makes one Gemini query-embedding call when vectors exist."""
    snapshot, repo = ready_snapshot(db, snapshot_id)
    try:
        return retrieve_chunks(db, repo, snapshot, payload, embed_query)
    except NoEmbeddingsError as exc:
        raise HTTPException(409, str(exc)) from exc
    except EmbeddingError as exc:
        raise HTTPException(503, str(exc)) from exc


@router.get('/files/{file_id}/functions', response_model=FunctionPage)
def functions(snapshot_id: UUID, file_id: UUID, db: Database, offset: int = Query(0, ge=0),
              limit: int = Query(20, ge=1, le=100)) -> FunctionPage:
    snapshot, repo = ready_snapshot(db, snapshot_id)
    file = navigation_file(db, snapshot_id, file_id)
    if file is None:
        raise HTTPException(404, 'File not found in this snapshot')
    return file_functions(repo, snapshot, file, offset, limit)


@router.get('/files/{file_id}/neighbors', response_model=NeighborPage)
def neighbors(snapshot_id: UUID, file_id: UUID, db: Database,
              direction: Literal['incoming', 'outgoing', 'both'] = 'both',
              offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100)) -> NeighborPage:
    snapshot, repo = ready_snapshot(db, snapshot_id)
    file = navigation_file(db, snapshot_id, file_id)
    if file is None:
        raise HTTPException(404, 'File not found in this snapshot')
    return file_neighbors(db, repo, snapshot, file, direction, offset, limit)
