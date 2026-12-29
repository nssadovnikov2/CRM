"""Port for appointment notification scheduling.

The appointment service calls this port inside its transaction. The real
implementation lives in the notifications module and only writes rows to the
notifications queue; delivery happens asynchronously in ``python -m app.worker``.
"""

import uuid
from typing import Any, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.appointments.models import Appointment
from app.modules.notifications.port import AppointmentNotificationPort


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


notification_port: NotificationPort = AppointmentNotificationPort()
