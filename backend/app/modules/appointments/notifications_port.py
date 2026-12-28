"""Port for appointment notification scheduling.

Notifications are implemented in iteration 5. Services call this port inside
the appointment transaction; the no-op implementation keeps iteration 4
self-contained and documents the integration seam.
"""

import uuid
from typing import Any, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.appointments.models import Appointment


class NotificationPort(Protocol):
    async def on_appointment_created(
        self,
        session: AsyncSession,
        *,
        appointment: Appointment,
        actor_user_id: uuid.UUID,
    ) -> None: ...

    async def on_appointment_updated(
        self,
        session: AsyncSession,
        *,
        appointment: Appointment,
        actor_user_id: uuid.UUID,
        rescheduled: bool,
        changes: dict[str, Any],
    ) -> None: ...

    async def on_appointment_status_changed(
        self,
        session: AsyncSession,
        *,
        appointment: Appointment,
        actor_user_id: uuid.UUID,
        from_status: str,
        to_status: str,
        comment: str | None,
    ) -> None: ...


class NoopNotificationPort:
    async def on_appointment_created(
        self,
        session: AsyncSession,
        *,
        appointment: Appointment,
        actor_user_id: uuid.UUID,
    ) -> None:
        return None

    async def on_appointment_updated(
        self,
        session: AsyncSession,
        *,
        appointment: Appointment,
        actor_user_id: uuid.UUID,
        rescheduled: bool,
        changes: dict[str, Any],
    ) -> None:
        return None

    async def on_appointment_status_changed(
        self,
        session: AsyncSession,
        *,
        appointment: Appointment,
        actor_user_id: uuid.UUID,
        from_status: str,
        to_status: str,
        comment: str | None,
    ) -> None:
        return None


notification_port: NotificationPort = NoopNotificationPort()
