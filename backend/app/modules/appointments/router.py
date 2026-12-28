import uuid
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthContext, get_db, require_staff
from app.core.schemas import Page
from app.modules.appointments import service
from app.modules.appointments.enums import AppointmentStatus
from app.modules.appointments.schemas import (
    AppointmentCancelRequest,
    AppointmentCreate,
    AppointmentEventRead,
    AppointmentNoShowRequest,
    AppointmentRead,
    AppointmentUpdate,
)
from app.modules.iam.enums import Role

router = APIRouter(prefix="/appointments", tags=["appointments"])


def _is_admin(ctx: AuthContext) -> bool:
    return ctx.membership.role == Role.ADMIN.value


@router.get("", response_model=Page[AppointmentRead])
async def list_appointments(
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    employee_id: uuid.UUID | None = Query(default=None),
    customer_id: uuid.UUID | None = Query(default=None),
    service_id: uuid.UUID | None = Query(default=None),
    status_filter: list[AppointmentStatus] | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None, max_length=100),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    sort: Literal["starts_at", "-starts_at"] = Query(default="starts_at"),
    ctx: AuthContext = Depends(require_staff),
    session: AsyncSession = Depends(get_db),
) -> Page[AppointmentRead]:
    items, total = await service.list_appointments(
        session,
        tenant=ctx.tenant,
        is_admin=_is_admin(ctx),
        actor_employee_id=ctx.membership.employee_id,
        date_from=date_from,
        date_to=date_to,
        employee_id=employee_id,
        customer_id=customer_id,
        service_id=service_id,
        statuses=status_filter,
        q=q,
        page=page,
        page_size=page_size,
        sort=sort,
    )
    return Page(items=items, total=total, page=page, page_size=page_size)


@router.post("", response_model=AppointmentRead, status_code=status.HTTP_201_CREATED)
async def create_appointment(
    payload: AppointmentCreate,
    ctx: AuthContext = Depends(require_staff),
    session: AsyncSession = Depends(get_db),
) -> AppointmentRead:
    return await service.create_appointment(
        session,
        tenant=ctx.tenant,
        actor_user_id=ctx.user_id,
        is_admin=_is_admin(ctx),
        actor_employee_id=ctx.membership.employee_id,
        data=payload,
        request_id=ctx.request_id,
        ip_address=ctx.ip_address,
    )


@router.get("/{appointment_id}", response_model=AppointmentRead)
async def get_appointment(
    appointment_id: uuid.UUID,
    ctx: AuthContext = Depends(require_staff),
    session: AsyncSession = Depends(get_db),
) -> AppointmentRead:
    return await service.get_appointment_detail(
        session,
        tenant_id=ctx.tenant_id,
        appointment_id=appointment_id,
        is_admin=_is_admin(ctx),
        actor_employee_id=ctx.membership.employee_id,
    )


@router.patch("/{appointment_id}", response_model=AppointmentRead)
async def update_appointment(
    appointment_id: uuid.UUID,
    payload: AppointmentUpdate,
    ctx: AuthContext = Depends(require_staff),
    session: AsyncSession = Depends(get_db),
) -> AppointmentRead:
    return await service.update_appointment(
        session,
        tenant=ctx.tenant,
        appointment_id=appointment_id,
        actor_user_id=ctx.user_id,
        is_admin=_is_admin(ctx),
        actor_employee_id=ctx.membership.employee_id,
        data=payload,
        request_id=ctx.request_id,
        ip_address=ctx.ip_address,
    )


@router.post("/{appointment_id}/confirm", response_model=AppointmentRead)
async def confirm_appointment(
    appointment_id: uuid.UUID,
    ctx: AuthContext = Depends(require_staff),
    session: AsyncSession = Depends(get_db),
) -> AppointmentRead:
    return await service.confirm_appointment(
        session,
        tenant=ctx.tenant,
        appointment_id=appointment_id,
        actor_user_id=ctx.user_id,
        is_admin=_is_admin(ctx),
        actor_employee_id=ctx.membership.employee_id,
        request_id=ctx.request_id,
        ip_address=ctx.ip_address,
    )


@router.post("/{appointment_id}/cancel", response_model=AppointmentRead)
async def cancel_appointment(
    appointment_id: uuid.UUID,
    payload: AppointmentCancelRequest | None = None,
    ctx: AuthContext = Depends(require_staff),
    session: AsyncSession = Depends(get_db),
) -> AppointmentRead:
    return await service.cancel_appointment(
        session,
        tenant=ctx.tenant,
        appointment_id=appointment_id,
        actor_user_id=ctx.user_id,
        is_admin=_is_admin(ctx),
        actor_employee_id=ctx.membership.employee_id,
        data=payload or AppointmentCancelRequest(),
        request_id=ctx.request_id,
        ip_address=ctx.ip_address,
    )


@router.post("/{appointment_id}/complete", response_model=AppointmentRead)
async def complete_appointment(
    appointment_id: uuid.UUID,
    ctx: AuthContext = Depends(require_staff),
    session: AsyncSession = Depends(get_db),
) -> AppointmentRead:
    return await service.complete_appointment(
        session,
        tenant=ctx.tenant,
        appointment_id=appointment_id,
        actor_user_id=ctx.user_id,
        is_admin=_is_admin(ctx),
        actor_employee_id=ctx.membership.employee_id,
        request_id=ctx.request_id,
        ip_address=ctx.ip_address,
    )


@router.post("/{appointment_id}/no-show", response_model=AppointmentRead)
async def no_show_appointment(
    appointment_id: uuid.UUID,
    payload: AppointmentNoShowRequest | None = None,
    ctx: AuthContext = Depends(require_staff),
    session: AsyncSession = Depends(get_db),
) -> AppointmentRead:
    return await service.no_show_appointment(
        session,
        tenant=ctx.tenant,
        appointment_id=appointment_id,
        actor_user_id=ctx.user_id,
        is_admin=_is_admin(ctx),
        actor_employee_id=ctx.membership.employee_id,
        data=payload or AppointmentNoShowRequest(),
        request_id=ctx.request_id,
        ip_address=ctx.ip_address,
    )


@router.get("/{appointment_id}/events", response_model=list[AppointmentEventRead])
async def list_appointment_events(
    appointment_id: uuid.UUID,
    ctx: AuthContext = Depends(require_staff),
    session: AsyncSession = Depends(get_db),
) -> list[AppointmentEventRead]:
    return await service.list_appointment_events(
        session,
        tenant_id=ctx.tenant_id,
        appointment_id=appointment_id,
        is_admin=_is_admin(ctx),
        actor_employee_id=ctx.membership.employee_id,
    )
