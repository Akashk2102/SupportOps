import logging
import uuid
from collections.abc import Awaitable, Callable
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import AsyncSessionLocal
from app.models.enums import AIProcessingStatus
from app.models.ticket import Ticket
from app.services.ai_service import analyze_ticket
from app.services.audit_service import record_audit_log

logger = logging.getLogger("supportops.worker.tasks")

AIProcessorFn = Callable[[AsyncSession, Ticket], Awaitable[None]]


async def _default_ai_processor(db: AsyncSession, ticket: Ticket) -> None:
    """Run the RAG + LLM triage pipeline and persist a quarantined AI suggestion."""
    await analyze_ticket(db, ticket)


async def process_ticket_job(
    ticket_id: uuid.UUID,
    session_factory=AsyncSessionLocal,
    ai_processor: AIProcessorFn | None = None,
) -> None:
    """Execute background AI analysis for a ticket with state tracking and audit logs."""
    processor = ai_processor or _default_ai_processor

    async with session_factory() as db:
        result = await db.execute(select(Ticket).where(Ticket.id == ticket_id))
        ticket = result.scalar_one_or_none()
        if ticket is None:
            logger.warning(f"Ticket {ticket_id} not found; skipping job")
            return

        ticket.ai_processing_status = AIProcessingStatus.PROCESSING
        await db.commit()

        try:
            await processor(db, ticket)
            ticket.ai_processing_status = AIProcessingStatus.COMPLETED
            await record_audit_log(
                db,
                action="AI_PROCESSING_COMPLETED",
                ticket_id=ticket.id,
                new_state={"ai_processing_status": ticket.ai_processing_status.value},
            )
            await db.commit()
        except Exception as exc:
            await db.rollback()
            # Re-fetch in clean transaction to persist FAILED state
            err_res = await db.execute(select(Ticket).where(Ticket.id == ticket_id))
            failed_ticket = err_res.scalar_one_or_none()
            if failed_ticket is not None:
                failed_ticket.ai_processing_status = AIProcessingStatus.FAILED
                await record_audit_log(
                    db,
                    action="AI_PROCESSING_FAILED",
                    ticket_id=failed_ticket.id,
                    new_state={"error": str(exc)[:500]},
                )
                await db.commit()
            raise
