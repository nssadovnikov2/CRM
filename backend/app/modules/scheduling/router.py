import uuid
from datetime import date

from fastapi import APIRouter, Depends, Path, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthContext, get_db, require_admin, require_staff
from app.core.errors import ForbiddenError
from app.modules.iam.enums import Role
from app.modules.scheduling import service
from app.modules.scheduling.schemas import (
    AvailabilityRead,
    EmployeeScheduleRead,
    ScheduleOverrideRead,
    ScheduleOverrideUpsert,
    TimeOffCreate,
    TimeOffRead,
    WeeklyRuleRead,
    WeeklyScheduleUpdate,
)

scheduling_router = APIRouter(prefix="/employees", tags=["scheduling"])
availability_router = APIRouter(prefix="/availability", tags=["availability"])


def _ensure_employee_scope(ctx: AuthContext, employee_id: uuid.UUID) -> None:
    if ctx.membership.role == Role.EMPLOYEE.value and ctx.membership.employee_id != employee_id:
        raise ForbiddenError("Сотрудник может просматривать только своё расписание")


@scheduling_router.get("/{employee_id}/schedule", response_model=EmployeeScheduleRead)
async def get_schedule(
    employee_id: uuid.UUID,
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    ctx: AuthContext = Depends(require_staff),
    session: AsyncSession = Depends(get_db),
) -> EmployeeScheduleRead:
    _ensure_employee_scope(ctx, employee_id)
    return await service.get_schedule(
        session,
        tenant_id=ctx.tenant_id,
        employee_id=employee_id,
        date_from=date_from,
        date_to=date_to,
    )


@scheduling_router.put("/{employee_id}/schedule/weekly", response_model=list[WeeklyRuleRead])
async def set_weekly_schedule(
    employee_id: uuid.UUID,
    payload: WeeklyScheduleUpdate,
    ctx: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> list[WeeklyRuleRead]:
    return await service.set_weekly_rules(
        session,
        tenant_id=ctx.tenant_id,
        tenant_timezone=ctx.tenant.timezone,
        actor_user_id=ctx.user_id,
        employee_id=employee_id,
        data=payload,
        request_id=ctx.request_id,
        ip_address=ctx.ip_address,
    )


@scheduling_router.put("/{employee_id}/schedule/overrides/{date}", response_model=ScheduleOverrideRead)
async def upsert_schedule_override(
    employee_id: uuid.UUID,
    payload: ScheduleOverrideUpsert,
    override_date: date = Path(alias="date"),
    ctx: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> ScheduleOverrideRead:
    return await service.upsert_override(
        session,
        tenant_id=ctx.tenant_id,
        tenant_timezone=ctx.tenant.timezone,
        actor_user_id=ctx.user_id,
        employee_id=employee_id,
        day=override_date,
        data=payload,
        request_id=ctx.request_id,
        ip_address=ctx.ip_address,
    )


@scheduling_router.delete("/{employee_id}/schedule/overrides/{date}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_schedule_override(
    employee_id: uuid.UUID,
    override_date: date = Path(alias="date"),
    ctx: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> None:
    await service.delete_override(
        session,
        tenant_id=ctx.tenant_id,
        tenant_timezone=ctx.tenant.timezone,
        actor_user_id=ctx.user_id,
        employee_id=employee_id,
        day=override_date,
        request_id=ctx.request_id,
        ip_address=ctx.ip_address,
    )


@scheduling_router.get("/{employee_id}/time-off", response_model=list[TimeOffRead])
async def list_time_off(
    employee_id: uuid.UUID,
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    ctx: AuthContext = Depends(require_staff),
    session: AsyncSession = Depends(get_db),
) -> list[TimeOffRead]:
    _ensure_employee_scope(ctx, employee_id)
    return await service.list_time_off(
        session,
        tenant_id=ctx.tenant_id,
        employee_id=employee_id,
        date_from=date_from,
        date_to=date_to,
    )


@scheduling_router.post(
    "/{employee_id}/time-off", response_model=TimeOffRead, status_code=status.HTTP_201_CREATED
)
async def create_time_off(
    employee_id: uuid.UUID,
    payload: TimeOffCreate,
    ctx: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> TimeOffRead:
    return await service.create_time_off(
        session,
        tenant_id=ctx.tenant_id,
        tenant_timezone=ctx.tenant.timezone,
        actor_user_id=ctx.user_id,
        employee_id=employee_id,
        data=payload,
        request_id=ctx.request_id,
        ip_address=ctx.ip_address,
    )


@scheduling_router.delete("/{employee_id}/time-off/{time_off_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_time_off(
    employee_id: uuid.UUID,
    time_off_id: uuid.UUID,
    ctx: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> None:
    await service.delete_time_off(
        session,
        tenant_id=ctx.tenant_id,
        actor_user_id=ctx.user_id,
        employee_id=employee_id,
        time_off_id=time_off_id,
        request_id=ctx.request_id,
        ip_address=ctx.ip_address,
    )


@availability_router.get("/slots", response_model=AvailabilityRead)
async def get_slots(
    service_id: uuid.UUID = Query(...),
    employee_id: uuid.UUID = Query(...),
    date_from: date = Query(...),
    date_to: date = Query(...),
    ctx: AuthContext = Depends(require_staff),
    session: AsyncSession = Depends(get_db),
) -> AvailabilityRead:
    if ctx.membership.role == Role.EMPLOYEE.value and ctx.membership.employee_id != employee_id:
        raise ForbiddenError("Сотрудник может просматривать только свою доступность")
    return await service.get_availability(
        session,
        tenant=ctx.tenant,
        service_id=service_id,
        employee_id=employee_id,
        date_from=date_from,
        date_to=date_to,
    )
