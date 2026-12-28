import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthContext, get_db, require_admin, require_staff
from app.core.schemas import Page
from app.modules.customers import service
from app.modules.customers.enums import CustomerStatus
from app.modules.customers.schemas import (
    CustomerCreate,
    CustomerDetail,
    CustomerRead,
    CustomerStats,
    CustomerUpdate,
    InteractionCreate,
    InteractionRead,
    TagCreate,
    TagRead,
    TagUpdate,
)
from app.modules.iam.enums import Role

customers_router = APIRouter(prefix="/customers", tags=["customers"])
tags_router = APIRouter(prefix="/tags", tags=["tags"])


@customers_router.get("", response_model=Page[CustomerRead])
async def list_customers(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    q: str | None = Query(default=None, max_length=100),
    status_filter: CustomerStatus | None = Query(default=None, alias="status"),
    tag_id: uuid.UUID | None = Query(default=None),
    sort: Literal["-created_at", "created_at", "last_name", "-last_name"] = Query(default="-created_at"),
    ctx: AuthContext = Depends(require_staff),
    session: AsyncSession = Depends(get_db),
) -> Page[CustomerRead]:
    items, total = await service.list_customers(
        session,
        tenant_id=ctx.tenant_id,
        page=page,
        page_size=page_size,
        q=q,
        status=status_filter,
        tag_id=tag_id,
        sort=sort,
    )
    return Page(items=items, total=total, page=page, page_size=page_size)


@customers_router.post("", response_model=CustomerRead, status_code=status.HTTP_201_CREATED)
async def create_customer(
    payload: CustomerCreate,
    ctx: AuthContext = Depends(require_staff),
    session: AsyncSession = Depends(get_db),
) -> CustomerRead:
    return await service.create_customer(
        session,
        tenant_id=ctx.tenant_id,
        actor_user_id=ctx.user_id,
        data=payload,
        request_id=ctx.request_id,
        ip_address=ctx.ip_address,
    )


@customers_router.get("/{customer_id}", response_model=CustomerDetail)
async def get_customer(
    customer_id: uuid.UUID,
    ctx: AuthContext = Depends(require_staff),
    session: AsyncSession = Depends(get_db),
) -> CustomerDetail:
    return await service.get_customer_detail(session, tenant_id=ctx.tenant_id, customer_id=customer_id)


@customers_router.patch("/{customer_id}", response_model=CustomerRead)
async def update_customer(
    customer_id: uuid.UUID,
    payload: CustomerUpdate,
    ctx: AuthContext = Depends(require_staff),
    session: AsyncSession = Depends(get_db),
) -> CustomerRead:
    return await service.update_customer(
        session,
        tenant_id=ctx.tenant_id,
        actor_user_id=ctx.user_id,
        is_admin=ctx.membership.role == Role.ADMIN.value,
        customer_id=customer_id,
        data=payload,
        request_id=ctx.request_id,
        ip_address=ctx.ip_address,
    )


@customers_router.get("/{customer_id}/stats", response_model=CustomerStats)
async def get_customer_stats(
    customer_id: uuid.UUID,
    ctx: AuthContext = Depends(require_staff),
    session: AsyncSession = Depends(get_db),
) -> CustomerStats:
    return await service.get_customer_stats(session, tenant_id=ctx.tenant_id, customer_id=customer_id)


@customers_router.get("/{customer_id}/interactions", response_model=Page[InteractionRead])
async def list_interactions(
    customer_id: uuid.UUID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    ctx: AuthContext = Depends(require_staff),
    session: AsyncSession = Depends(get_db),
) -> Page[InteractionRead]:
    items, total = await service.list_interactions(
        session,
        tenant_id=ctx.tenant_id,
        customer_id=customer_id,
        page=page,
        page_size=page_size,
    )
    return Page(items=items, total=total, page=page, page_size=page_size)


@customers_router.post(
    "/{customer_id}/interactions",
    response_model=InteractionRead,
    status_code=status.HTTP_201_CREATED,
)
async def add_interaction(
    customer_id: uuid.UUID,
    payload: InteractionCreate,
    ctx: AuthContext = Depends(require_staff),
    session: AsyncSession = Depends(get_db),
) -> InteractionRead:
    return await service.add_interaction(
        session,
        tenant_id=ctx.tenant_id,
        actor_user_id=ctx.user_id,
        customer_id=customer_id,
        data=payload,
    )


@tags_router.get("", response_model=list[TagRead])
async def list_tags(
    ctx: AuthContext = Depends(require_staff),
    session: AsyncSession = Depends(get_db),
) -> list[TagRead]:
    tags = await service.list_tags(session, tenant_id=ctx.tenant_id)
    return [TagRead.model_validate(tag) for tag in tags]


@tags_router.post("", response_model=TagRead, status_code=status.HTTP_201_CREATED)
async def create_tag(
    payload: TagCreate,
    ctx: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> TagRead:
    tag = await service.create_tag(
        session,
        tenant_id=ctx.tenant_id,
        actor_user_id=ctx.user_id,
        data=payload,
        request_id=ctx.request_id,
        ip_address=ctx.ip_address,
    )
    return TagRead.model_validate(tag)


@tags_router.patch("/{tag_id}", response_model=TagRead)
async def update_tag(
    tag_id: uuid.UUID,
    payload: TagUpdate,
    ctx: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> TagRead:
    tag = await service.update_tag(
        session,
        tenant_id=ctx.tenant_id,
        actor_user_id=ctx.user_id,
        tag_id=tag_id,
        data=payload,
        request_id=ctx.request_id,
        ip_address=ctx.ip_address,
    )
    return TagRead.model_validate(tag)


@tags_router.delete("/{tag_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_tag(
    tag_id: uuid.UUID,
    ctx: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> None:
    await service.delete_tag(
        session,
        tenant_id=ctx.tenant_id,
        actor_user_id=ctx.user_id,
        tag_id=tag_id,
        request_id=ctx.request_id,
        ip_address=ctx.ip_address,
    )
