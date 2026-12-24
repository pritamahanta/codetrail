from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from kombu.exceptions import OperationalError
from pydantic import BaseModel
from redis.exceptions import RedisError
from sqlalchemy.orm import Session

from app.access import reserve_account_action
from app.db.models import Snapshot
from app.db.session import get_db
from app.workers.tasks import run_snapshot

router = APIRouter(tags=['indexing'])


class IndexJobResponse(BaseModel):
    snapshot_id: UUID
    task_id: str | None
    status: Literal['queued', 'ready']


@router.post('/snapshots/{snapshot_id}/index', status_code=202, response_model=IndexJobResponse,
             responses={200: {'model': IndexJobResponse}})
def enqueue_index(snapshot_id: UUID, request: Request, response: Response,
                  db: Annotated[Session, Depends(get_db)]) -> IndexJobResponse:
    """Queue download + structural indexing. Poll GET /snapshots/{id} for progress."""
    snapshot = db.get(Snapshot, snapshot_id)
    if snapshot is None:
        raise HTTPException(404, 'Snapshot not found')
    if snapshot.status == 'ready':
        response.status_code = 200
        return IndexJobResponse(snapshot_id=snapshot_id, task_id=None, status='ready')
    reserve_account_action(request, 'index')
    try:
        result = run_snapshot.apply_async(args=[str(snapshot_id)], retry=False)
    except (OperationalError, RedisError, OSError) as exc:
        raise HTTPException(503, 'Queue unavailable; start Redis and retry') from exc
    return IndexJobResponse(snapshot_id=snapshot_id, task_id=result.id, status='queued')
