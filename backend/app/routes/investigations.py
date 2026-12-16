from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy.orm import Session

from app.agent.runner import InvestigationFailure, investigate
from app.agent.schemas import InvestigationRequest, InvestigationResult
from app.db.models import Snapshot

router = APIRouter(tags=['investigations'])


@router.post('/snapshots/{snapshot_id}/investigations', response_model=InvestigationResult)
def create_investigation(snapshot_id: UUID, payload: InvestigationRequest, request: Request) -> InvestigationResult:
    """Run a bounded, read-only investigation. This version does not persist reports."""
    engine = request.app.state.db_engine
    with Session(engine) as db:
        snapshot = db.get(Snapshot, snapshot_id)
        if snapshot is None:
            raise HTTPException(404, 'Snapshot not found')
        if snapshot.status != 'ready':
            raise HTTPException(409, 'Snapshot structural index is not ready')
    try:
        return investigate(engine, snapshot_id, payload, request.app.state.settings)
    except InvestigationFailure as exc:
        raise HTTPException(503, str(exc)) from exc
