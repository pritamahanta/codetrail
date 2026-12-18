from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.agent.schemas import InvestigationResult


class SavedInvestigation(InvestigationResult):
    id: UUID
    created_at: datetime
    chat_session_id: UUID | None = None


class InvestigationSummary(BaseModel):
    id: UUID
    question: str
    status: Literal['answered', 'insufficient_evidence', 'limit_reached']
    created_at: datetime


class InvestigationPage(BaseModel):
    snapshot_id: UUID
    items: list[InvestigationSummary]
    offset: int
    limit: int
    has_more: bool
