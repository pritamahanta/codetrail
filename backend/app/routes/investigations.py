from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, Request, Response
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.agent.runner import InvestigationFailure, investigate
from app.agent.schemas import InvestigationRequest
from app.db.models import ChatSession, InvestigationReport, Snapshot
from app.schemas.investigations import InvestigationPage, SavedInvestigation
from app.services.chats import CHAT_KEY_HEADER, chat_digest, owned_chat, require_chat_digest
from app.services.investigations import list_reports, save_report, saved_result
from app.services.investigation_stream import InvestigationStream

router = APIRouter(tags=['investigations'])


@router.post('/snapshots/{snapshot_id}/investigations', response_model=SavedInvestigation,
             responses={200: {'content': {'text/event-stream': {'schema': {'type': 'string'}}}}})
def create_investigation(snapshot_id: UUID, payload: InvestigationRequest, request: Request, response: Response,
                         chat_key: str | None = Header(default=None, alias=CHAT_KEY_HEADER)):
    """Run a bounded investigation and save the returned report."""
    engine = request.app.state.db_engine
    # Anonymous users may use keyword retrieval, but cannot spend embedding-query quota.
    if getattr(request.state, 'public_write', False):
        payload = payload.model_copy(update={'use_semantic': False})
    owner_digest = None
    if payload.new_chat:
        owner_digest = require_chat_digest(chat_key)
    elif payload.chat_session_id is not None:
        owner_digest = chat_digest(chat_key)
    response.headers['Cache-Control'] = 'no-store'
    try:
        with Session(engine) as db:
            snapshot = db.get(Snapshot, snapshot_id)
            if snapshot is None:
                raise HTTPException(404, 'Snapshot not found')
            if snapshot.status != 'ready':
                raise HTTPException(409, 'Snapshot structural index is not ready')
            # Check the new table before spending provider quota.
            db.execute(select(InvestigationReport.id, InvestigationReport.chat_session_id).limit(0))
            if payload.chat_session_id is not None:
                owned_chat(db, payload.chat_session_id, owner_digest, snapshot_id)
            if payload.new_chat:
                db.execute(select(ChatSession.id).limit(0))
    except SQLAlchemyError as exc:
        raise HTTPException(503, 'Investigation storage unavailable; check database and migration 0005 or 0007') from exc
    settings = request.app.state.settings
    if request.headers.get('accept', '').strip().lower() == 'text/event-stream':
        return InvestigationStream(lambda progress: run_and_save(engine, snapshot_id, payload, settings, progress, owner_digest))
    return run_and_save(engine, snapshot_id, payload, settings, owner_digest=owner_digest)


def run_and_save(engine, snapshot_id, payload, settings, progress=None, owner_digest=None):
    try:
        if progress is None:
            result = investigate(engine, snapshot_id, payload, settings)
        else:
            result = investigate(engine, snapshot_id, payload, settings, progress=progress)
    except InvestigationFailure as exc:
        raise HTTPException(503, str(exc)) from exc
    if result.snapshot_id != snapshot_id:
        raise HTTPException(503, 'Investigation result does not match the selected repository version')
    if progress is not None:
        progress("saving", {})
    try:
        with Session(engine) as db:
            if payload.new_chat:
                return save_report(db, result, new_chat_owner=owner_digest)
            if payload.chat_session_id is not None:
                return save_report(db, result, chat_id=payload.chat_session_id, owner_digest=owner_digest)
            return save_report(db, result)
    except SQLAlchemyError as exc:
        raise HTTPException(503, 'Investigation ran but its report could not be saved; retrying will call Gemini again') from exc


@router.get('/investigations/{investigation_id}', response_model=SavedInvestigation)
def get_investigation(investigation_id: UUID, request: Request, response: Response,
                      chat_key: str | None = Header(default=None, alias=CHAT_KEY_HEADER)) -> SavedInvestigation:
    response.headers['Cache-Control'] = 'no-store'
    with Session(request.app.state.db_engine) as db:
        report = db.get(InvestigationReport, investigation_id)
        if report is None:
            raise HTTPException(404, 'Investigation not found')
        if report.chat_session_id is not None:
            try:
                owned_chat(db, report.chat_session_id, chat_digest(chat_key), report.snapshot_id)
            except HTTPException as exc:
                raise HTTPException(404, 'Investigation not found') from exc
        return saved_result(report)


@router.get('/snapshots/{snapshot_id}/investigations', response_model=InvestigationPage)
def get_investigations(snapshot_id: UUID, request: Request, response: Response, offset: int = Query(default=0, ge=0),
                       limit: int = Query(default=20, ge=1, le=50),
                       chat_session_id: UUID | None = Query(default=None),
                       chat_key: str | None = Header(default=None, alias=CHAT_KEY_HEADER)) -> InvestigationPage:
    response.headers['Cache-Control'] = 'no-store'
    with Session(request.app.state.db_engine) as db:
        if db.get(Snapshot, snapshot_id) is None:
            raise HTTPException(404, 'Snapshot not found')
        if chat_session_id is not None:
            owned_chat(db, chat_session_id, chat_digest(chat_key), snapshot_id)
        return list_reports(db, snapshot_id, offset, limit, chat_session_id)
