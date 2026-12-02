import uuid
from datetime import datetime
from typing import Any
from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import SuggestionStatus, TicketPriority, TicketStatus
from app.schemas.message import MessageOut


class RetrievedSource(BaseModel):
    title: str
    category: str
    snippet: str
    score: float


class AIAnalysisResult(BaseModel):
    """Validated structured output produced by the LLM triage pipeline."""
    predicted_category: str = Field(..., min_length=2, max_length=100)
    predicted_priority: TicketPriority
    confidence_score: float = Field(..., ge=0.0, le=1.0)
    summary: str = Field(..., min_length=5, max_length=2000)
    suggested_routing: str = Field(..., min_length=2, max_length=100)
    suggested_response: str = Field(..., min_length=10, max_length=5000)


class AISuggestionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    ticket_id: uuid.UUID
    predicted_category: str
    predicted_priority: str
    confidence_score: float
    summary: str
    suggested_response: str
    suggested_routing: str
    retrieved_sources: list[dict[str, Any]]
    status: SuggestionStatus
    edited_response: str | None = None
    rejection_reason: str | None = None
    reviewed_by_id: uuid.UUID | None = None
    reviewed_at: datetime | None = None
    model_name: str
    created_at: datetime


class SuggestionApproveRequest(BaseModel):
    edited_response: str | None = Field(default=None, min_length=1, max_length=10000)
    new_status: TicketStatus | None = None


class SuggestionRejectRequest(BaseModel):
    rejection_reason: str | None = Field(default=None, max_length=1000)


class SuggestionApprovalResponse(BaseModel):
    suggestion: AISuggestionOut
    dispatched_message: MessageOut
    ticket_status: TicketStatus
