"""Durable, atomic daily admission budgets for anonymous write requests."""
from datetime import datetime, timezone
import hashlib

from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError

from app.db.models import PublicQuota


class PublicQuotaExceeded(Exception):
    pass


def reserve_public_quota(engine, action: str, client_host: str, global_limit: int, client_limit: int,
                         now: datetime | None = None) -> None:
    day = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).date()
    # Avoid storing raw client addresses; day-specific hashes are not an anonymization guarantee.
    client_scope = hashlib.sha256(f'{day}:{client_host}'.encode()).hexdigest()
    table = PublicQuota.__table__
    dialect = engine.dialect.name
    if dialect not in ('postgresql', 'sqlite'):
        raise SQLAlchemyError('Unsupported quota storage dialect')
    insert = postgres_insert if dialect == 'postgresql' else sqlite_insert
    # The conditional upsert is atomic. Roll back BOTH counters if either limit rejects.
    # Always acquire global before client to keep the lock order consistent.
    with engine.begin() as connection:
        for scope, limit in [('global', global_limit), (client_scope, client_limit)]:
            statement = insert(table).values(day=day, action=action, scope=scope, count=1)
            statement = statement.on_conflict_do_update(
                index_elements=[table.c.day, table.c.action, table.c.scope],
                set_={'count': table.c.count + 1},
                where=table.c.count < limit,
            ).returning(table.c.count)
            if connection.execute(statement).scalar_one_or_none() is None:
                raise PublicQuotaExceeded(scope)
