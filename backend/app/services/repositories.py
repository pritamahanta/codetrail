from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import Repository


def register_repository(session: Session, normalized_url: str) -> tuple[Repository, bool]:
    """Return the existing record or commit a new one; URL must be validated."""
    owner, name = normalized_url.rsplit("/", 2)[-2:]
    query = select(Repository).where(Repository.owner == owner, Repository.name == name)
    existing = session.scalar(query)
    if existing is not None:
        return existing, False
    repository = Repository(owner=owner, name=name)
    session.add(repository)
    try:
        session.commit()
    except IntegrityError:
        # Another request may have inserted the same identity after our lookup.
        session.rollback()
        existing = session.scalar(query)
        if existing is None:
            raise
        return existing, False
    session.refresh(repository)
    return repository, True
