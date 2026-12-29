import uuid
from datetime import date

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthContext, get_db, require_admin, require_staff
from app.core.schemas import Page
from app.modules.iam.enums import Role
from app.modules.payments import service
from app.modules.payments.enums import PaymentKind, PaymentMethod
from app.modules.payments.schemas import (
    PaymentCreate,
    PaymentRead,
    PaymentResultRead,
    RefundCreate,
)

router = APIRouter(prefix="/payments", tags=["payments"])
appointment_payments_router = APIRouter(prefix="/appointments", tags=["payments"])


def _is_admin(ctx: AuthContext) -> bool:
    return ctx.membership.role == Role.ADMIN.value


@router.get("", response_model=Page[PaymentRead])
async def list_payments(
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    customer_id: uuid.UUID | None = Query(default=None),
    appointment_id: uuid.UUID | None = Query(default=None),
    method: list[PaymentMethod] | None = Query(default=None),
    kind: list[PaymentKind] | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    ctx: AuthContext = Depends(require_staff),
    session: AsyncSession = Depends(get_db),
) -> Page[PaymentRead]:
    items, total = await service.list_payments(
        session,
        tenant=ctx.tenant,
        is_admin=_is_admin(ctx),
        actor_employee_id=ctx.membership.employee_id,
        date_from=date_from,
        date_to=date_to,
        customer_id=customer_id,
        appointment_id=appointment_id,
        methods=method,
        kinds=kind,
        page=page,
        page_size=page_size,
    )
    return Page(items=items, total=total, page=page, page_size=page_size)


@appointment_payments_router.post(
    "/{appointment_id}/payments",
    response_model=PaymentResultRead,
    status_code=status.HTTP_201_CREATED,
)
async def record_payment(
    appointment_id: uuid.UUID,
    payload: PaymentCreate,
    ctx: AuthContext = Depends(require_staff),
    session: AsyncSession = Depends(get_db),
) -> PaymentResultRead:
    return await service.record_payment(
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


@router.post(
    "/{payment_id}/refund",
    response_model=PaymentResultRead,
    status_code=status.HTTP_201_CREATED,
)
async def refund_payment(
    payment_id: uuid.UUID,
    payload: RefundCreate,
    ctx: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> PaymentResultRead:
    return await service.refund_payment(
        session,
        tenant=ctx.tenant,
        payment_id=payment_id,
        actor_user_id=ctx.user_id,
        data=payload,
        request_id=ctx.request_id,
        ip_address=ctx.ip_address,
    )
