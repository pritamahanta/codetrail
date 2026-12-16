from collections.abc import Callable
from dataclasses import dataclass
import re
from uuid import UUID

from sqlalchemy import case, or_, select
from sqlalchemy.orm import Session

from app.db.models import ChunkEmbedding, CodeChunk, Repository, Snapshot, SourceFile
from app.schemas.retrieval import ChunkSearchRequest, ChunkSearchResponse, RankedChunk
from app.services.embedding_store import embedding_counts
from app.services.embeddings import PROFILE
from app.services.retrieval import source_url

CANDIDATE_LIMIT = 30
STOP_WORDS = {'a', 'an', 'and', 'are', 'can', 'do', 'does', 'for', 'how', 'i', 'in',
              'is', 'it', 'of', 'on', 'or', 'the', 'this', 'to', 'what', 'where', 'with'}


class NoEmbeddingsError(ValueError):
    pass


@dataclass
class Candidate:
    chunk: CodeChunk
    path: str
    distance: float | None = None


def semantic_statement(snapshot_id: UUID, vector: list[float]):
    distance = ChunkEmbedding.vector.cosine_distance(vector)
    return (select(CodeChunk, SourceFile.path, distance.label('distance')).select_from(CodeChunk)
            .join(SourceFile, CodeChunk.file_id == SourceFile.id)
            .join(ChunkEmbedding, ChunkEmbedding.chunk_id == CodeChunk.id)
            .where(SourceFile.snapshot_id == snapshot_id, ChunkEmbedding.profile == PROFILE)
            .order_by(distance, SourceFile.path, CodeChunk.start_line).limit(CANDIDATE_LIMIT))


def semantic_candidates(db: Session, snapshot_id: UUID, vector: list[float]) -> list[Candidate]:
    return [Candidate(chunk, path, float(distance))
            for chunk, path, distance in db.execute(semantic_statement(snapshot_id, vector)).all()]


def keyword_candidates(db: Session, snapshot_id: UUID, query: str) -> list[Candidate]:
    terms = list(dict.fromkeys(term.lower() for term in re.findall(r'[A-Za-z_][A-Za-z0-9_]{1,63}', query)
                               if term.lower() not in STOP_WORDS))[:10]
    if not terms:
        return []
    predicates, weights = [], []
    for term in terms:
        path = SourceFile.path.icontains(term, autoescape=True)
        name = CodeChunk.name.icontains(term, autoescape=True)
        content = CodeChunk.content.icontains(term, autoescape=True)
        predicates.extend([path, name, content])
        weights.append(case((path, 3), else_=0) + case((name, 4), else_=0) + case((content, 1), else_=0))
    statement = (select(CodeChunk, SourceFile.path).select_from(CodeChunk)
                 .join(SourceFile, CodeChunk.file_id == SourceFile.id)
                 .where(SourceFile.snapshot_id == snapshot_id, or_(*predicates))
                 .order_by(sum(weights).desc(), SourceFile.path, CodeChunk.start_line).limit(CANDIDATE_LIMIT))
    return [Candidate(chunk, path) for chunk, path in db.execute(statement).all()]


def fuse_candidates(semantic: list[Candidate], keyword: list[Candidate]):
    merged = {}
    for label, candidates in [('semantic', semantic), ('keyword', keyword)]:
        seen = set()
        for rank, candidate in enumerate(candidates, 1):
            chunk_id = candidate.chunk.id
            if chunk_id in seen:
                continue
            seen.add(chunk_id)
            if chunk_id not in merged:
                merged[chunk_id] = [candidate, 0.0, []]
            merged[chunk_id][1] += 1 / (60 + rank)
            merged[chunk_id][2].append(label)
    return sorted(merged.values(), key=lambda item: (
        -item[1], item[0].path, item[0].chunk.start_line, str(item[0].chunk.id),
    ))


def retrieve_chunks(db: Session, repo: Repository, snapshot: Snapshot, request: ChunkSearchRequest,
                    embed_query: Callable[[str], list[float]]) -> ChunkSearchResponse:
    total, embedded = embedding_counts(db, snapshot.id)
    if request.mode == 'semantic' and not embedded:
        raise NoEmbeddingsError('No embeddings available; generate chunk embeddings first')
    warnings = []
    semantic = semantic_candidates(db, snapshot.id, embed_query(request.query)) if embedded else []
    keyword = keyword_candidates(db, snapshot.id, request.query) if request.mode == 'hybrid' else []
    if embedded < total:
        warnings.append(f'Partial embedding coverage: {embedded}/{total} chunks. Semantic search can miss unembedded code.')
    if not embedded and request.mode == 'hybrid':
        warnings.append('No embeddings available; returning keyword matches only.')
    items = []
    for candidate, score, modes in fuse_candidates(semantic, keyword)[:request.limit]:
        chunk = candidate.chunk
        items.append(RankedChunk(
            id=chunk.id, file_id=chunk.file_id, path=candidate.path, name=chunk.name, kind=chunk.kind,
            start_line=chunk.start_line, end_line=chunk.end_line, content=chunk.content,
            chunker_version=chunk.chunker_version, rank_score=score, matched_by=modes,
            cosine_distance=candidate.distance,
            source_url=source_url(repo, snapshot, candidate.path, chunk.start_line, chunk.end_line),
        ))
    return ChunkSearchResponse(snapshot_id=snapshot.id, commit_sha=snapshot.commit_sha,
                               query=request.query, mode=request.mode, semantic_used=bool(embedded),
                               total_chunks=total, embedded_chunks=embedded, warnings=warnings, items=items)
