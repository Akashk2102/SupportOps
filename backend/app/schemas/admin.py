import uuid
from datetime import datetime
from typing import Any
from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import UserRole


class UserUpdateAdmin(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=150)
    role: UserRole | None = None
    team: str | None = Field(default=None, max_length=100)
    is_active: bool | None = None


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID | None = None
    ticket_id: uuid.UUID | None = None
    action: str
    old_state: dict[str, Any] | None = None
    new_state: dict[str, Any] | None = None
    ip_address: str | None = None
    created_at: datetime


class TicketAnalyticsOut(BaseModel):
    total_tickets: int
    unassigned_count: int
    by_status: dict[str, int]
    by_priority: dict[str, int]
    by_ai_status: dict[str, int]
    ai_suggestion_stats: dict[str, int]
