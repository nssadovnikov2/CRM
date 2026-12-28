import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthContext, get_db, require_admin, require_staff
from app.core.errors import ForbiddenError
from app.core.schemas import Page
from app.modules.employees import service
from app.modules.employees.enums import EmployeeStatus
from app.modules.employees.schemas import (
    EmployeeCreate,
    EmployeeDetail,
    EmployeeRead,
    EmployeeServicesUpdate,
    EmployeeUpdate,
)
from app.modules.iam.enums import Role

router = APIRouter(prefix="/employees", tags=["employees"])


@router.get("", response_model=Page[EmployeeRead])
async def list_employees(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    q: str | None = Query(default=None, max_length=100),
    status_filter: EmployeeStatus | None = Query(default=None, alias="status"),
    service_id: uuid.UUID | None = Query(default=None),
    ctx: AuthContext = Depends(require_staff),
    session: AsyncSession = Depends(get_db),
) -> Page[EmployeeRead]:
    scope_ids: list[uuid.UUID] | None = None
    if ctx.membership.role == Role.EMPLOYEE.value:
        scope_ids = [ctx.membership.employee_id] if ctx.membership.employee_id is not None else []
    items, total = await service.list_employees(
        session,
        tenant_id=ctx.tenant_id,
        page=page,
        page_size=page_size,
        q=q,
        status=status_filter,
        service_id=service_id,
        scope_ids=scope_ids,
    )
    return Page(items=items, total=total, page=page, page_size=page_size)


@router.post("", response_model=EmployeeDetail, status_code=status.HTTP_201_CREATED)
async def create_employee(
    payload: EmployeeCreate,
    ctx: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> EmployeeDetail:
    return await service.create_employee(
        session,
        tenant_id=ctx.tenant_id,
        actor_user_id=ctx.user_id,
        data=payload,
        request_id=ctx.request_id,
        ip_address=ctx.ip_address,
    )


@router.get("/{employee_id}", response_model=EmployeeDetail)
async def get_employee(
    employee_id: uuid.UUID,
    ctx: AuthContext = Depends(require_staff),
    session: AsyncSession = Depends(get_db),
) -> EmployeeDetail:
    if ctx.membership.role == Role.EMPLOYEE.value and ctx.membership.employee_id != employee_id:
        raise ForbiddenError("Сотрудник может просматривать только свой профиль")
    return await service.get_employee_detail(session, tenant_id=ctx.tenant_id, employee_id=employee_id)


@router.patch("/{employee_id}", response_model=EmployeeDetail)
async def update_employee(
    employee_id: uuid.UUID,
    payload: EmployeeUpdate,
    ctx: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> EmployeeDetail:
    return await service.update_employee(
        session,
        tenant_id=ctx.tenant_id,
        actor_user_id=ctx.user_id,
        employee_id=employee_id,
        data=payload,
        request_id=ctx.request_id,
        ip_address=ctx.ip_address,
    )


@router.put("/{employee_id}/services", response_model=EmployeeDetail)
async def set_employee_services(
    employee_id: uuid.UUID,
    payload: EmployeeServicesUpdate,
    ctx: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> EmployeeDetail:
    return await service.set_employee_services(
        session,
        tenant_id=ctx.tenant_id,
        actor_user_id=ctx.user_id,
        employee_id=employee_id,
        service_ids=payload.service_ids,
        request_id=ctx.request_id,
        ip_address=ctx.ip_address,
    )
