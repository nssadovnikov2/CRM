import uuid
from typing import Any

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.core.text import like_pattern
from app.modules.audit.service import record_audit
from app.modules.catalog.models import Service, ServiceCategory
from app.modules.catalog.schemas import (
    ServiceCategoryCreate,
    ServiceCategoryUpdate,
    ServiceCreate,
    ServiceRead,
    ServiceUpdate,
)
from app.modules.employees.models import Employee, EmployeeService


def _field_error(field: str, message: str) -> ValidationAppError:
    return ValidationAppError(details={"fields": [{"path": field, "message": message}]})


def _dedupe(ids: list[uuid.UUID]) -> list[uuid.UUID]:
    seen: set[uuid.UUID] = set()
    result: list[uuid.UUID] = []
    for item in ids:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


# ---------------------------------------------------------------------------
# Categories
# ---------------------------------------------------------------------------


async def list_categories(session: AsyncSession, *, tenant_id: uuid.UUID) -> list[ServiceCategory]:
    stmt = (
        select(ServiceCategory)
        .where(ServiceCategory.tenant_id == tenant_id)
        .order_by(ServiceCategory.sort_order.asc(), ServiceCategory.name.asc())
    )
    return list((await session.execute(stmt)).scalars().all())


async def get_category(
    session: AsyncSession, *, tenant_id: uuid.UUID, category_id: uuid.UUID
) -> ServiceCategory:
    category = await session.scalar(
        select(ServiceCategory).where(
            ServiceCategory.tenant_id == tenant_id, ServiceCategory.id == category_id
        )
    )
    if category is None:
        raise NotFoundError("Категория не найдена")
    return category


async def _category_name_taken(
    session: AsyncSession, *, tenant_id: uuid.UUID, name: str, exclude_id: uuid.UUID | None = None
) -> bool:
    stmt = select(ServiceCategory.id).where(
        ServiceCategory.tenant_id == tenant_id, func.lower(ServiceCategory.name) == name.lower()
    )
    if exclude_id is not None:
        stmt = stmt.where(ServiceCategory.id != exclude_id)
    return (await session.scalar(stmt)) is not None


async def create_category(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    data: ServiceCategoryCreate,
    request_id: str | None,
    ip_address: str | None,
) -> ServiceCategory:
    if await _category_name_taken(session, tenant_id=tenant_id, name=data.name):
        raise ConflictError("Категория с таким названием уже существует", code="DUPLICATE_NAME")
    category = ServiceCategory(
        tenant_id=tenant_id,
        name=data.name,
        description=data.description,
        sort_order=data.sort_order,
    )
    session.add(category)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("Категория с таким названием уже существует", code="DUPLICATE_NAME") from exc
    record_audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action="SERVICE_CATEGORY_CREATED",
        entity_type="service_category",
        entity_id=category.id,
        summary=f"Создана категория услуг «{category.name}»",
        changes={
            "name": category.name,
            "sort_order": category.sort_order,
            "description": category.description,
        },
        request_id=request_id,
        ip_address=ip_address,
    )
    await session.commit()
    await session.refresh(category)
    return category


async def update_category(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    category_id: uuid.UUID,
    data: ServiceCategoryUpdate,
    request_id: str | None,
    ip_address: str | None,
) -> ServiceCategory:
    category = await get_category(session, tenant_id=tenant_id, category_id=category_id)
    fields = data.model_dump(exclude_unset=True)
    if not fields:
        return category
    if "name" in fields and fields["name"].lower() != category.name.lower():
        if await _category_name_taken(
            session, tenant_id=tenant_id, name=fields["name"], exclude_id=category.id
        ):
            raise ConflictError("Категория с таким названием уже существует", code="DUPLICATE_NAME")

    changes: dict[str, dict[str, Any]] = {}
    for attr in ("name", "description", "sort_order"):
        if attr in fields and getattr(category, attr) != fields[attr]:
            changes[attr] = {"from": getattr(category, attr), "to": fields[attr]}
            setattr(category, attr, fields[attr])
    if not changes:
        return category
    record_audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action="SERVICE_CATEGORY_UPDATED",
        entity_type="service_category",
        entity_id=category.id,
        summary=f"Изменена категория услуг «{category.name}»",
        changes=changes,
        request_id=request_id,
        ip_address=ip_address,
    )
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("Категория с таким названием уже существует", code="DUPLICATE_NAME") from exc
    await session.refresh(category)
    return category


async def delete_category(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    category_id: uuid.UUID,
    request_id: str | None,
    ip_address: str | None,
) -> None:
    category = await get_category(session, tenant_id=tenant_id, category_id=category_id)
    has_services = await session.scalar(
        select(Service.id).where(Service.tenant_id == tenant_id, Service.category_id == category.id).limit(1)
    )
    if has_services is not None:
        raise ConflictError(
            "Нельзя удалить категорию, в которой есть услуги", code="DEPENDENT_ENTITIES_EXIST"
        )
    name = category.name
    await session.delete(category)
    record_audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action="SERVICE_CATEGORY_DELETED",
        entity_type="service_category",
        entity_id=category_id,
        summary=f"Удалена категория услуг «{name}»",
        request_id=request_id,
        ip_address=ip_address,
    )
    await session.commit()


# ---------------------------------------------------------------------------
# Services
# ---------------------------------------------------------------------------


async def _load_employee_ids(
    session: AsyncSession, *, tenant_id: uuid.UUID, service_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[uuid.UUID]]:
    mapping: dict[uuid.UUID, list[uuid.UUID]] = {sid: [] for sid in service_ids}
    if not service_ids:
        return mapping
    stmt = (
        select(EmployeeService.service_id, EmployeeService.employee_id)
        .where(EmployeeService.tenant_id == tenant_id, EmployeeService.service_id.in_(service_ids))
        .order_by(EmployeeService.created_at.asc(), EmployeeService.employee_id.asc())
    )
    for service_id, employee_id in (await session.execute(stmt)).all():
        mapping[service_id].append(employee_id)
    return mapping


def _to_read(service: Service, *, category_name: str | None, employee_ids: list[uuid.UUID]) -> ServiceRead:
    return ServiceRead(
        id=service.id,
        category_id=service.category_id,
        category_name=category_name,
        name=service.name,
        description=service.description,
        price_minor=service.price_minor,
        currency=service.currency,
        duration_minutes=service.duration_minutes,
        buffer_before_minutes=service.buffer_before_minutes,
        buffer_after_minutes=service.buffer_after_minutes,
        is_active=service.is_active,
        employee_ids=employee_ids,
        created_at=service.created_at,
        updated_at=service.updated_at,
    )


async def _get_service(session: AsyncSession, *, tenant_id: uuid.UUID, service_id: uuid.UUID) -> Service:
    service = await session.scalar(
        select(Service).where(Service.tenant_id == tenant_id, Service.id == service_id)
    )
    if service is None:
        raise NotFoundError("Услуга не найдена")
    return service


async def get_service_read(
    session: AsyncSession, *, tenant_id: uuid.UUID, service_id: uuid.UUID
) -> ServiceRead:
    stmt = (
        select(Service, ServiceCategory.name)
        .outerjoin(
            ServiceCategory,
            and_(ServiceCategory.id == Service.category_id, ServiceCategory.tenant_id == Service.tenant_id),
        )
        .where(Service.tenant_id == tenant_id, Service.id == service_id)
    )
    row = (await session.execute(stmt)).first()
    if row is None:
        raise NotFoundError("Услуга не найдена")
    service, category_name = row
    employee_ids = (await _load_employee_ids(session, tenant_id=tenant_id, service_ids=[service.id]))[
        service.id
    ]
    return _to_read(service, category_name=category_name, employee_ids=employee_ids)


async def _validate_category(
    session: AsyncSession, *, tenant_id: uuid.UUID, category_id: uuid.UUID | None
) -> None:
    if category_id is None:
        return
    exists = await session.scalar(
        select(ServiceCategory.id).where(
            ServiceCategory.tenant_id == tenant_id, ServiceCategory.id == category_id
        )
    )
    if exists is None:
        raise _field_error("category_id", "Категория не найдена")


async def _validate_employee_ids(
    session: AsyncSession, *, tenant_id: uuid.UUID, employee_ids: list[uuid.UUID]
) -> list[uuid.UUID]:
    ids = _dedupe(employee_ids)
    if not ids:
        return []
    found = set(
        (
            await session.execute(
                select(Employee.id).where(Employee.tenant_id == tenant_id, Employee.id.in_(ids))
            )
        )
        .scalars()
        .all()
    )
    if any(item not in found for item in ids):
        raise _field_error("employee_ids", "Один или несколько сотрудников не найдены")
    return ids


async def list_services(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    page: int,
    page_size: int,
    q: str | None = None,
    category_id: uuid.UUID | None = None,
    is_active: bool | None = None,
    employee_id: uuid.UUID | None = None,
) -> tuple[list[ServiceRead], int]:
    conditions: list[Any] = [Service.tenant_id == tenant_id]
    if category_id is not None:
        conditions.append(Service.category_id == category_id)
    if is_active is not None:
        conditions.append(Service.is_active.is_(is_active))
    if employee_id is not None:
        conditions.append(
            select(EmployeeService.employee_id)
            .where(
                EmployeeService.tenant_id == tenant_id,
                EmployeeService.employee_id == employee_id,
                EmployeeService.service_id == Service.id,
            )
            .exists()
        )
    if q and q.strip():
        pattern = like_pattern(q.strip())
        conditions.append(
            or_(
                Service.name.ilike(pattern, escape="\\"),
                func.coalesce(Service.description, "").ilike(pattern, escape="\\"),
            )
        )

    total = int(await session.scalar(select(func.count()).select_from(Service).where(*conditions)) or 0)
    stmt = (
        select(Service, ServiceCategory.name)
        .outerjoin(
            ServiceCategory,
            and_(ServiceCategory.id == Service.category_id, ServiceCategory.tenant_id == Service.tenant_id),
        )
        .where(*conditions)
        .order_by(Service.name.asc(), Service.id.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    rows = list((await session.execute(stmt)).all())
    ids = [service.id for service, _ in rows]
    employees_map = await _load_employee_ids(session, tenant_id=tenant_id, service_ids=ids)
    items = [
        _to_read(service, category_name=category_name, employee_ids=employees_map.get(service.id, []))
        for service, category_name in rows
    ]
    return items, total


async def create_service(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    currency: str,
    actor_user_id: uuid.UUID,
    data: ServiceCreate,
    request_id: str | None,
    ip_address: str | None,
) -> ServiceRead:
    await _validate_category(session, tenant_id=tenant_id, category_id=data.category_id)
    service = Service(
        tenant_id=tenant_id,
        category_id=data.category_id,
        name=data.name,
        description=data.description,
        price_minor=data.price_minor,
        currency=currency,
        duration_minutes=data.duration_minutes,
        buffer_before_minutes=data.buffer_before_minutes,
        buffer_after_minutes=data.buffer_after_minutes,
        is_active=True,
    )
    session.add(service)
    await session.flush()
    record_audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action="SERVICE_CREATED",
        entity_type="service",
        entity_id=service.id,
        summary=f"Создана услуга «{service.name}»",
        changes={
            "name": service.name,
            "category_id": service.category_id,
            "price_minor": service.price_minor,
            "currency": service.currency,
            "duration_minutes": service.duration_minutes,
            "buffer_before_minutes": service.buffer_before_minutes,
            "buffer_after_minutes": service.buffer_after_minutes,
        },
        request_id=request_id,
        ip_address=ip_address,
    )
    await session.commit()
    return await get_service_read(session, tenant_id=tenant_id, service_id=service.id)


async def update_service(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    service_id: uuid.UUID,
    data: ServiceUpdate,
    request_id: str | None,
    ip_address: str | None,
) -> ServiceRead:
    service = await _get_service(session, tenant_id=tenant_id, service_id=service_id)
    fields = data.model_dump(exclude_unset=True)
    if not fields:
        return await get_service_read(session, tenant_id=tenant_id, service_id=service_id)
    if "category_id" in fields:
        await _validate_category(session, tenant_id=tenant_id, category_id=fields["category_id"])

    changes: dict[str, dict[str, Any]] = {}
    for attr in (
        "category_id",
        "name",
        "description",
        "price_minor",
        "duration_minutes",
        "buffer_before_minutes",
        "buffer_after_minutes",
        "is_active",
    ):
        if attr in fields and getattr(service, attr) != fields[attr]:
            changes[attr] = {"from": getattr(service, attr), "to": fields[attr]}
            setattr(service, attr, fields[attr])
    if not changes:
        return await get_service_read(session, tenant_id=tenant_id, service_id=service_id)

    audited: set[str] = set()
    if "price_minor" in changes:
        record_audit(
            session,
            tenant_id=tenant_id,
            actor_user_id=actor_user_id,
            action="SERVICE_PRICE_CHANGED",
            entity_type="service",
            entity_id=service.id,
            summary=f"Изменена цена услуги «{service.name}»",
            changes={"price_minor": changes["price_minor"], "currency": service.currency},
            request_id=request_id,
            ip_address=ip_address,
        )
        audited.add("price_minor")
    if changes.get("is_active", {}).get("to") is False:
        record_audit(
            session,
            tenant_id=tenant_id,
            actor_user_id=actor_user_id,
            action="SERVICE_DEACTIVATED",
            entity_type="service",
            entity_id=service.id,
            summary=f"Услуга «{service.name}» деактивирована",
            changes={"is_active": changes["is_active"]},
            request_id=request_id,
            ip_address=ip_address,
        )
        audited.add("is_active")
    other_changes = {key: value for key, value in changes.items() if key not in audited}
    if other_changes:
        record_audit(
            session,
            tenant_id=tenant_id,
            actor_user_id=actor_user_id,
            action="SERVICE_UPDATED",
            entity_type="service",
            entity_id=service.id,
            summary=f"Изменена услуга «{service.name}»",
            changes=other_changes,
            request_id=request_id,
            ip_address=ip_address,
        )
    await session.commit()
    return await get_service_read(session, tenant_id=tenant_id, service_id=service.id)


async def set_service_employees(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    service_id: uuid.UUID,
    employee_ids: list[uuid.UUID],
    request_id: str | None,
    ip_address: str | None,
) -> ServiceRead:
    service = await _get_service(session, tenant_id=tenant_id, service_id=service_id)
    new_ids = await _validate_employee_ids(session, tenant_id=tenant_id, employee_ids=employee_ids)
    old_ids = sorted(
        (await _load_employee_ids(session, tenant_id=tenant_id, service_ids=[service.id]))[service.id]
    )
    normalized_new = sorted(new_ids)
    if old_ids == normalized_new:
        return await get_service_read(session, tenant_id=tenant_id, service_id=service.id)

    await session.execute(
        delete(EmployeeService).where(
            EmployeeService.tenant_id == tenant_id, EmployeeService.service_id == service.id
        )
    )
    for employee_id in new_ids:
        session.add(EmployeeService(tenant_id=tenant_id, employee_id=employee_id, service_id=service.id))
    record_audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action="SERVICE_UPDATED",
        entity_type="service",
        entity_id=service.id,
        summary=f"Изменены сотрудники услуги «{service.name}»",
        changes={
            "employee_ids": {
                "from": [str(item) for item in old_ids],
                "to": [str(item) for item in normalized_new],
            }
        },
        request_id=request_id,
        ip_address=ip_address,
    )
    await session.commit()
    return await get_service_read(session, tenant_id=tenant_id, service_id=service.id)
