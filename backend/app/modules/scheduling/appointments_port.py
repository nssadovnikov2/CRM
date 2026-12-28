"""Read access to active appointments used by scheduling.

The appointments table is introduced in iteration 4. Until then these helpers
detect its absence and return no intervals, so schedules and availability work
without a dependency on the appointments module. In iteration 4 the SQL here is
replaced with the Appointment model queries while keeping the same interface.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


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


async def appointments_table_exists(session: AsyncSession) -> bool:
    exists = await session.scalar(text("SELECT to_regclass('public.appointments') IS NOT NULL"))
    return bool(exists)


async def load_future_active_appointments(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    employee_id: uuid.UUID,
    now: datetime,
) -> list[AppointmentWindow]:
    if not await appointments_table_exists(session):
        return []
    stmt = text(
        """
        SELECT id, customer_id, service_id, status, starts_at, ends_at,
               blocked_start_at, blocked_end_at
        FROM appointments
        WHERE tenant_id = :tenant_id
          AND employee_id = :employee_id
          AND status IN ('BOOKED', 'CONFIRMED')
          AND starts_at >= :now
        ORDER BY starts_at ASC, id ASC
        """
    )
    rows = (
        await session.execute(stmt, {"tenant_id": tenant_id, "employee_id": employee_id, "now": now})
    ).mappings()
    return [
        AppointmentWindow(
            id=row["id"],
            customer_id=row["customer_id"],
            service_id=row["service_id"],
            status=row["status"],
            starts_at=row["starts_at"],
            ends_at=row["ends_at"],
            blocked_start_at=row["blocked_start_at"],
            blocked_end_at=row["blocked_end_at"],
        )
        for row in rows.all()
    ]


async def load_busy_intervals(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    employee_id: uuid.UUID,
    range_start: datetime,
    range_end: datetime,
) -> list[tuple[datetime, datetime]]:
    if not await appointments_table_exists(session):
        return []
    stmt = text(
        """
        SELECT blocked_start_at, blocked_end_at
        FROM appointments
        WHERE tenant_id = :tenant_id
          AND employee_id = :employee_id
          AND status IN ('BOOKED', 'CONFIRMED')
          AND blocked_start_at < :range_end
          AND blocked_end_at > :range_start
        ORDER BY blocked_start_at ASC
        """
    )
    rows = (
        await session.execute(
            stmt,
            {
                "tenant_id": tenant_id,
                "employee_id": employee_id,
                "range_start": range_start,
                "range_end": range_end,
            },
        )
    ).all()
    return [(row[0], row[1]) for row in rows]
