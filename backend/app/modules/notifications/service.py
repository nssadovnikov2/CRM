import uuid
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.integrations.notifications.registry import channel_configuration
from app.modules.appointments.models import Appointment
from app.modules.audit.service import record_audit
from app.modules.customers.models import Customer
from app.modules.iam.models import User
from app.modules.notifications.defaults import ensure_default_templates
from app.modules.notifications.enums import (
    NotificationChannel,
    NotificationEventType,
    NotificationStatus,
)
from app.modules.notifications.models import Notification, NotificationTemplate
from app.modules.notifications.rendering import AVAILABLE_PLACEHOLDERS, full_name
from app.modules.notifications.schemas import (
    ChannelStatusRead,
    NotificationDetailRead,
    NotificationRead,
    NotificationTemplateRead,
    NotificationTemplatesResponse,
    NotificationTemplateUpdate,
)
from app.modules.scheduling.intervals import local_boundary_to_utc

MAX_LIST_RANGE_DAYS = 366


def _now() -> datetime:
    return datetime.now(UTC)


def _validate_list_range(date_from: date | None, date_to: date | None) -> None:
    if date_from is None or date_to is None:
        return
    if date_from > date_to:
        raise ValidationAppError(
            details={
                "fields": [{"path": "date_from", "message": "Дата начала не может быть позже даты окончания"}]
            }
        )
    if (date_to - date_from).days + 1 > MAX_LIST_RANGE_DAYS:
        raise ValidationAppError(
            details={
                "fields": [
                    {
                        "path": "date_to",
                        "message": (
                            f"Диапазон журнала уведомлений не должен превышать {MAX_LIST_RANGE_DAYS} дней"
                        ),
                    }
                ]
            }
        )


def _template_read(template: NotificationTemplate, *, configured: bool) -> NotificationTemplateRead:
    return NotificationTemplateRead(
        id=template.id,
        code=NotificationEventType(template.code),
        channel=NotificationChannel(template.channel),
        subject=template.subject,
        body=template.body,
        is_active=template.is_active,
        channel_configured=configured,
        available_placeholders=list(AVAILABLE_PLACEHOLDERS),
        created_at=template.created_at,
        updated_at=template.updated_at,
    )


async def _recipient_name(session: AsyncSession, notification: Notification) -> str | None:
    if notification.recipient_type == "CUSTOMER" and notification.recipient_customer_id is not None:
        row = (
            await session.execute(
                select(Customer.last_name, Customer.first_name, Customer.middle_name).where(
                    Customer.tenant_id == notification.tenant_id,
                    Customer.id == notification.recipient_customer_id,
                )
            )
        ).first()
        if row is not None:
            return full_name(row[0], row[1], row[2])
    if notification.recipient_user_id is not None:
        return await session.scalar(select(User.full_name).where(User.id == notification.recipient_user_id))
    return None


async def _detail(session: AsyncSession, notification: Notification) -> NotificationDetailRead:
    base = NotificationRead.model_validate(notification).model_dump()
    return NotificationDetailRead(
        **base,
        body=notification.body,
        payload=notification.payload or {},
        last_error=notification.last_error,
        locked_at=notification.locked_at,
        locked_by=notification.locked_by,
        recipient_name=await _recipient_name(session, notification),
    )


async def list_notifications(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    timezone: str,
    status: NotificationStatus | None,
    channel: NotificationChannel | None,
    event_type: NotificationEventType | None,
    appointment_id: uuid.UUID | None,
    customer_id: uuid.UUID | None,
    date_from: date | None,
    date_to: date | None,
    page: int,
    page_size: int,
) -> tuple[list[NotificationRead], int]:
    _validate_list_range(date_from, date_to)
    conditions: list[ColumnElement[bool]] = [Notification.tenant_id == tenant_id]
    if status is not None:
        conditions.append(Notification.status == status.value)
    if channel is not None:
        conditions.append(Notification.channel == channel.value)
    if event_type is not None:
        conditions.append(Notification.event_type == event_type.value)
    if appointment_id is not None:
        conditions.append(Notification.appointment_id == appointment_id)
    if customer_id is not None:
        conditions.append(
            Notification.appointment_id.in_(
                select(Appointment.id).where(
                    Appointment.tenant_id == tenant_id, Appointment.customer_id == customer_id
                )
            )
        )
    tz = ZoneInfo(timezone)
    if date_from is not None:
        conditions.append(Notification.created_at >= local_boundary_to_utc(date_from, 0, tz))
    if date_to is not None:
        conditions.append(Notification.created_at < local_boundary_to_utc(date_to + timedelta(days=1), 0, tz))

    total = int(await session.scalar(select(func.count()).select_from(Notification).where(*conditions)) or 0)
    rows = (
        await session.scalars(
            select(Notification)
            .where(*conditions)
            .order_by(Notification.created_at.desc(), Notification.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return [NotificationRead.model_validate(item) for item in rows], total


async def get_notification_detail(
    session: AsyncSession, *, tenant_id: uuid.UUID, notification_id: uuid.UUID
) -> NotificationDetailRead:
    notification = await session.scalar(
        select(Notification).where(Notification.tenant_id == tenant_id, Notification.id == notification_id)
    )
    if notification is None:
        raise NotFoundError("Уведомление не найдено")
    return await _detail(session, notification)


async def retry_notification(
    session: AsyncSession, *, tenant_id: uuid.UUID, notification_id: uuid.UUID
) -> NotificationDetailRead:
    notification = await session.scalar(
        select(Notification)
        .where(Notification.tenant_id == tenant_id, Notification.id == notification_id)
        .with_for_update()
    )
    if notification is None:
        raise NotFoundError("Уведомление не найдено")
    if notification.status != NotificationStatus.FAILED.value:
        raise ConflictError(
            "Повторить можно только неудачное уведомление",
            code="INVALID_STATUS_TRANSITION",
            details={"from_status": notification.status, "to_status": NotificationStatus.PENDING.value},
        )
    notification.status = NotificationStatus.PENDING.value
    notification.attempts = 0
    notification.next_attempt_at = None
    notification.locked_at = None
    notification.locked_by = None
    await session.commit()
    await session.refresh(notification)
    return await _detail(session, notification)


async def list_templates(session: AsyncSession, *, tenant_id: uuid.UUID) -> NotificationTemplatesResponse:
    await ensure_default_templates(session, tenant_id)
    await session.commit()
    templates = (
        await session.scalars(
            select(NotificationTemplate)
            .where(NotificationTemplate.tenant_id == tenant_id)
            .order_by(NotificationTemplate.code.asc(), NotificationTemplate.channel.asc())
        )
    ).all()
    configured = channel_configuration()
    return NotificationTemplatesResponse(
        items=[
            _template_read(template, configured=configured.get(template.channel, False))
            for template in templates
        ],
        available_placeholders=list(AVAILABLE_PLACEHOLDERS),
        channels=[
            ChannelStatusRead(channel=channel, configured=configured.get(channel.value, False))
            for channel in NotificationChannel
        ],
    )


async def update_template(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    template_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    data: NotificationTemplateUpdate,
    request_id: str | None,
    ip_address: str | None,
) -> NotificationTemplateRead:
    template = await session.scalar(
        select(NotificationTemplate).where(
            NotificationTemplate.tenant_id == tenant_id, NotificationTemplate.id == template_id
        )
    )
    if template is None:
        raise NotFoundError("Шаблон уведомления не найден")

    fields = data.model_dump(exclude_unset=True)
    changes: dict[str, dict[str, object]] = {}
    for key, new_value in fields.items():
        old_value = getattr(template, key)
        if old_value != new_value:
            changes[key] = {"from": old_value, "to": new_value}

    if changes:
        for key, change in changes.items():
            setattr(template, key, change["to"])
        record_audit(
            session,
            tenant_id=tenant_id,
            actor_user_id=actor_user_id,
            action="NOTIFICATION_TEMPLATE_UPDATED",
            entity_type="notification_template",
            entity_id=template.id,
            summary=f"Изменён шаблон уведомления {template.code} ({template.channel})",
            changes=changes,
            request_id=request_id,
            ip_address=ip_address,
        )
        await session.commit()
        await session.refresh(template)
    configured = channel_configuration().get(template.channel, False)
    return _template_read(template, configured=configured)


def _my_notifications_conditions(*, tenant_id: uuid.UUID, user_id: uuid.UUID) -> list[ColumnElement[bool]]:
    return [
        Notification.tenant_id == tenant_id,
        Notification.channel == NotificationChannel.IN_APP.value,
        Notification.recipient_user_id == user_id,
        Notification.status != NotificationStatus.CANCELLED.value,
    ]


async def list_my_notifications(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    unread_only: bool,
    page: int,
    page_size: int,
) -> tuple[list[NotificationRead], int, int]:
    conditions = _my_notifications_conditions(tenant_id=tenant_id, user_id=user_id)
    unread_count = int(
        await session.scalar(
            select(func.count()).select_from(Notification).where(*conditions, Notification.read_at.is_(None))
        )
        or 0
    )
    list_conditions = [*conditions]
    if unread_only:
        list_conditions.append(Notification.read_at.is_(None))
    total = int(
        await session.scalar(select(func.count()).select_from(Notification).where(*list_conditions)) or 0
    )
    rows = (
        await session.scalars(
            select(Notification)
            .where(*list_conditions)
            .order_by(Notification.created_at.desc(), Notification.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return [NotificationRead.model_validate(item) for item in rows], total, unread_count


async def mark_notification_read(
    session: AsyncSession, *, tenant_id: uuid.UUID, user_id: uuid.UUID, notification_id: uuid.UUID
) -> NotificationRead:
    conditions = _my_notifications_conditions(tenant_id=tenant_id, user_id=user_id)
    notification = await session.scalar(
        select(Notification).where(*conditions, Notification.id == notification_id).with_for_update()
    )
    if notification is None:
        raise NotFoundError("Уведомление не найдено")
    if notification.read_at is None:
        notification.read_at = _now()
        await session.commit()
        await session.refresh(notification)
    return NotificationRead.model_validate(notification)


async def mark_all_notifications_read(
    session: AsyncSession, *, tenant_id: uuid.UUID, user_id: uuid.UUID
) -> int:
    conditions = _my_notifications_conditions(tenant_id=tenant_id, user_id=user_id)
    result = await session.execute(
        update(Notification)
        .where(*conditions, Notification.read_at.is_(None))
        .values(read_at=_now())
        .execution_options(synchronize_session=False)
    )
    await session.commit()
    return int(getattr(result, "rowcount", 0) or 0)
