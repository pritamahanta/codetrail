"""Durable, atomic daily admission budgets for public write requests."""
import hashlib
from datetime import datetime, time, timedelta, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError

from app.db.models import PublicQuota


class PublicQuotaExceeded(Exception):
    pass


def account_scope(day, account_id: UUID) -> str:
    return hashlib.sha256(f'{day}:account:{account_id}'.encode()).hexdigest()


def quota_reset_at(day):
    return datetime.combine(day + timedelta(days=1), time.min, tzinfo=timezone.utc)


def account_limits(settings, action):
    if action == 'investigate':
        return settings.public_daily_investigations, settings.public_account_daily_investigations
    if action == 'index':
        return settings.public_daily_analyses, settings.public_account_daily_analyses
    if action in {'register', 'snapshot'}:
        return settings.public_daily_setup, settings.public_account_daily_setup
    raise ValueError('Unknown quota action')


def account_usage(engine, settings, account_id: UUID, now=None):
    day = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).date()
    scope = account_scope(day, account_id)
    with engine.connect() as connection:
        rows = connection.execute(select(PublicQuota.action, PublicQuota.scope, PublicQuota.count)
            .where(PublicQuota.day == day, PublicQuota.scope.in_(['global', scope]),
                   PublicQuota.action.in_(['index', 'investigate']))).all()
    counts = {(action, key): count for action, key, count in rows}
    result = {'reset_at': quota_reset_at(day).isoformat()}
    for name, action in [('analyses', 'index'), ('investigations', 'investigate')]:
        global_limit, limit = account_limits(settings, action)
        used = counts.get((action, scope), 0)
        global_remaining = max(0, global_limit - counts.get((action, 'global'), 0))
        result[name] = {'used': used, 'limit': limit, 'remaining': max(0, limit - used),
                        'global_remaining': global_remaining}
    return result


def reserve_public_quota(engine, action: str, client_host: str, global_limit: int, client_limit: int,
                         now: datetime | None = None, *, account_id: UUID | None = None) -> None:
    day = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).date()
    # Avoid storing raw client addresses; day-specific hashes are not an anonymization guarantee.
    client_scope = (account_scope(day, account_id) if account_id is not None else
                    hashlib.sha256(f'{day}:{client_host}'.encode()).hexdigest())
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
