from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import Repository, Snapshot


def save_snapshot(db: Session, repository: Repository, sha: str) -> tuple[Snapshot, bool]:
    query = select(Snapshot).where(
        Snapshot.repository_id == repository.id, Snapshot.commit_sha == sha,
    )
    existing = db.scalar(query)
    if existing is not None:
        return existing, False
    snapshot = Snapshot(repository_id=repository.id, commit_sha=sha)
    db.add(snapshot)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(query)
        if existing is None:
            raise
        return existing, False
    db.refresh(snapshot)
    return snapshot, True
