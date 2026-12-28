"""Read access to active appointments used by scheduling and availability."""

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.appointments.enums import AppointmentStatus
from app.modules.appointments.models import Appointment

ACTIVE_STATUSES = (AppointmentStatus.BOOKED.value, AppointmentStatus.CONFIRMED.value)


@dataclass(frozen=True)
class AppointmentWindow:
    id: uuid.UUID
    customer_id: uuid.UUID
    service_id: uuid.UUID
    status: str
    starts_at: datetime
    ends_at: datetime
    blocked_start_at: datetime
    blocked_end_at: datetime


async def load_future_active_appointments(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    employee_id: uuid.UUID,
    now: datetime,
) -> list[AppointmentWindow]:
    stmt = (
        select(
            Appointment.id,
            Appointment.customer_id,
            Appointment.service_id,
            Appointment.status,
            Appointment.starts_at,
            Appointment.ends_at,
            Appointment.blocked_start_at,
            Appointment.blocked_end_at,
        )
        .where(
            Appointment.tenant_id == tenant_id,
            Appointment.employee_id == employee_id,
            Appointment.status.in_(ACTIVE_STATUSES),
            Appointment.starts_at >= now,
        )
        .order_by(Appointment.starts_at.asc(), Appointment.id.asc())
    )
    rows = (await session.execute(stmt)).all()
    return [
        AppointmentWindow(
            id=row.id,
            customer_id=row.customer_id,
            service_id=row.service_id,
            status=row.status,
            starts_at=row.starts_at,
            ends_at=row.ends_at,
            blocked_start_at=row.blocked_start_at,
            blocked_end_at=row.blocked_end_at,
        )
        for row in rows
    ]


async def load_busy_intervals(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    employee_id: uuid.UUID,
    range_start: datetime,
    range_end: datetime,
    exclude_appointment_id: uuid.UUID | None = None,
) -> list[tuple[datetime, datetime]]:
    conditions = [
        Appointment.tenant_id == tenant_id,
        Appointment.employee_id == employee_id,
        Appointment.status.in_(ACTIVE_STATUSES),
        Appointment.blocked_start_at < range_end,
        Appointment.blocked_end_at > range_start,
    ]
    if exclude_appointment_id is not None:
        conditions.append(Appointment.id != exclude_appointment_id)
    stmt = (
        select(Appointment.blocked_start_at, Appointment.blocked_end_at)
        .where(*conditions)
        .order_by(Appointment.blocked_start_at.asc(), Appointment.id.asc())
    )
    rows = (await session.execute(stmt)).all()
    return [(row[0], row[1]) for row in rows]
