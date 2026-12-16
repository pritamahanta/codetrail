from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.schemas import InvestigationResult
from app.db.models import InvestigationReport
from app.schemas.investigations import InvestigationPage, InvestigationSummary, SavedInvestigation


def saved_result(report: InvestigationReport) -> SavedInvestigation:
    return SavedInvestigation(**report.result, id=report.id, created_at=report.created_at)


def save_report(db: Session, result: InvestigationResult) -> SavedInvestigation:
    report = InvestigationReport(snapshot_id=result.snapshot_id, question=result.question,
                                 status=result.status, result=result.model_dump(mode='json'))
    db.add(report)
    db.commit()
    db.refresh(report)
    return saved_result(report)


def list_reports(db: Session, snapshot_id: UUID, offset: int, limit: int) -> InvestigationPage:
    # Select summaries only: evidence/source windows stay out of history pages.
    rows = db.execute(select(InvestigationReport.id, InvestigationReport.question,
                             InvestigationReport.status, InvestigationReport.created_at)
                      .where(InvestigationReport.snapshot_id == snapshot_id)
                      .order_by(InvestigationReport.created_at.desc(), InvestigationReport.id.desc())
                      .offset(offset).limit(limit + 1)).all()
    return InvestigationPage(snapshot_id=snapshot_id, offset=offset, limit=limit,
                             has_more=len(rows) > limit, items=[
                                 InvestigationSummary(**row._mapping) for row in rows[:limit]])
