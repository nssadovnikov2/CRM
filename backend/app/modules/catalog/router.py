import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthContext, get_db, require_admin, require_staff
from app.core.schemas import Page
from app.modules.catalog import service
from app.modules.catalog.schemas import (
    ServiceCategoryCreate,
    ServiceCategoryRead,
    ServiceCategoryUpdate,
    ServiceCreate,
    ServiceEmployeesUpdate,
    ServiceRead,
    ServiceUpdate,
)

categories_router = APIRouter(prefix="/service-categories", tags=["service-categories"])
services_router = APIRouter(prefix="/services", tags=["services"])


@categories_router.get("", response_model=list[ServiceCategoryRead])
async def list_categories(
    ctx: AuthContext = Depends(require_staff),
    session: AsyncSession = Depends(get_db),
) -> list[ServiceCategoryRead]:
    rows = await service.list_categories(session, tenant_id=ctx.tenant_id)
    return [ServiceCategoryRead.model_validate(row) for row in rows]


@categories_router.post("", response_model=ServiceCategoryRead, status_code=status.HTTP_201_CREATED)
async def create_category(
    payload: ServiceCategoryCreate,
    ctx: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> ServiceCategoryRead:
    category = await service.create_category(
        session,
        tenant_id=ctx.tenant_id,
        actor_user_id=ctx.user_id,
        data=payload,
        request_id=ctx.request_id,
        ip_address=ctx.ip_address,
    )
    return ServiceCategoryRead.model_validate(category)


@categories_router.patch("/{category_id}", response_model=ServiceCategoryRead)
async def update_category(
    category_id: uuid.UUID,
    payload: ServiceCategoryUpdate,
    ctx: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> ServiceCategoryRead:
    category = await service.update_category(
        session,
        tenant_id=ctx.tenant_id,
        actor_user_id=ctx.user_id,
        category_id=category_id,
        data=payload,
        request_id=ctx.request_id,
        ip_address=ctx.ip_address,
    )
    return ServiceCategoryRead.model_validate(category)


@categories_router.delete("/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_category(
    category_id: uuid.UUID,
    ctx: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> None:
    await service.delete_category(
        session,
        tenant_id=ctx.tenant_id,
        actor_user_id=ctx.user_id,
        category_id=category_id,
        request_id=ctx.request_id,
        ip_address=ctx.ip_address,
    )


@services_router.get("", response_model=Page[ServiceRead])
async def list_services(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    q: str | None = Query(default=None, max_length=100),
    category_id: uuid.UUID | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    employee_id: uuid.UUID | None = Query(default=None),
    ctx: AuthContext = Depends(require_staff),
    session: AsyncSession = Depends(get_db),
) -> Page[ServiceRead]:
    items, total = await service.list_services(
        session,
        tenant_id=ctx.tenant_id,
        page=page,
        page_size=page_size,
        q=q,
        category_id=category_id,
        is_active=is_active,
        employee_id=employee_id,
    )
    return Page(items=items, total=total, page=page, page_size=page_size)


@services_router.post("", response_model=ServiceRead, status_code=status.HTTP_201_CREATED)
async def create_service(
    payload: ServiceCreate,
    ctx: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> ServiceRead:
    return await service.create_service(
        session,
        tenant_id=ctx.tenant_id,
        currency=ctx.tenant.currency,
        actor_user_id=ctx.user_id,
        data=payload,
        request_id=ctx.request_id,
        ip_address=ctx.ip_address,
    )


@services_router.get("/{service_id}", response_model=ServiceRead)
async def get_service(
    service_id: uuid.UUID,
    ctx: AuthContext = Depends(require_staff),
    session: AsyncSession = Depends(get_db),
) -> ServiceRead:
    return await service.get_service_read(session, tenant_id=ctx.tenant_id, service_id=service_id)


@services_router.patch("/{service_id}", response_model=ServiceRead)
async def update_service(
    service_id: uuid.UUID,
    payload: ServiceUpdate,
    ctx: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> ServiceRead:
    return await service.update_service(
        session,
        tenant_id=ctx.tenant_id,
        actor_user_id=ctx.user_id,
        service_id=service_id,
        data=payload,
        request_id=ctx.request_id,
        ip_address=ctx.ip_address,
    )


@services_router.put("/{service_id}/employees", response_model=ServiceRead)
async def set_service_employees(
    service_id: uuid.UUID,
    payload: ServiceEmployeesUpdate,
    ctx: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> ServiceRead:
    return await service.set_service_employees(
        session,
        tenant_id=ctx.tenant_id,
        actor_user_id=ctx.user_id,
        service_id=service_id,
        employee_ids=payload.employee_ids,
        request_id=ctx.request_id,
        ip_address=ctx.ip_address,
    )
