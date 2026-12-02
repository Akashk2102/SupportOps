import uuid
from datetime import datetime, timezone
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import (
    BadRequestException,
    ConflictException,
    NotFoundException,
)
from app.models.ai_suggestion import TicketAISuggestion
from app.models.enums import SuggestionStatus, TicketStatus
from app.models.message import TicketMessage
from app.models.ticket import Ticket
from app.models.user import User
from app.schemas.ai import SuggestionApproveRequest, SuggestionRejectRequest
from app.services.audit_service import record_audit_log


async def _get_pending_suggestion(
    db: AsyncSession,
    ticket_id: uuid.UUID,
    suggestion_id: uuid.UUID,
) -> TicketAISuggestion:
    res = await db.execute(
        select(TicketAISuggestion).where(
            TicketAISuggestion.id == suggestion_id,
            TicketAISuggestion.ticket_id == ticket_id,
        )
    )
    suggestion = res.scalar_one_or_none()
    if suggestion is None:
        raise NotFoundException(message="AI suggestion not found", code="SUGGESTION_NOT_FOUND")

    if suggestion.status != SuggestionStatus.PENDING_APPROVAL:
        raise ConflictException(
            message=f"Suggestion has already been reviewed ({suggestion.status.value})",
            code="SUGGESTION_ALREADY_REVIEWED",
        )
    return suggestion


async def approve_suggestion(
    db: AsyncSession,
    ticket_id: uuid.UUID,
    suggestion_id: uuid.UUID,
    reviewer: User,
    payload: SuggestionApproveRequest,
    ip_address: str | None = None,
) -> tuple[TicketAISuggestion, TicketMessage, Ticket]:
    """Approve (optionally editing) an AI draft and dispatch it to the customer."""
    ticket_res = await db.execute(select(Ticket).where(Ticket.id == ticket_id))
    ticket = ticket_res.scalar_one_or_none()
    if ticket is None:
        raise NotFoundException(message="Ticket not found", code="TICKET_NOT_FOUND")
    if ticket.status == TicketStatus.CLOSED:
        raise BadRequestException(
            message="Cannot send approved replies to a closed ticket",
            code="TICKET_CLOSED",
        )

    suggestion = await _get_pending_suggestion(db, ticket_id, suggestion_id)
    now = datetime.now(timezone.utc)

    edited_clean = payload.edited_response.strip() if payload.edited_response else None
    original_clean = suggestion.suggested_response.strip()

    if edited_clean and edited_clean != original_clean:
        final_body = edited_clean
        suggestion.status = SuggestionStatus.EDITED_AND_APPROVED
        suggestion.edited_response = edited_clean
        audit_action = "AI_SUGGESTION_EDITED_AND_APPROVED"
    else:
        final_body = original_clean
        suggestion.status = SuggestionStatus.APPROVED
        audit_action = "AI_SUGGESTION_APPROVED"

    suggestion.reviewed_by_id = reviewer.id
    suggestion.reviewed_at = now

    message = TicketMessage(
        ticket_id=ticket.id,
        sender_id=reviewer.id,
        body=final_body,
        is_internal=False,
        is_ai_generated=True,
        approved_by_id=reviewer.id,
    )
    db.add(message)

    old_ticket_status = ticket.status.value
    if ticket.assigned_agent_id is None:
        ticket.assigned_agent_id = reviewer.id
    ticket.status = payload.new_status or TicketStatus.WAITING_CUSTOMER

    await db.flush()
    await record_audit_log(
        db,
        action=audit_action,
        user_id=reviewer.id,
        ticket_id=ticket.id,
        old_state={"ticket_status": old_ticket_status, "suggestion_status": "PENDING_APPROVAL"},
        new_state={
            "ticket_status": ticket.status.value,
            "suggestion_id": str(suggestion.id),
            "suggestion_status": suggestion.status.value,
            "message_id": str(message.id),
        },
        ip_address=ip_address,
    )
    await db.commit()

    await db.refresh(suggestion)
    refreshed_msg = (
        await db.execute(
            select(TicketMessage)
            .options(selectinload(TicketMessage.sender))
            .where(TicketMessage.id == message.id)
        )
    ).scalar_one()
    await db.refresh(ticket)
    return suggestion, refreshed_msg, ticket


async def reject_suggestion(
    db: AsyncSession,
    ticket_id: uuid.UUID,
    suggestion_id: uuid.UUID,
    reviewer: User,
    payload: SuggestionRejectRequest,
    ip_address: str | None = None,
) -> TicketAISuggestion:
    """Reject an AI draft without sending any customer-facing message."""
    ticket_res = await db.execute(select(Ticket).where(Ticket.id == ticket_id))
    if ticket_res.scalar_one_or_none() is None:
        raise NotFoundException(message="Ticket not found", code="TICKET_NOT_FOUND")

    suggestion = await _get_pending_suggestion(db, ticket_id, suggestion_id)
    suggestion.status = SuggestionStatus.REJECTED
    suggestion.rejection_reason = payload.rejection_reason.strip() if payload.rejection_reason else None
    suggestion.reviewed_by_id = reviewer.id
    suggestion.reviewed_at = datetime.now(timezone.utc)

    await record_audit_log(
        db,
        action="AI_SUGGESTION_REJECTED",
        user_id=reviewer.id,
        ticket_id=ticket_id,
        old_state={"suggestion_status": "PENDING_APPROVAL"},
        new_state={
            "suggestion_id": str(suggestion.id),
            "suggestion_status": SuggestionStatus.REJECTED.value,
            "rejection_reason": suggestion.rejection_reason,
        },
        ip_address=ip_address,
    )
    await db.commit()
    await db.refresh(suggestion)
    return suggestion
