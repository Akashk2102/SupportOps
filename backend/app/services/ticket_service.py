import uuid
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import (
    BadRequestException,
    ForbiddenException,
    NotFoundException,
)
from app.models.category import Category
from app.models.enums import AIProcessingStatus, TicketPriority, TicketStatus, UserRole
from app.models.message import TicketMessage
from app.models.ticket import Ticket
from app.models.user import User
from app.schemas.message import MessageCreate, MessageOut
from app.schemas.ticket import TicketCreate, TicketUpdate
from app.services.audit_service import record_audit_log


async def _generate_ticket_number(db: AsyncSession) -> str:
    """Generate a unique sequential human-readable ticket identifier (e.g. SUP-1001)."""
    count_result = await db.execute(select(func.count(Ticket.id)))
    next_num = (count_result.scalar_one() or 0) + 1001

    while True:
        candidate = f"SUP-{next_num}"
        exists = await db.execute(select(Ticket.id).where(Ticket.ticket_number == candidate))
        if exists.scalar_one_or_none() is None:
            return candidate
        next_num += 1


def serialize_message(msg: TicketMessage) -> MessageOut:
    """Convert TicketMessage ORM object to MessageOut with sender metadata."""
    return MessageOut(
        id=msg.id,
        ticket_id=msg.ticket_id,
        sender_id=msg.sender_id,
        sender_name=msg.sender.full_name if msg.sender else None,
        sender_role=msg.sender.role.value if msg.sender else None,
        body=msg.body,
        is_internal=msg.is_internal,
        is_ai_generated=msg.is_ai_generated,
        approved_by_id=msg.approved_by_id,
        created_at=msg.created_at,
    )


async def create_ticket(
    db: AsyncSession,
    current_user: User,
    payload: TicketCreate,
    ip_address: str | None = None,
) -> Ticket:
    """Persist a new support ticket and record its creation audit log."""
    if payload.category_id is not None:
        cat_res = await db.execute(
            select(Category).where(Category.id == payload.category_id, Category.is_active.is_(True))
        )
        if cat_res.scalar_one_or_none() is None:
            raise NotFoundException(
                message="Selected category does not exist or is inactive",
                code="CATEGORY_NOT_FOUND",
            )

    ticket_number = await _generate_ticket_number(db)
    ticket = Ticket(
        ticket_number=ticket_number,
        title=payload.title.strip(),
        description=payload.description.strip(),
        status=TicketStatus.OPEN,
        priority=payload.priority or TicketPriority.MEDIUM,
        ai_processing_status=AIProcessingStatus.PENDING,
        customer_id=current_user.id,
        category_id=payload.category_id,
    )
    db.add(ticket)
    await db.flush()

    await record_audit_log(
        db,
        action="TICKET_CREATED",
        user_id=current_user.id,
        ticket_id=ticket.id,
        new_state={
            "ticket_number": ticket.ticket_number,
            "status": ticket.status.value,
            "priority": ticket.priority.value,
        },
        ip_address=ip_address,
    )
    await db.commit()

    return await get_ticket_for_user(db, ticket.id, current_user, include_messages=False)


async def get_ticket_for_user(
    db: AsyncSession,
    ticket_id: uuid.UUID,
    current_user: User,
    include_messages: bool = True,
) -> Ticket:
    """Fetch a ticket and enforce ownership and internal-note visibility rules."""
    options = [
        selectinload(Ticket.customer),
        selectinload(Ticket.assigned_agent),
        selectinload(Ticket.category),
    ]
    if include_messages:
        options.append(selectinload(Ticket.messages).selectinload(TicketMessage.sender))

    result = await db.execute(select(Ticket).options(*options).where(Ticket.id == ticket_id))
    ticket = result.scalar_one_or_none()

    if ticket is None:
        raise NotFoundException(message="Ticket not found", code="TICKET_NOT_FOUND")

    if current_user.role == UserRole.CUSTOMER and ticket.customer_id != current_user.id:
        raise ForbiddenException(
            message="You do not have permission to access this ticket",
            code="TICKET_ACCESS_DENIED",
        )

    return ticket


async def list_tickets_for_user(
    db: AsyncSession,
    current_user: User,
    page: int = 1,
    page_size: int = 20,
    status_filter: TicketStatus | None = None,
    priority_filter: TicketPriority | None = None,
    category_id: uuid.UUID | None = None,
    assigned_agent_id: uuid.UUID | None = None,
    assigned_to_me: bool = False,
    unassigned_only: bool = False,
    q: str | None = None,
) -> tuple[list[Ticket], int]:
    """Return paginated, filtered, and searched tickets visible to the current user."""
    base_query = select(Ticket).options(
        selectinload(Ticket.customer),
        selectinload(Ticket.assigned_agent),
        selectinload(Ticket.category),
    )
    count_query = select(func.count(Ticket.id))

    conditions = []
    if current_user.role == UserRole.CUSTOMER:
        conditions.append(Ticket.customer_id == current_user.id)

    if status_filter is not None:
        conditions.append(Ticket.status == status_filter)
    if priority_filter is not None:
        conditions.append(Ticket.priority == priority_filter)
    if category_id is not None:
        conditions.append(Ticket.category_id == category_id)
    if assigned_to_me:
        conditions.append(Ticket.assigned_agent_id == current_user.id)
    elif unassigned_only:
        conditions.append(Ticket.assigned_agent_id.is_(None))
    elif assigned_agent_id is not None:
        conditions.append(Ticket.assigned_agent_id == assigned_agent_id)

    if q and q.strip():
        pattern = f"%{q.strip()}%"
        conditions.append(
            or_(
                Ticket.ticket_number.ilike(pattern),
                Ticket.title.ilike(pattern),
                Ticket.description.ilike(pattern),
            )
        )

    for cond in conditions:
        base_query = base_query.where(cond)
        count_query = count_query.where(cond)

    total = (await db.execute(count_query)).scalar_one() or 0
    offset = (page - 1) * page_size
    items_result = await db.execute(
        base_query.order_by(Ticket.created_at.desc()).offset(offset).limit(page_size)
    )
    return list(items_result.scalars().all()), total


async def update_ticket(
    db: AsyncSession,
    ticket_id: uuid.UUID,
    current_user: User,
    payload: TicketUpdate,
    ip_address: str | None = None,
) -> Ticket:
    """Update ticket status, priority, or category (Agent/Admin only)."""
    ticket = await get_ticket_for_user(db, ticket_id, current_user, include_messages=False)

    old_state = {
        "status": ticket.status.value,
        "priority": ticket.priority.value,
        "category_id": str(ticket.category_id) if ticket.category_id else None,
    }

    if payload.category_id is not None:
        cat_res = await db.execute(
            select(Category).where(Category.id == payload.category_id, Category.is_active.is_(True))
        )
        if cat_res.scalar_one_or_none() is None:
            raise NotFoundException(
                message="Selected category does not exist or is inactive",
                code="CATEGORY_NOT_FOUND",
            )
        ticket.category_id = payload.category_id

    if payload.status is not None:
        ticket.status = payload.status
    if payload.priority is not None:
        ticket.priority = payload.priority

    new_state = {
        "status": ticket.status.value,
        "priority": ticket.priority.value,
        "category_id": str(ticket.category_id) if ticket.category_id else None,
    }

    await record_audit_log(
        db,
        action="TICKET_UPDATED",
        user_id=current_user.id,
        ticket_id=ticket.id,
        old_state=old_state,
        new_state=new_state,
        ip_address=ip_address,
    )
    await db.commit()
    return await get_ticket_for_user(db, ticket.id, current_user, include_messages=False)


async def assign_ticket(
    db: AsyncSession,
    ticket_id: uuid.UUID,
    current_user: User,
    agent_id: uuid.UUID | None,
    ip_address: str | None = None,
) -> Ticket:
    """Assign or unassign a ticket to an active support agent or admin."""
    ticket = await get_ticket_for_user(db, ticket_id, current_user, include_messages=False)
    old_agent_id = str(ticket.assigned_agent_id) if ticket.assigned_agent_id else None
    old_status = ticket.status.value

    if agent_id is not None:
        agent_res = await db.execute(select(User).where(User.id == agent_id))
        assignee = agent_res.scalar_one_or_none()
        if assignee is None:
            raise NotFoundException(message="Target agent not found", code="AGENT_NOT_FOUND")
        if not assignee.is_active:
            raise BadRequestException(message="Target agent is inactive", code="AGENT_INACTIVE")
        if assignee.role not in (UserRole.AGENT, UserRole.ADMIN):
            raise BadRequestException(
                message="Tickets can only be assigned to AGENT or ADMIN users",
                code="INVALID_ASSIGNEE_ROLE",
            )
        ticket.assigned_agent_id = assignee.id
        if ticket.status == TicketStatus.OPEN:
            ticket.status = TicketStatus.IN_PROGRESS
    else:
        ticket.assigned_agent_id = None

    await record_audit_log(
        db,
        action="TICKET_ASSIGNED",
        user_id=current_user.id,
        ticket_id=ticket.id,
        old_state={"assigned_agent_id": old_agent_id, "status": old_status},
        new_state={
            "assigned_agent_id": str(ticket.assigned_agent_id) if ticket.assigned_agent_id else None,
            "status": ticket.status.value,
        },
        ip_address=ip_address,
    )
    await db.commit()
    return await get_ticket_for_user(db, ticket.id, current_user, include_messages=False)


async def add_ticket_message(
    db: AsyncSession,
    ticket_id: uuid.UUID,
    current_user: User,
    payload: MessageCreate,
    ip_address: str | None = None,
) -> TicketMessage:
    """Append a reply or internal note to an existing ticket."""
    ticket = await get_ticket_for_user(db, ticket_id, current_user, include_messages=False)

    if ticket.status == TicketStatus.CLOSED:
        raise BadRequestException(
            message="Cannot post messages to a closed ticket",
            code="TICKET_CLOSED",
        )

    if payload.is_internal and current_user.role == UserRole.CUSTOMER:
        raise ForbiddenException(
            message="Customers cannot post internal notes",
            code="INTERNAL_NOTE_FORBIDDEN",
        )

    message = TicketMessage(
        ticket_id=ticket.id,
        sender_id=current_user.id,
        body=payload.body.strip(),
        is_internal=payload.is_internal,
        is_ai_generated=False,
    )
    db.add(message)

    # Automatic lifecycle transition on human replies
    old_status = ticket.status.value
    if current_user.role == UserRole.CUSTOMER and ticket.status in (
        TicketStatus.WAITING_CUSTOMER,
        TicketStatus.RESOLVED,
    ):
        ticket.status = (
            TicketStatus.IN_PROGRESS if ticket.assigned_agent_id else TicketStatus.OPEN
        )
    elif current_user.role in (UserRole.AGENT, UserRole.ADMIN) and not payload.is_internal:
        if ticket.status == TicketStatus.OPEN:
            ticket.status = TicketStatus.WAITING_CUSTOMER

    await db.flush()
    await record_audit_log(
        db,
        action="TICKET_MESSAGE_ADDED",
        user_id=current_user.id,
        ticket_id=ticket.id,
        old_state={"status": old_status},
        new_state={
            "status": ticket.status.value,
            "message_id": str(message.id),
            "is_internal": message.is_internal,
        },
        ip_address=ip_address,
    )
    await db.commit()

    # Reload with sender relationship for serialization
    refreshed = await db.execute(
        select(TicketMessage)
        .options(selectinload(TicketMessage.sender))
        .where(TicketMessage.id == message.id)
    )
    return refreshed.scalar_one()
