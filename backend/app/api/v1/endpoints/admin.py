import uuid
from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_roles
from app.core.database import get_db
from app.core.exceptions import ConflictException, NotFoundException
from app.core.security import get_password_hash
from app.models.ai_suggestion import TicketAISuggestion
from app.models.audit_log import AuditLog
from app.models.enums import UserRole
from app.models.ticket import Ticket
from app.models.user import User
from app.schemas.admin import AuditLogOut, TicketAnalyticsOut, UserUpdateAdmin
from app.schemas.user import UserCreateAdmin, UserOut
from app.services.audit_service import record_audit_log
from app.workers.queue import get_queue_stats

router = APIRouter()


@router.get("/users", response_model=list[UserOut])
async def list_users(
    role: UserRole | None = Query(default=None),
    current_user: User = Depends(require_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """List users (optionally filtered by role) for agent and account administration."""
    query = select(User).order_by(User.created_at.desc())
    if role is not None:
        query = query.where(User.role == role)
    result = await db.execute(query)
    return list(result.scalars().all())


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def create_staff_user(
    payload: UserCreateAdmin,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Provision a new support agent or administrator account (Admin only)."""
    normalized_email = payload.email.strip().lower()
    existing = await db.execute(select(User).where(User.email == normalized_email))
    if existing.scalar_one_or_none() is not None:
        raise ConflictException(
            message="An account with this email already exists",
            code="EMAIL_ALREADY_REGISTERED",
        )

    user = User(
        email=normalized_email,
        hashed_password=get_password_hash(payload.password),
        full_name=payload.full_name.strip(),
        role=payload.role,
        team=payload.team.strip() if payload.team else None,
        is_active=True,
    )
    db.add(user)
    await db.flush()

    await record_audit_log(
        db,
        action="ADMIN_USER_CREATED",
        user_id=current_user.id,
        new_state={"target_user_id": str(user.id), "email": user.email, "role": user.role.value},
        ip_address=request.client.host if request.client else None,
    )
    await db.commit()
    await db.refresh(user)
    return user


@router.patch("/users/{user_id}", response_model=UserOut)
async def update_user(
    user_id: uuid.UUID,
    payload: UserUpdateAdmin,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Update a user's role, team, name, or active status (Admin only)."""
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None:
        raise NotFoundException(message="User not found", code="USER_NOT_FOUND")

    old_state = {
        "role": user.role.value,
        "team": user.team,
        "is_active": user.is_active,
    }

    if payload.full_name is not None:
        user.full_name = payload.full_name.strip()
    if payload.role is not None:
        user.role = payload.role
    if payload.team is not None:
        user.team = payload.team.strip() or None
    if payload.is_active is not None:
        user.is_active = payload.is_active

    await record_audit_log(
        db,
        action="ADMIN_USER_UPDATED",
        user_id=current_user.id,
        old_state=old_state,
        new_state={
            "target_user_id": str(user.id),
            "role": user.role.value,
            "team": user.team,
            "is_active": user.is_active,
        },
        ip_address=request.client.host if request.client else None,
    )
    await db.commit()
    await db.refresh(user)
    return user


@router.get("/analytics", response_model=TicketAnalyticsOut)
async def get_analytics(
    current_user: User = Depends(require_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Aggregate ticket volume, status, priority, and AI processing metrics (Admin only)."""
    total_tickets = (await db.execute(select(func.count(Ticket.id)))).scalar_one() or 0
    unassigned_count = (
        await db.execute(select(func.count(Ticket.id)).where(Ticket.assigned_agent_id.is_(None)))
    ).scalar_one() or 0

    status_rows = (
        await db.execute(select(Ticket.status, func.count(Ticket.id)).group_by(Ticket.status))
    ).all()
    priority_rows = (
        await db.execute(select(Ticket.priority, func.count(Ticket.id)).group_by(Ticket.priority))
    ).all()
    ai_status_rows = (
        await db.execute(
            select(Ticket.ai_processing_status, func.count(Ticket.id)).group_by(
                Ticket.ai_processing_status
            )
        )
    ).all()
    suggestion_rows = (
        await db.execute(
            select(TicketAISuggestion.status, func.count(TicketAISuggestion.id)).group_by(
                TicketAISuggestion.status
            )
        )
    ).all()

    return TicketAnalyticsOut(
        total_tickets=total_tickets,
        unassigned_count=unassigned_count,
        by_status={row[0].value: row[1] for row in status_rows},
        by_priority={row[0].value: row[1] for row in priority_rows},
        by_ai_status={row[0].value: row[1] for row in ai_status_rows},
        ai_suggestion_stats={row[0].value: row[1] for row in suggestion_rows},
    )


@router.get("/audit-logs", response_model=list[AuditLogOut])
async def list_audit_logs(
    ticket_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    current_user: User = Depends(require_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Inspect immutable system and ticket audit logs (Admin only)."""
    query = select(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit)
    if ticket_id is not None:
        query = query.where(AuditLog.ticket_id == ticket_id)
    result = await db.execute(query)
    return list(result.scalars().all())


@router.get("/ai-queue")
async def get_ai_queue_monitoring(
    current_user: User = Depends(require_roles(UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Monitor Redis AI job queue, retries, Dead Letter Queue, and ticket AI states."""
    queue_stats = await get_queue_stats()
    ai_status_rows = (
        await db.execute(
            select(Ticket.ai_processing_status, func.count(Ticket.id)).group_by(
                Ticket.ai_processing_status
            )
        )
    ).all()
    return {
        "queue": queue_stats,
        "tickets_by_ai_status": {row[0].value: row[1] for row in ai_status_rows},
    }
