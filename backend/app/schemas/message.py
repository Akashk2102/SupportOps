import uuid
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field


class MessageCreate(BaseModel):
    body: str = Field(..., min_length=1, max_length=10000)
    is_internal: bool = False


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    ticket_id: uuid.UUID
    sender_id: uuid.UUID
    sender_name: str | None = None
    sender_role: str | None = None
    body: str
    is_internal: bool
    is_ai_generated: bool
    approved_by_id: uuid.UUID | None = None
    created_at: datetime
