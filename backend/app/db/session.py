from collections.abc import Iterator

from fastapi import Request
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session


def build_engine(database_url: str) -> Engine:
    # Connections are opened lazily, when first used.
    return create_engine(database_url, pool_pre_ping=True)


def get_db(request: Request) -> Iterator[Session]:
    # Each request receives a separate session. Callers explicitly commit writes.
    # Uncommitted work is rolled back when the session closes.
    with Session(request.app.state.db_engine) as session:
        yield session
