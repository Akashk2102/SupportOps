import uuid
from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_roles
from app.core.database import get_db
from app.models.ai_suggestion import TicketAISuggestion
from app.models.enums import AIProcessingStatus, TicketPriority, TicketStatus, UserRole
from app.models.user import User
from app.schemas.ai import (
    AISuggestionOut,
    SuggestionApprovalResponse,
    SuggestionApproveRequest,
    SuggestionRejectRequest,
)
from app.schemas.message import MessageCreate, MessageOut
from app.schemas.ticket import (
    TicketAssign,
    TicketCreate,
    TicketDetailOut,
    TicketListResponse,
    TicketOut,
    TicketUpdate,
)
from app.schemas.user import UserOut
from app.services import approval_service, ticket_service
from app.services.audit_service import record_audit_log
from app.workers.queue import enqueue_ticket_processing
from app.workers.tasks import process_ticket_job

router = APIRouter()


@router.post("", response_model=TicketOut, status_code=status.HTTP_201_CREATED)
async def create_ticket(
    payload: TicketCreate,
    request: Request,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Submit a new customer support ticket and enqueue background AI analysis."""
    ip_address = request.client.host if request.client else None
    ticket = await ticket_service.create_ticket(db, current_user, payload, ip_address)

    enqueued = await enqueue_ticket_processing(ticket.id)
    if not enqueued:
        background_tasks.add_task(process_ticket_job, ticket.id)

    return ticket


@router.get("", response_model=TicketListResponse)
async def list_tickets(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status_filter: TicketStatus | None = Query(default=None, alias="status"),
    priority_filter: TicketPriority | None = Query(default=None, alias="priority"),
    category_id: uuid.UUID | None = Query(default=None),
    assigned_agent_id: uuid.UUID | None = Query(default=None),
    assigned_to_me: bool = Query(default=False),
    unassigned_only: bool = Query(default=False),
    q: str | None = Query(default=None, max_length=200),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List, filter, and search support tickets. Customers only see their own tickets."""
    items, total = await ticket_service.list_tickets_for_user(
        db,
        current_user,
        page=page,
        page_size=page_size,
        status_filter=status_filter,
        priority_filter=priority_filter,
        category_id=category_id,
        assigned_agent_id=assigned_agent_id,
        assigned_to_me=assigned_to_me,
        unassigned_only=unassigned_only,
        q=q,
    )
    return TicketListResponse(items=items, total=total, page=page, page_size=page_size)


@router.get("/agents", response_model=list[UserOut])
async def list_available_agents(
    current_user: User = Depends(require_roles(UserRole.AGENT, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """List active support agents and admins available for ticket assignment."""
    result = await db.execute(
        select(User)
        .where(User.is_active.is_(True), User.role.in_([UserRole.AGENT, UserRole.ADMIN]))
        .order_by(User.full_name.asc())
    )
    return list(result.scalars().all())


@router.get("/{ticket_id}", response_model=TicketDetailOut)
async def get_ticket_detail(
    ticket_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Fetch ticket details and conversation history (hiding internal notes from customers)."""
    ticket = await ticket_service.get_ticket_for_user(db, ticket_id, current_user, include_messages=True)
    visible_messages = [
        ticket_service.serialize_message(m)
        for m in ticket.messages
        if not (m.is_internal and current_user.role == UserRole.CUSTOMER)
    ]
    base = TicketOut.model_validate(ticket).model_dump()
    return TicketDetailOut(**base, messages=visible_messages)


@router.patch("/{ticket_id}", response_model=TicketOut)
async def update_ticket(
    ticket_id: uuid.UUID,
    payload: TicketUpdate,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.AGENT, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Update ticket status, priority, or category (Agent/Admin only)."""
    ip_address = request.client.host if request.client else None
    return await ticket_service.update_ticket(db, ticket_id, current_user, payload, ip_address)


@router.post("/{ticket_id}/assign", response_model=TicketOut)
async def assign_ticket(
    ticket_id: uuid.UUID,
    payload: TicketAssign,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.AGENT, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Assign or unassign a ticket to a support agent (Agent/Admin only)."""
    ip_address = request.client.host if request.client else None
    return await ticket_service.assign_ticket(db, ticket_id, current_user, payload.agent_id, ip_address)


@router.post("/{ticket_id}/reprocess-ai", response_model=TicketOut)
async def reprocess_ticket_ai(
    ticket_id: uuid.UUID,
    request: Request,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(require_roles(UserRole.AGENT, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Re-enqueue a ticket for background AI classification and draft generation."""
    ticket = await ticket_service.get_ticket_for_user(db, ticket_id, current_user, include_messages=False)
    old_ai_status = ticket.ai_processing_status.value
    ticket.ai_processing_status = AIProcessingStatus.PENDING
    await record_audit_log(
        db,
        action="AI_REPROCESS_REQUESTED",
        user_id=current_user.id,
        ticket_id=ticket.id,
        old_state={"ai_processing_status": old_ai_status},
        new_state={"ai_processing_status": AIProcessingStatus.PENDING.value},
        ip_address=request.client.host if request.client else None,
    )
    await db.commit()

    enqueued = await enqueue_ticket_processing(ticket.id)
    if not enqueued:
        background_tasks.add_task(process_ticket_job, ticket.id)

    return await ticket_service.get_ticket_for_user(db, ticket.id, current_user, include_messages=False)


@router.post("/{ticket_id}/messages", response_model=MessageOut, status_code=status.HTTP_201_CREATED)
async def post_ticket_message(
    ticket_id: uuid.UUID,
    payload: MessageCreate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Reply to an existing support ticket (or post an internal note if agent/admin)."""
    ip_address = request.client.host if request.client else None
    msg = await ticket_service.add_ticket_message(db, ticket_id, current_user, payload, ip_address)
    return ticket_service.serialize_message(msg)


@router.get("/{ticket_id}/suggestions", response_model=list[AISuggestionOut])
async def list_ticket_ai_suggestions(
    ticket_id: uuid.UUID,
    current_user: User = Depends(require_roles(UserRole.AGENT, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Retrieve AI classification, summary, KB sources, and draft responses (Agent/Admin only)."""
    await ticket_service.get_ticket_for_user(db, ticket_id, current_user, include_messages=False)
    result = await db.execute(
        select(TicketAISuggestion)
        .where(TicketAISuggestion.ticket_id == ticket_id)
        .order_by(TicketAISuggestion.created_at.desc())
    )
    return list(result.scalars().all())


@router.post(
    "/{ticket_id}/suggestions/{suggestion_id}/approve",
    response_model=SuggestionApprovalResponse,
)
async def approve_ai_suggestion(
    ticket_id: uuid.UUID,
    suggestion_id: uuid.UUID,
    payload: SuggestionApproveRequest,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.AGENT, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Approve (or edit and approve) an AI draft, sending it to the customer."""
    ip_address = request.client.host if request.client else None
    suggestion, msg, ticket = await approval_service.approve_suggestion(
        db, ticket_id, suggestion_id, current_user, payload, ip_address
    )
    return SuggestionApprovalResponse(
        suggestion=AISuggestionOut.model_validate(suggestion),
        dispatched_message=ticket_service.serialize_message(msg),
        ticket_status=ticket.status,
    )


@router.post(
    "/{ticket_id}/suggestions/{suggestion_id}/reject",
    response_model=AISuggestionOut,
)
async def reject_ai_suggestion(
    ticket_id: uuid.UUID,
    suggestion_id: uuid.UUID,
    payload: SuggestionRejectRequest,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.AGENT, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Reject an AI draft with optional feedback without messaging the customer."""
    ip_address = request.client.host if request.client else None
    return await approval_service.reject_suggestion(
        db, ticket_id, suggestion_id, current_user, payload, ip_address
    )
