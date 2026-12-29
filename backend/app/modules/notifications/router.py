import uuid
from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthContext, get_db, require_admin, require_staff
from app.core.schemas import Page
from app.modules.notifications import service
from app.modules.notifications.enums import (
    NotificationChannel,
    NotificationEventType,
    NotificationStatus,
)
from app.modules.notifications.schemas import (
    MyNotificationsPage,
    NotificationDetailRead,
    NotificationRead,
    NotificationTemplateRead,
    NotificationTemplatesResponse,
    NotificationTemplateUpdate,
    ReadAllResult,
)

notifications_router = APIRouter(prefix="/notifications", tags=["notifications"])
templates_router = APIRouter(prefix="/notification-templates", tags=["notifications"])
me_router = APIRouter(prefix="/me/notifications", tags=["notifications"])


@notifications_router.get("", response_model=Page[NotificationRead])
async def list_notifications(
    status: NotificationStatus | None = Query(default=None),
    channel: NotificationChannel | None = Query(default=None),
    event_type: NotificationEventType | None = Query(default=None),
    appointment_id: uuid.UUID | None = Query(default=None),
    customer_id: uuid.UUID | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    ctx: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> Page[NotificationRead]:
    items, total = await service.list_notifications(
        session,
        tenant_id=ctx.tenant_id,
        timezone=ctx.tenant.timezone,
        status=status,
        channel=channel,
        event_type=event_type,
        appointment_id=appointment_id,
        customer_id=customer_id,
        date_from=date_from,
        date_to=date_to,
        page=page,
        page_size=page_size,
    )
    return Page(items=items, total=total, page=page, page_size=page_size)


@notifications_router.get("/{notification_id}", response_model=NotificationDetailRead)
async def get_notification(
    notification_id: uuid.UUID,
    ctx: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> NotificationDetailRead:
    return await service.get_notification_detail(
        session, tenant_id=ctx.tenant_id, notification_id=notification_id
    )


@notifications_router.post("/{notification_id}/retry", response_model=NotificationDetailRead)
async def retry_notification(
    notification_id: uuid.UUID,
    ctx: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> NotificationDetailRead:
    return await service.retry_notification(session, tenant_id=ctx.tenant_id, notification_id=notification_id)


@templates_router.get("", response_model=NotificationTemplatesResponse)
async def list_notification_templates(
    ctx: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> NotificationTemplatesResponse:
    return await service.list_templates(session, tenant_id=ctx.tenant_id)


@templates_router.patch("/{template_id}", response_model=NotificationTemplateRead)
async def update_notification_template(
    template_id: uuid.UUID,
    payload: NotificationTemplateUpdate,
    ctx: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> NotificationTemplateRead:
    return await service.update_template(
        session,
        tenant_id=ctx.tenant_id,
        template_id=template_id,
        actor_user_id=ctx.user_id,
        data=payload,
        request_id=ctx.request_id,
        ip_address=ctx.ip_address,
    )


@me_router.get("", response_model=MyNotificationsPage)
async def list_my_notifications(
    unread_only: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    ctx: AuthContext = Depends(require_staff),
    session: AsyncSession = Depends(get_db),
) -> MyNotificationsPage:
    items, total, unread_count = await service.list_my_notifications(
        session,
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        unread_only=unread_only,
        page=page,
        page_size=page_size,
    )
    return MyNotificationsPage(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        unread_count=unread_count,
    )


@me_router.post("/read-all", response_model=ReadAllResult)
async def read_all_my_notifications(
    ctx: AuthContext = Depends(require_staff),
    session: AsyncSession = Depends(get_db),
) -> ReadAllResult:
    updated = await service.mark_all_notifications_read(session, tenant_id=ctx.tenant_id, user_id=ctx.user_id)
    return ReadAllResult(updated=updated, unread_count=0)


@me_router.post("/{notification_id}/read", response_model=NotificationRead)
async def read_my_notification(
    notification_id: uuid.UUID,
    ctx: AuthContext = Depends(require_staff),
    session: AsyncSession = Depends(get_db),
) -> NotificationRead:
    return await service.mark_notification_read(
        session,
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        notification_id=notification_id,
    )
