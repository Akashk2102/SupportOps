import uuid
from typing import Any
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog


async def record_audit_log(
    db: AsyncSession,
    action: str,
    user_id: uuid.UUID | None = None,
    ticket_id: uuid.UUID | None = None,
    old_state: dict[str, Any] | None = None,
    new_state: dict[str, Any] | None = None,
    ip_address: str | None = None,
) -> AuditLog:
    """Persist an immutable audit log entry inside the active transaction."""
    entry = AuditLog(
        user_id=user_id,
        ticket_id=ticket_id,
        action=action,
        old_state=old_state,
        new_state=new_state,
        ip_address=ip_address,
    )
    db.add(entry)
    return entry
