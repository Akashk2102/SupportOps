import uuid
from datetime import datetime, timezone
from typing import Any
from sqlalchemy import DateTime, Enum, Float, ForeignKey, JSON, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.enums import SuggestionStatus


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class TicketAISuggestion(Base):
    __tablename__ = "ticket_ai_suggestions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    ticket_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tickets.id", ondelete="CASCADE"), nullable=False, index=True
    )

    predicted_category: Mapped[str] = mapped_column(String(100), nullable=False)
    predicted_priority: Mapped[str] = mapped_column(String(32), nullable=False)
    confidence_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    suggested_response: Mapped[str] = mapped_column(Text, nullable=False)
    suggested_routing: Mapped[str] = mapped_column(String(100), nullable=False)
    retrieved_sources: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)

    status: Mapped[SuggestionStatus] = mapped_column(
        Enum(SuggestionStatus, name="suggestion_status_enum"),
        default=SuggestionStatus.PENDING_APPROVAL,
        nullable=False,
        index=True,
    )
    edited_response: Mapped[str | None] = mapped_column(Text, nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    reviewed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    model_name: Mapped[str] = mapped_column(String(100), default="mock", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    # Relationships
    ticket = relationship("Ticket", back_populates="ai_suggestions")
    reviewed_by = relationship("User", foreign_keys=[reviewed_by_id])
