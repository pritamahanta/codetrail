from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.agent.runner import InvestigationFailure, investigate
from app.agent.schemas import InvestigationRequest
from app.db.models import InvestigationReport, Snapshot
from app.schemas.investigations import InvestigationPage, SavedInvestigation
from app.services.investigations import list_reports, save_report, saved_result
from app.services.investigation_stream import InvestigationStream

router = APIRouter(tags=['investigations'])


@router.post('/snapshots/{snapshot_id}/investigations', response_model=SavedInvestigation,
             responses={200: {'content': {'text/event-stream': {'schema': {'type': 'string'}}}}})
def create_investigation(snapshot_id: UUID, payload: InvestigationRequest, request: Request):
    """Run a bounded investigation and save the returned report."""
    engine = request.app.state.db_engine
    # Anonymous users may use keyword retrieval, but cannot spend embedding-query quota.
    if getattr(request.state, 'public_write', False):
        payload = payload.model_copy(update={'use_semantic': False})
    try:
        with Session(engine) as db:
            snapshot = db.get(Snapshot, snapshot_id)
            if snapshot is None:
                raise HTTPException(404, 'Snapshot not found')
            if snapshot.status != 'ready':
                raise HTTPException(409, 'Snapshot structural index is not ready')
            # Check the new table before spending provider quota.
            db.execute(select(InvestigationReport.id).limit(0))
    except SQLAlchemyError as exc:
        raise HTTPException(503, 'Investigation storage unavailable; check database and migration 0005') from exc
    settings = request.app.state.settings
    if request.headers.get('accept', '').strip().lower() == 'text/event-stream':
        return InvestigationStream(lambda progress: run_and_save(engine, snapshot_id, payload, settings, progress))
    return run_and_save(engine, snapshot_id, payload, settings)


def run_and_save(engine, snapshot_id, payload, settings, progress=None):
    try:
        if progress is None:
            result = investigate(engine, snapshot_id, payload, settings)
        else:
            result = investigate(engine, snapshot_id, payload, settings, progress=progress)
    except InvestigationFailure as exc:
        raise HTTPException(503, str(exc)) from exc
    if progress is not None:
        progress("saving", {})
    try:
        with Session(engine) as db:
            return save_report(db, result)
    except SQLAlchemyError as exc:
        raise HTTPException(503, 'Investigation ran but its report could not be saved; retrying will call Gemini again') from exc


@router.get('/investigations/{investigation_id}', response_model=SavedInvestigation)
def get_investigation(investigation_id: UUID, request: Request) -> SavedInvestigation:
    with Session(request.app.state.db_engine) as db:
        report = db.get(InvestigationReport, investigation_id)
        if report is None:
            raise HTTPException(404, 'Investigation not found')
        return saved_result(report)


@router.get('/snapshots/{snapshot_id}/investigations', response_model=InvestigationPage)
def get_investigations(snapshot_id: UUID, request: Request, offset: int = Query(default=0, ge=0),
                       limit: int = Query(default=20, ge=1, le=50)) -> InvestigationPage:
    with Session(request.app.state.db_engine) as db:
        if db.get(Snapshot, snapshot_id) is None:
            raise HTTPException(404, 'Snapshot not found')
        return list_reports(db, snapshot_id, offset, limit)
