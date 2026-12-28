import uuid
from datetime import datetime
from typing import Any

from app.core.schemas import ReadModel


class AuditLogRead(ReadModel):
    id: uuid.UUID
    actor_user_id: uuid.UUID | None
    action: str
    entity_type: str
    entity_id: uuid.UUID | None
    summary: str
    changes: dict[str, Any] | None
    request_id: str | None
    created_at: datetime
