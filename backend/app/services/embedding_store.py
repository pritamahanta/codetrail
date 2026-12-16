from uuid import UUID

from sqlalchemy import and_, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import ChunkEmbedding, CodeChunk, Snapshot, SourceFile
from app.services.embeddings import EmbeddingError, GeminiEmbeddings, PROFILE


def embedding_counts(db: Session, snapshot_id: UUID) -> tuple[int, int]:
    base = select(CodeChunk).join(SourceFile).where(SourceFile.snapshot_id == snapshot_id)
    total = db.scalar(select(func.count()).select_from(base.subquery()))
    done = db.scalar(select(func.count()).select_from(base.join(ChunkEmbedding, and_(
        ChunkEmbedding.chunk_id == CodeChunk.id, ChunkEmbedding.profile == PROFILE,
    )).subquery()))
    return total, done


def embed_snapshot(engine, snapshot_id: UUID, provider: GeminiEmbeddings, limit: int) -> int:
    with Session(engine) as db:
        snapshot = db.get(Snapshot, snapshot_id)
        if snapshot is None or snapshot.status != 'ready':
            raise EmbeddingError('Snapshot must exist and be ready')
        if embedding_counts(db, snapshot_id)[0] == 0:
            raise EmbeddingError('No chunks found; run the chunk backfill command first')
        pending = db.execute(select(CodeChunk.id, CodeChunk.content, CodeChunk.name, SourceFile.path)
                             .join(SourceFile).outerjoin(ChunkEmbedding, and_(
                                 ChunkEmbedding.chunk_id == CodeChunk.id, ChunkEmbedding.profile == PROFILE,
                             )).where(SourceFile.snapshot_id == snapshot_id, ChunkEmbedding.chunk_id.is_(None))
                             .order_by(SourceFile.path, CodeChunk.start_line).limit(limit)).all()
    stored = 0
    for chunk_id, content, name, path in pending:
        vector = provider.document(content, f'{path} {name or ""}'.strip())
        with Session(engine) as db:
            if db.get(CodeChunk, chunk_id) is None:
                raise EmbeddingError('Chunks changed during embedding; rerun after chunking finishes')
            if db.get(ChunkEmbedding, (chunk_id, PROFILE)) is not None:
                continue
            db.add(ChunkEmbedding(chunk_id=chunk_id, profile=PROFILE, vector=vector))
            try:
                db.commit()
                stored += 1
            except IntegrityError:
                db.rollback()
                if db.get(ChunkEmbedding, (chunk_id, PROFILE)) is None:
                    raise
    return stored
