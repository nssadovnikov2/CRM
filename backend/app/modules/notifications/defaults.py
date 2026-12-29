"""Default notification templates seeded for every organization."""

import uuid
from dataclasses import dataclass

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.notifications.enums import NotificationChannel, NotificationEventType
from app.modules.notifications.models import NotificationTemplate


@dataclass(frozen=True)
class DefaultTemplate:
    code: NotificationEventType
    channel: NotificationChannel
    subject: str
    body: str


DEFAULT_TEMPLATES: tuple[DefaultTemplate, ...] = (
    DefaultTemplate(
        code=NotificationEventType.APPOINTMENT_BOOKED,
        channel=NotificationChannel.EMAIL,
        subject="Запись создана — {{service_name}}",
        body=(
            "Здравствуйте, {{customer_name}}!\n\n"
            "Вы записаны в «{{organization_name}}» на услугу «{{service_name}}».\n"
            "Специалист: {{employee_name}}.\n"
            "Дата и время: {{starts_at_local}}.\n\n"
            "Если планы изменятся, пожалуйста, свяжитесь с администратором."
        ),
    ),
    DefaultTemplate(
        code=NotificationEventType.APPOINTMENT_BOOKED,
        channel=NotificationChannel.IN_APP,
        subject="Запись создана",
        body=(
            "{{customer_name}}, вы записаны на «{{service_name}}» — {{starts_at_local}}. "
            "Специалист: {{employee_name}}."
        ),
    ),
    DefaultTemplate(
        code=NotificationEventType.APPOINTMENT_CONFIRMED,
        channel=NotificationChannel.EMAIL,
        subject="Запись подтверждена — {{service_name}}",
        body=(
            "Здравствуйте, {{customer_name}}!\n\n"
            "Ваша запись на услугу «{{service_name}}» в «{{organization_name}}» подтверждена.\n"
            "Специалист: {{employee_name}}.\n"
            "Дата и время: {{starts_at_local}}."
        ),
    ),
    DefaultTemplate(
        code=NotificationEventType.APPOINTMENT_CONFIRMED,
        channel=NotificationChannel.IN_APP,
        subject="Запись подтверждена",
        body="Ваша запись на «{{service_name}}» подтверждена: {{starts_at_local}}, {{employee_name}}.",
    ),
    DefaultTemplate(
        code=NotificationEventType.APPOINTMENT_CANCELLED,
        channel=NotificationChannel.EMAIL,
        subject="Запись отменена — {{service_name}}",
        body=(
            "Здравствуйте, {{customer_name}}!\n\n"
            "Ваша запись на услугу «{{service_name}}» ({{starts_at_local}}) "
            "в «{{organization_name}}» отменена."
        ),
    ),
    DefaultTemplate(
        code=NotificationEventType.APPOINTMENT_CANCELLED,
        channel=NotificationChannel.IN_APP,
        subject="Запись отменена",
        body="Запись на «{{service_name}}» ({{starts_at_local}}) отменена.",
    ),
    DefaultTemplate(
        code=NotificationEventType.APPOINTMENT_RESCHEDULED,
        channel=NotificationChannel.EMAIL,
        subject="Запись перенесена — {{service_name}}",
        body=(
            "Здравствуйте, {{customer_name}}!\n\n"
            "Ваша запись на услугу «{{service_name}}» перенесена.\n"
            "Новые дата и время: {{starts_at_local}}.\n"
            "Специалист: {{employee_name}}.\n"
            "Организация: {{organization_name}}."
        ),
    ),
    DefaultTemplate(
        code=NotificationEventType.APPOINTMENT_RESCHEDULED,
        channel=NotificationChannel.IN_APP,
        subject="Запись перенесена",
        body="Запись на «{{service_name}}» перенесена на {{starts_at_local}} ({{employee_name}}).",
    ),
    DefaultTemplate(
        code=NotificationEventType.APPOINTMENT_REMINDER,
        channel=NotificationChannel.EMAIL,
        subject="Напоминание о записи — {{service_name}}",
        body=(
            "Здравствуйте, {{customer_name}}!\n\n"
            "Напоминаем о записи в «{{organization_name}}» на услугу «{{service_name}}».\n"
            "Дата и время: {{starts_at_local}}.\n"
            "Специалист: {{employee_name}}."
        ),
    ),
    DefaultTemplate(
        code=NotificationEventType.APPOINTMENT_REMINDER,
        channel=NotificationChannel.IN_APP,
        subject="Напоминание о записи",
        body="Напоминаем: «{{service_name}}» — {{starts_at_local}}, специалист {{employee_name}}.",
    ),
    DefaultTemplate(
        code=NotificationEventType.APPOINTMENT_COMPLETED,
        channel=NotificationChannel.EMAIL,
        subject="Спасибо за визит — {{organization_name}}",
        body=(
            "Здравствуйте, {{customer_name}}!\n\n"
            "Спасибо, что посетили «{{organization_name}}». Будем рады видеть вас снова!"
        ),
    ),
    DefaultTemplate(
        code=NotificationEventType.APPOINTMENT_COMPLETED,
        channel=NotificationChannel.IN_APP,
        subject="Спасибо за визит",
        body="Спасибо, что посетили «{{organization_name}}»! Будем рады видеть вас снова.",
    ),
    DefaultTemplate(
        code=NotificationEventType.STAFF_NEW_APPOINTMENT,
        channel=NotificationChannel.IN_APP,
        subject="Новая запись",
        body=(
            "Новая запись: {{customer_name}} — «{{service_name}}», {{starts_at_local}}. "
            "Специалист: {{employee_name}}."
        ),
    ),
)

DEFAULT_TEMPLATE_CHANNELS: dict[NotificationEventType, tuple[NotificationChannel, ...]] = {
    NotificationEventType.APPOINTMENT_BOOKED: (NotificationChannel.EMAIL, NotificationChannel.IN_APP),
    NotificationEventType.APPOINTMENT_CONFIRMED: (NotificationChannel.EMAIL, NotificationChannel.IN_APP),
    NotificationEventType.APPOINTMENT_CANCELLED: (NotificationChannel.EMAIL, NotificationChannel.IN_APP),
    NotificationEventType.APPOINTMENT_RESCHEDULED: (NotificationChannel.EMAIL, NotificationChannel.IN_APP),
    NotificationEventType.APPOINTMENT_REMINDER: (NotificationChannel.EMAIL, NotificationChannel.IN_APP),
    NotificationEventType.APPOINTMENT_COMPLETED: (NotificationChannel.EMAIL, NotificationChannel.IN_APP),
    NotificationEventType.STAFF_NEW_APPOINTMENT: (NotificationChannel.IN_APP,),
}

CUSTOMER_EVENT_CHANNELS: tuple[NotificationChannel, ...] = (
    NotificationChannel.EMAIL,
    NotificationChannel.IN_APP,
)


async def ensure_default_templates(session: AsyncSession, tenant_id: uuid.UUID) -> None:
    """Idempotently create the default template set for an organization."""
    rows = [
        {
            "id": uuid.uuid4(),
            "tenant_id": tenant_id,
            "code": item.code.value,
            "channel": item.channel.value,
            "subject": item.subject,
            "body": item.body,
            "is_active": True,
        }
        for item in DEFAULT_TEMPLATES
    ]
    stmt = (
        pg_insert(NotificationTemplate)
        .values(rows)
        .on_conflict_do_nothing(index_elements=["tenant_id", "code", "channel"])
    )
    await session.execute(stmt)
