import uuid
from typing import Any

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError, ValidationAppError
from app.core.text import like_pattern, normalize_phone
from app.modules.audit.service import record_audit
from app.modules.catalog.models import Service
from app.modules.catalog.schemas import ServiceBrief
from app.modules.employees.enums import EmployeeStatus
from app.modules.employees.models import Employee, EmployeeService
from app.modules.employees.schemas import (
    EmployeeAccessRead,
    EmployeeCreate,
    EmployeeDetail,
    EmployeeRead,
    EmployeeUpdate,
)
from app.modules.iam.models import TenantMembership, User


def _field_error(field: str, message: str) -> ValidationAppError:
    return ValidationAppError(details={"fields": [{"path": field, "message": message}]})


def _parse_phone(raw: str | None) -> str | None:
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    digits = normalize_phone(cleaned)
    if digits is None or not (5 <= len(digits) <= 20):
        raise _field_error("phone", "Некорректный номер телефона")
    return cleaned


async def _get_employee(session: AsyncSession, *, tenant_id: uuid.UUID, employee_id: uuid.UUID) -> Employee:
    employee = await session.scalar(
        select(Employee).where(Employee.tenant_id == tenant_id, Employee.id == employee_id)
    )
    if employee is None:
        raise NotFoundError("Сотрудник не найден")
    return employee


async def _load_service_ids(
    session: AsyncSession, *, tenant_id: uuid.UUID, employee_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[uuid.UUID]]:
    mapping: dict[uuid.UUID, list[uuid.UUID]] = {eid: [] for eid in employee_ids}
    if not employee_ids:
        return mapping
    stmt = (
        select(EmployeeService.employee_id, EmployeeService.service_id)
        .join(
            Service,
            (Service.id == EmployeeService.service_id) & (Service.tenant_id == EmployeeService.tenant_id),
        )
        .where(EmployeeService.tenant_id == tenant_id, EmployeeService.employee_id.in_(employee_ids))
        .order_by(Service.name.asc(), Service.id.asc())
    )
    for employee_id, service_id in (await session.execute(stmt)).all():
        mapping[employee_id].append(service_id)
    return mapping


def _to_read(employee: Employee, service_ids: list[uuid.UUID]) -> EmployeeRead:
    return EmployeeRead(
        id=employee.id,
        last_name=employee.last_name,
        first_name=employee.first_name,
        middle_name=employee.middle_name,
        phone=employee.phone,
        email=employee.email,
        specializations=list(employee.specializations or []),
        bio=employee.bio,
        color=employee.color,
        status=EmployeeStatus(employee.status),
        service_ids=service_ids,
        created_at=employee.created_at,
        updated_at=employee.updated_at,
    )


async def list_employees(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    page: int,
    page_size: int,
    q: str | None = None,
    status: EmployeeStatus | None = None,
    service_id: uuid.UUID | None = None,
    scope_ids: list[uuid.UUID] | None = None,
) -> tuple[list[EmployeeRead], int]:
    if scope_ids is not None and not scope_ids:
        return [], 0
    conditions: list[Any] = [Employee.tenant_id == tenant_id]
    if scope_ids is not None:
        conditions.append(Employee.id.in_(scope_ids))
    if status is not None:
        conditions.append(Employee.status == status.value)
    if service_id is not None:
        conditions.append(
            select(EmployeeService.employee_id)
            .where(
                EmployeeService.tenant_id == tenant_id,
                EmployeeService.employee_id == Employee.id,
                EmployeeService.service_id == service_id,
            )
            .exists()
        )
    if q and q.strip():
        pattern = like_pattern(q.strip())
        full_name = (
            Employee.last_name + " " + Employee.first_name + " " + func.coalesce(Employee.middle_name, "")
        )
        conditions.append(
            or_(
                full_name.ilike(pattern, escape="\\"),
                func.coalesce(Employee.phone, "").ilike(pattern, escape="\\"),
                func.coalesce(Employee.email, "").ilike(pattern, escape="\\"),
            )
        )

    total = int(await session.scalar(select(func.count()).select_from(Employee).where(*conditions)) or 0)
    stmt = (
        select(Employee)
        .where(*conditions)
        .order_by(Employee.last_name.asc(), Employee.first_name.asc(), Employee.id.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    employees = list((await session.execute(stmt)).scalars().all())
    ids_map = await _load_service_ids(
        session, tenant_id=tenant_id, employee_ids=[employee.id for employee in employees]
    )
    return [_to_read(employee, ids_map.get(employee.id, [])) for employee in employees], total


async def get_employee_detail(
    session: AsyncSession, *, tenant_id: uuid.UUID, employee_id: uuid.UUID
) -> EmployeeDetail:
    employee = await _get_employee(session, tenant_id=tenant_id, employee_id=employee_id)
    ids_map = await _load_service_ids(session, tenant_id=tenant_id, employee_ids=[employee.id])
    service_ids = ids_map.get(employee.id, [])
    services: list[ServiceBrief] = []
    if service_ids:
        stmt = (
            select(Service)
            .where(Service.tenant_id == tenant_id, Service.id.in_(service_ids))
            .order_by(Service.name.asc())
        )
        services = [
            ServiceBrief.model_validate(service) for service in (await session.execute(stmt)).scalars().all()
        ]

    access_row = (
        await session.execute(
            select(TenantMembership, User)
            .join(User, User.id == TenantMembership.user_id)
            .where(TenantMembership.tenant_id == tenant_id, TenantMembership.employee_id == employee.id)
            .limit(1)
        )
    ).first()
    access: EmployeeAccessRead | None = None
    if access_row is not None:
        membership, user = access_row
        access = EmployeeAccessRead(
            membership_id=membership.id,
            user_id=user.id,
            email=user.email,
            full_name=user.full_name,
            is_active=membership.is_active and user.is_active,
        )

    base = _to_read(employee, service_ids)
    return EmployeeDetail(**base.model_dump(), services=services, access=access)


async def create_employee(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    data: EmployeeCreate,
    request_id: str | None,
    ip_address: str | None,
) -> EmployeeDetail:
    employee = Employee(
        tenant_id=tenant_id,
        last_name=data.last_name,
        first_name=data.first_name,
        middle_name=data.middle_name,
        phone=_parse_phone(data.phone),
        email=str(data.email).lower() if data.email is not None else None,
        specializations=data.specializations,
        bio=data.bio,
        color=data.color,
        status=data.status.value,
    )
    session.add(employee)
    await session.flush()
    record_audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action="EMPLOYEE_CREATED",
        entity_type="employee",
        entity_id=employee.id,
        summary=f"Создан сотрудник {employee.last_name} {employee.first_name}".strip(),
        changes={
            "last_name": employee.last_name,
            "first_name": employee.first_name,
            "middle_name": employee.middle_name,
            "specializations": list(employee.specializations or []),
            "color": employee.color,
            "status": employee.status,
        },
        request_id=request_id,
        ip_address=ip_address,
    )
    await session.commit()
    return await get_employee_detail(session, tenant_id=tenant_id, employee_id=employee.id)


async def update_employee(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    employee_id: uuid.UUID,
    data: EmployeeUpdate,
    request_id: str | None,
    ip_address: str | None,
) -> EmployeeDetail:
    employee = await _get_employee(session, tenant_id=tenant_id, employee_id=employee_id)
    fields = data.model_dump(exclude_unset=True)
    if not fields:
        return await get_employee_detail(session, tenant_id=tenant_id, employee_id=employee.id)

    changes: dict[str, dict[str, Any]] = {}
    for attr in ("last_name", "first_name", "middle_name", "specializations", "bio", "color"):
        if attr in fields:
            new_value = fields[attr]
            old_value = getattr(employee, attr)
            if old_value != new_value:
                changes[attr] = {"from": old_value, "to": new_value}
                setattr(employee, attr, new_value)
    if "phone" in fields:
        new_phone = _parse_phone(fields["phone"])
        if employee.phone != new_phone:
            changes["phone"] = {"from": employee.phone, "to": new_phone}
            employee.phone = new_phone
    if "email" in fields:
        new_email = str(fields["email"]).lower() if fields["email"] is not None else None
        if employee.email != new_email:
            changes["email"] = {"from": employee.email, "to": new_email}
            employee.email = new_email
    if "status" in fields:
        new_status = (
            fields["status"].value if isinstance(fields["status"], EmployeeStatus) else str(fields["status"])
        )
        if employee.status != new_status:
            changes["status"] = {"from": employee.status, "to": new_status}
            employee.status = new_status

    if not changes:
        return await get_employee_detail(session, tenant_id=tenant_id, employee_id=employee.id)

    record_audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action="EMPLOYEE_UPDATED",
        entity_type="employee",
        entity_id=employee.id,
        summary=f"Изменены данные сотрудника {employee.last_name} {employee.first_name}".strip(),
        changes=changes,
        request_id=request_id,
        ip_address=ip_address,
    )
    await session.commit()
    return await get_employee_detail(session, tenant_id=tenant_id, employee_id=employee.id)


async def set_employee_services(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    employee_id: uuid.UUID,
    service_ids: list[uuid.UUID],
    request_id: str | None,
    ip_address: str | None,
) -> EmployeeDetail:
    employee = await _get_employee(session, tenant_id=tenant_id, employee_id=employee_id)
    deduped: list[uuid.UUID] = []
    seen: set[uuid.UUID] = set()
    for item in service_ids:
        if item not in seen:
            seen.add(item)
            deduped.append(item)
    if deduped:
        found = set(
            (
                await session.execute(
                    select(Service.id).where(Service.tenant_id == tenant_id, Service.id.in_(deduped))
                )
            )
            .scalars()
            .all()
        )
        if any(item not in found for item in deduped):
            raise _field_error("service_ids", "Одна или несколько услуг не найдены")

    old_ids = sorted(
        (await _load_service_ids(session, tenant_id=tenant_id, employee_ids=[employee.id]))[employee.id]
    )
    normalized_new = sorted(deduped)
    if old_ids == normalized_new:
        return await get_employee_detail(session, tenant_id=tenant_id, employee_id=employee.id)

    await session.execute(
        delete(EmployeeService).where(
            EmployeeService.tenant_id == tenant_id, EmployeeService.employee_id == employee.id
        )
    )
    for service_id in deduped:
        session.add(EmployeeService(tenant_id=tenant_id, employee_id=employee.id, service_id=service_id))
    record_audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action="EMPLOYEE_UPDATED",
        entity_type="employee",
        entity_id=employee.id,
        summary=f"Изменены услуги сотрудника {employee.last_name} {employee.first_name}".strip(),
        changes={
            "service_ids": {
                "from": [str(item) for item in old_ids],
                "to": [str(item) for item in normalized_new],
            }
        },
        request_id=request_id,
        ip_address=ip_address,
    )
    await session.commit()
    return await get_employee_detail(session, tenant_id=tenant_id, employee_id=employee.id)
