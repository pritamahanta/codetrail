from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.retrieval import SourceResponse


class InvestigationRequest(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    use_semantic: bool = True
    new_chat: bool = False
    chat_session_id: UUID | None = None

    @model_validator(mode='after')
    def one_chat_mode(self):
        if self.new_chat and self.chat_session_id is not None:
            raise ValueError('Choose a new chat or an existing chat, not both')
        return self

    @field_validator('question')
    @classmethod
    def normalize_question(cls, value: str) -> str:
        value = ' '.join(value.split())
        if len(value) < 3:
            raise ValueError('Question must contain at least three non-whitespace characters')
        return value


class CitedClaim(BaseModel):
    text: str = Field(min_length=1, max_length=1200)
    evidence_ids: list[str] = Field(min_length=1, max_length=5)


class Findings(BaseModel):
    status: Literal['answered', 'insufficient_evidence']
    findings: list[CitedClaim] = Field(default_factory=list, max_length=8)
    proposed_changes: list[CitedClaim] = Field(default_factory=list, max_length=5)
    uncertainties: list[str] = Field(default_factory=list, max_length=8)

    @model_validator(mode='after')
    def answered_requires_findings(self):
        if self.status == 'answered' and not self.findings:
            raise ValueError('An answered investigation needs cited findings')
        return self


class Evidence(SourceResponse):
    evidence_id: str


class ToolEvent(BaseModel):
    tool: str
    arguments: dict
    ok: bool
    duration_ms: int
    result_chars: int


class InvestigationResult(BaseModel):
    snapshot_id: UUID
    commit_sha: str
    question: str
    model: str
    status: Literal['answered', 'insufficient_evidence', 'limit_reached']
    findings: list[CitedClaim]
    proposed_changes: list[CitedClaim]
    uncertainties: list[str]
    evidence: list[Evidence]
    tool_events: list[ToolEvent]
    total_chunks: int
    embedded_chunks: int
    model_requests: int
    input_tokens: int
    output_tokens: int
    provider_retries: int = Field(default=0, ge=0, le=2)
