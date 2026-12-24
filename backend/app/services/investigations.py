from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agent.schemas import InvestigationResult
from app.db.models import ChatSession, InvestigationReport
from app.services.chats import ChatOwner, owned_chat
from app.schemas.investigations import InvestigationPage, InvestigationSummary, SavedInvestigation


def saved_result(report: InvestigationReport) -> SavedInvestigation:
    return SavedInvestigation(**report.result, id=report.id, created_at=report.created_at,
                              chat_session_id=report.chat_session_id)


def save_report(db: Session, result: InvestigationResult, *, chat_id: UUID | None = None,
                new_chat_owner: ChatOwner | None = None, owner: ChatOwner | None = None) -> SavedInvestigation:
    if new_chat_owner is not None:
        title = result.question if len(result.question) <= 120 else result.question[:119] + '…'
        chat = ChatSession(snapshot_id=result.snapshot_id, owner_key_hash=new_chat_owner.digest,
                           user_id=new_chat_owner.user_id, title=title)
        db.add(chat)
        db.flush()
        chat_id = chat.id
    elif chat_id is not None:
        chat = owned_chat(db, chat_id, owner, result.snapshot_id)
        chat.updated_at = func.now()
    report = InvestigationReport(snapshot_id=result.snapshot_id, question=result.question, chat_session_id=chat_id,
                                 status=result.status, result=result.model_dump(mode='json'))
    db.add(report)
    db.commit()
    db.refresh(report)
    return saved_result(report)


def list_reports(db: Session, snapshot_id: UUID, offset: int, limit: int,
                 chat_id: UUID | None = None) -> InvestigationPage:
    # Select summaries only: evidence/source windows stay out of history pages.
    rows = db.execute(select(InvestigationReport.id, InvestigationReport.question,
                             InvestigationReport.status, InvestigationReport.created_at)
                      .where(InvestigationReport.snapshot_id == snapshot_id, InvestigationReport.chat_session_id == chat_id)
                      .order_by(InvestigationReport.created_at.desc(), InvestigationReport.id.desc())
                      .offset(offset).limit(limit + 1)).all()
    return InvestigationPage(snapshot_id=snapshot_id, offset=offset, limit=limit,
                             has_more=len(rows) > limit, items=[
                                 InvestigationSummary(**row._mapping) for row in rows[:limit]])
