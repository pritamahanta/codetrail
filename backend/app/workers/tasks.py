from contextlib import suppress
from pathlib import Path
from uuid import UUID

import httpx
from redis import Redis
from redis.exceptions import LockError, RedisError
from sqlalchemy.orm import Session

from app.analysis.archive import download_snapshot
from app.analysis.index import IndexingError, index_snapshot
from app.config import ROOT, Settings
from app.db.models import Repository, Snapshot
from app.db.session import build_engine
from app.workers.celery_app import celery_app


def process_snapshot(engine, snapshot_id: UUID, storage: Path) -> None:
    """Caller must hold the snapshot lock. CLI indexing must not run concurrently."""
    with Session(engine) as db:
        snapshot = db.get(Snapshot, snapshot_id)
        if snapshot is None:
            raise IndexingError('Snapshot not found')
        if snapshot.status == 'ready':
            return
        repository = db.get(Repository, snapshot.repository_id)
        owner, name, sha = repository.owner, repository.name, snapshot.commit_sha
        # Owning the worker lock means any former worker lease has expired.
        snapshot.status = 'pending'
        snapshot.error = None
        db.commit()
    try:
        folder = storage / str(snapshot_id)
        if not folder.exists():
            with httpx.Client(timeout=15, headers={'User-Agent': 'CodeTrail', 'Accept-Encoding': 'identity'}) as client:
                download_snapshot(client, owner, name, sha, snapshot_id, storage)
        index_snapshot(engine, snapshot_id, storage)
    except Exception:
        with Session(engine) as db:
            snapshot = db.get(Snapshot, snapshot_id)
            if snapshot is not None and snapshot.status != 'ready':
                snapshot.status = 'failed'
                snapshot.error = 'Background processing failed; check worker logs and source setup'
                db.commit()
        raise


@celery_app.task(bind=True, name='codetrail.process_snapshot', max_retries=None)
def run_snapshot(self, snapshot_id: str):
    snapshot_uuid = UUID(snapshot_id)
    settings = Settings()
    redis = Redis.from_url(settings.redis_url.get_secret_value(), socket_connect_timeout=2, socket_timeout=2)
    # The 300s lease outlasts the worker's 180s hard limit. Use prefork workers.
    lock = redis.lock(f'codetrail:snapshot:{snapshot_uuid}', timeout=300, blocking=False)
    try:
        try:
            acquired = lock.acquire()
        except RedisError as exc:
            raise self.retry(exc=exc, countdown=10, max_retries=3)
        if not acquired:
            raise self.retry(countdown=10, max_retries=None)
        engine = None
        try:
            engine = build_engine(settings.database_url.get_secret_value())
            process_snapshot(engine, snapshot_uuid, ROOT.parent / '.data' / 'snapshots')
        finally:
            if engine is not None:
                engine.dispose()
            with suppress(LockError, RedisError):
                lock.release()
    finally:
        redis.close()
