import uuid
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import AIProcessingStatus, TicketPriority, TicketStatus
from app.schemas.message import MessageOut
from app.schemas.user import UserOut


class CategoryCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    default_routing_team: str = Field(default="General Support", min_length=2, max_length=100)


class CategoryUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    default_routing_team: str | None = Field(default=None, min_length=2, max_length=100)
    is_active: bool | None = None


class CategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str | None = None
    default_routing_team: str
    is_active: bool
    created_at: datetime


class TicketCreate(BaseModel):
    title: str = Field(..., min_length=3, max_length=255)
    description: str = Field(..., min_length=10, max_length=10000)
    category_id: uuid.UUID | None = None
    priority: TicketPriority | None = None


class TicketUpdate(BaseModel):
    status: TicketStatus | None = None
    priority: TicketPriority | None = None
    category_id: uuid.UUID | None = None


class TicketAssign(BaseModel):
    agent_id: uuid.UUID | None = None


class TicketOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    ticket_number: str
    title: str
    description: str
    status: TicketStatus
    priority: TicketPriority
    ai_processing_status: AIProcessingStatus
    customer_id: uuid.UUID
    assigned_agent_id: uuid.UUID | None = None
    category_id: uuid.UUID | None = None
    customer: UserOut | None = None
    assigned_agent: UserOut | None = None
    category: CategoryOut | None = None
    created_at: datetime
    updated_at: datetime


class TicketDetailOut(TicketOut):
    messages: list[MessageOut] = []


class TicketListResponse(BaseModel):
    items: list[TicketOut]
    total: int
    page: int
    page_size: int
