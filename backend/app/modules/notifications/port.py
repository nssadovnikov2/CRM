"""Implementation of the appointment notification port.

The appointment service calls these methods inside its transaction. Only rows
in ``notifications`` are written here (journal + delivery queue); actual
delivery happens asynchronously in the notification worker.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.appointments.enums import AppointmentStatus
from app.modules.appointments.models import Appointment, AppointmentEvent
from app.modules.customers.models import Customer
from app.modules.employees.models import Employee
from app.modules.iam.enums import Role
from app.modules.iam.models import TenantMembership, User
from app.modules.notifications.defaults import CUSTOMER_EVENT_CHANNELS
from app.modules.notifications.enums import (
    NotificationChannel,
    NotificationEventType,
    NotificationStatus,
    RecipientType,
)
from app.modules.notifications.models import Notification, NotificationTemplate
from app.modules.notifications.rendering import (
    format_local_datetime,
    full_name,
    render_template,
)
from app.modules.tenants.models import Tenant


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class _Context:
    tenant: Tenant
    customer: Customer
    employee: Employee
    customer_user_id: uuid.UUID | None
    placeholders: dict[str, str]


async def _load_context(session: AsyncSession, appointment: Appointment) -> _Context:
    tenant = await session.scalar(select(Tenant).where(Tenant.id == appointment.tenant_id))
    customer = await session.scalar(
        select(Customer).where(
            Customer.tenant_id == appointment.tenant_id,
            Customer.id == appointment.customer_id,
        )
    )
    employee = await session.scalar(
        select(Employee).where(
            Employee.tenant_id == appointment.tenant_id,
            Employee.id == appointment.employee_id,
        )
    )
    if tenant is None or customer is None or employee is None:
        raise RuntimeError("Appointment references missing tenant, customer or employee")

    customer_user_id = await session.scalar(
        select(TenantMembership.user_id)
        .join(User, User.id == TenantMembership.user_id)
        .where(
            TenantMembership.tenant_id == appointment.tenant_id,
            TenantMembership.customer_id == customer.id,
            TenantMembership.role == Role.CUSTOMER.value,
            TenantMembership.is_active.is_(True),
            User.is_active.is_(True),
        )
        .limit(1)
    )
    placeholders = {
        "customer_name": full_name(customer.last_name, customer.first_name, customer.middle_name),
        "service_name": appointment.service_name,
        "starts_at_local": format_local_datetime(appointment.starts_at, tenant.timezone),
        "organization_name": tenant.name,
        "employee_name": full_name(employee.last_name, employee.first_name, employee.middle_name),
    }
    return _Context(
        tenant=tenant,
        customer=customer,
        employee=employee,
        customer_user_id=customer_user_id,
        placeholders=placeholders,
    )


async def _get_active_template(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    code: NotificationEventType,
    channel: NotificationChannel,
) -> NotificationTemplate | None:
    return await session.scalar(
        select(NotificationTemplate).where(
            NotificationTemplate.tenant_id == tenant_id,
            NotificationTemplate.code == code.value,
            NotificationTemplate.channel == channel.value,
            NotificationTemplate.is_active.is_(True),
        )
    )


async def _create_notification(
    session: AsyncSession,
    *,
    appointment: Appointment,
    context: _Context,
    code: NotificationEventType,
    channel: NotificationChannel,
    recipient_type: RecipientType,
    recipient_user_id: uuid.UUID | None,
    recipient_customer_id: uuid.UUID | None,
    recipient_address: str | None,
    dedupe_key: str,
    scheduled_for: datetime,
) -> Notification | None:
    template = await _get_active_template(session, tenant_id=context.tenant.id, code=code, channel=channel)
    if template is None:
        return None

    existing = await session.scalar(
        select(Notification.id).where(
            Notification.tenant_id == context.tenant.id,
            Notification.dedupe_key == dedupe_key,
        )
    )
    if existing is not None:
        return None

    subject = render_template(template.subject, context.placeholders).strip()[:255]
    body = render_template(template.body, context.placeholders).strip()
    payload: dict[str, Any] = {
        "event_type": code.value,
        "appointment_id": str(appointment.id),
        "customer_id": str(appointment.customer_id),
        "employee_id": str(appointment.employee_id),
        "service_id": str(appointment.service_id),
        "service_name": appointment.service_name,
        "starts_at": appointment.starts_at.astimezone(UTC).isoformat().replace("+00:00", "Z"),
        **context.placeholders,
    }
    notification = Notification(
        tenant_id=context.tenant.id,
        template_id=template.id,
        appointment_id=appointment.id,
        channel=channel.value,
        event_type=code.value,
        recipient_type=recipient_type.value,
        recipient_user_id=recipient_user_id,
        recipient_customer_id=recipient_customer_id,
        recipient_address=recipient_address,
        subject=subject,
        body=body,
        payload=payload,
        scheduled_for=scheduled_for,
        status=NotificationStatus.PENDING.value,
        attempts=0,
        dedupe_key=dedupe_key,
    )
    session.add(notification)
    await session.flush()
    return notification


def _customer_dedupe_key(
    *,
    appointment_id: uuid.UUID,
    short: str,
    channel: NotificationChannel,
    recipient_ref: str,
    revision: int,
    reminder_hours: int | None = None,
) -> str:
    if short == "reminder":
        base = (
            f"appointment:{appointment_id}:reminder:{reminder_hours}:{channel.value.lower()}:{recipient_ref}"
        )
    else:
        base = f"appointment:{appointment_id}:{short}:{channel.value.lower()}:{recipient_ref}"
    if revision > 1:
        return f"{base}:rev{revision}"
    return base


async def _schedule_customer_event(
    session: AsyncSession,
    *,
    appointment: Appointment,
    context: _Context,
    code: NotificationEventType,
    short: str,
    scheduled_for: datetime,
    revision: int = 1,
) -> None:
    for channel in CUSTOMER_EVENT_CHANNELS:
        if channel == NotificationChannel.EMAIL:
            email = context.customer.email
            if not email:
                continue
            dedupe_key = _customer_dedupe_key(
                appointment_id=appointment.id,
                short=short,
                channel=channel,
                recipient_ref=f"customer:{context.customer.id}",
                revision=revision,
            )
            await _create_notification(
                session,
                appointment=appointment,
                context=context,
                code=code,
                channel=channel,
                recipient_type=RecipientType.CUSTOMER,
                recipient_user_id=None,
                recipient_customer_id=context.customer.id,
                recipient_address=email,
                dedupe_key=dedupe_key,
                scheduled_for=scheduled_for,
            )
        elif channel == NotificationChannel.IN_APP:
            user_id = context.customer_user_id
            if user_id is None:
                continue
            dedupe_key = _customer_dedupe_key(
                appointment_id=appointment.id,
                short=short,
                channel=channel,
                recipient_ref=f"user:{user_id}",
                revision=revision,
            )
            await _create_notification(
                session,
                appointment=appointment,
                context=context,
                code=code,
                channel=channel,
                recipient_type=RecipientType.CUSTOMER,
                recipient_user_id=user_id,
                recipient_customer_id=context.customer.id,
                recipient_address=None,
                dedupe_key=dedupe_key,
                scheduled_for=scheduled_for,
            )


async def _schedule_reminder(
    session: AsyncSession,
    *,
    appointment: Appointment,
    context: _Context,
    revision: int,
) -> None:
    hours = context.tenant.reminder_hours_before
    remind_at = appointment.starts_at - timedelta(hours=hours)
    if remind_at <= _now():
        return
    for channel in CUSTOMER_EVENT_CHANNELS:
        if channel == NotificationChannel.EMAIL:
            email = context.customer.email
            if not email:
                continue
            dedupe_key = _customer_dedupe_key(
                appointment_id=appointment.id,
                short="reminder",
                channel=channel,
                recipient_ref=f"customer:{context.customer.id}",
                revision=revision,
                reminder_hours=hours,
            )
            await _create_notification(
                session,
                appointment=appointment,
                context=context,
                code=NotificationEventType.APPOINTMENT_REMINDER,
                channel=channel,
                recipient_type=RecipientType.CUSTOMER,
                recipient_user_id=None,
                recipient_customer_id=context.customer.id,
                recipient_address=email,
                dedupe_key=dedupe_key,
                scheduled_for=remind_at,
            )
        elif channel == NotificationChannel.IN_APP:
            user_id = context.customer_user_id
            if user_id is None:
                continue
            dedupe_key = _customer_dedupe_key(
                appointment_id=appointment.id,
                short="reminder",
                channel=channel,
                recipient_ref=f"user:{user_id}",
                revision=revision,
                reminder_hours=hours,
            )
            await _create_notification(
                session,
                appointment=appointment,
                context=context,
                code=NotificationEventType.APPOINTMENT_REMINDER,
                channel=channel,
                recipient_type=RecipientType.CUSTOMER,
                recipient_user_id=user_id,
                recipient_customer_id=context.customer.id,
                recipient_address=None,
                dedupe_key=dedupe_key,
                scheduled_for=remind_at,
            )


async def _schedule_staff_new(
    session: AsyncSession,
    *,
    appointment: Appointment,
    context: _Context,
    actor_user_id: uuid.UUID,
) -> None:
    now = _now()
    employee_user_id = await session.scalar(
        select(TenantMembership.user_id)
        .join(User, User.id == TenantMembership.user_id)
        .where(
            TenantMembership.tenant_id == context.tenant.id,
            TenantMembership.employee_id == appointment.employee_id,
            TenantMembership.role == Role.EMPLOYEE.value,
            TenantMembership.is_active.is_(True),
            User.is_active.is_(True),
        )
        .limit(1)
    )
    admin_user_ids = (
        await session.scalars(
            select(TenantMembership.user_id)
            .join(User, User.id == TenantMembership.user_id)
            .where(
                TenantMembership.tenant_id == context.tenant.id,
                TenantMembership.role == Role.ADMIN.value,
                TenantMembership.is_active.is_(True),
                User.is_active.is_(True),
            )
            .order_by(TenantMembership.created_at.asc(), TenantMembership.user_id.asc())
        )
    ).all()

    recipients: list[tuple[str, uuid.UUID]] = []
    if employee_user_id is not None:
        recipients.append(("employee", employee_user_id))
    recipients.extend(("admin", admin_id) for admin_id in admin_user_ids)

    seen: set[uuid.UUID] = set()
    for label, user_id in recipients:
        if user_id == actor_user_id or user_id in seen:
            continue
        seen.add(user_id)
        await _create_notification(
            session,
            appointment=appointment,
            context=context,
            code=NotificationEventType.STAFF_NEW_APPOINTMENT,
            channel=NotificationChannel.IN_APP,
            recipient_type=RecipientType.USER,
            recipient_user_id=user_id,
            recipient_customer_id=None,
            recipient_address=None,
            dedupe_key=f"appointment:{appointment.id}:booked:{label}:{user_id}",
            scheduled_for=now,
        )


async def _cancel_pending(session: AsyncSession, *, tenant_id: uuid.UUID, appointment_id: uuid.UUID) -> None:
    await session.execute(
        update(Notification)
        .where(
            Notification.tenant_id == tenant_id,
            Notification.appointment_id == appointment_id,
            Notification.status == NotificationStatus.PENDING.value,
        )
        .values(status=NotificationStatus.CANCELLED.value)
        .execution_options(synchronize_session=False)
    )


async def _event_revision(session: AsyncSession, appointment: Appointment) -> int:
    count = await session.scalar(
        select(func.count())
        .select_from(AppointmentEvent)
        .where(
            AppointmentEvent.tenant_id == appointment.tenant_id,
            AppointmentEvent.appointment_id == appointment.id,
        )
    )
    return max(int(count or 0), 2)


class AppointmentNotificationPort:
    async def on_appointment_created(
        self,
        session: AsyncSession,
        *,
        appointment: Appointment,
        actor_user_id: uuid.UUID,
    ) -> None:
        context = await _load_context(session, appointment)
        await _schedule_customer_event(
            session,
            appointment=appointment,
            context=context,
            code=NotificationEventType.APPOINTMENT_BOOKED,
            short="booked",
            scheduled_for=_now(),
        )
        await _schedule_staff_new(
            session, appointment=appointment, context=context, actor_user_id=actor_user_id
        )
        await _schedule_reminder(session, appointment=appointment, context=context, revision=1)

    async def on_appointment_updated(
        self,
        session: AsyncSession,
        *,
        appointment: Appointment,
        actor_user_id: uuid.UUID,
        rescheduled: bool,
        changes: dict[str, Any],
    ) -> None:
        material = rescheduled or any(key in changes for key in ("starts_at", "service_id", "employee_id"))
        if not material:
            return
        context = await _load_context(session, appointment)
        await _cancel_pending(session, tenant_id=appointment.tenant_id, appointment_id=appointment.id)
        revision = await _event_revision(session, appointment)
        await _schedule_customer_event(
            session,
            appointment=appointment,
            context=context,
            code=NotificationEventType.APPOINTMENT_RESCHEDULED,
            short="rescheduled",
            scheduled_for=_now(),
            revision=revision,
        )
        await _schedule_reminder(session, appointment=appointment, context=context, revision=revision)

    async def on_appointment_status_changed(
        self,
        session: AsyncSession,
        *,
        appointment: Appointment,
        actor_user_id: uuid.UUID,
        from_status: str,
        to_status: str,
        comment: str | None,
    ) -> None:
        context = await _load_context(session, appointment)
        if to_status == AppointmentStatus.CONFIRMED.value:
            await _schedule_customer_event(
                session,
                appointment=appointment,
                context=context,
                code=NotificationEventType.APPOINTMENT_CONFIRMED,
                short="confirmed",
                scheduled_for=_now(),
            )
        elif to_status == AppointmentStatus.CANCELLED.value:
            await _cancel_pending(session, tenant_id=appointment.tenant_id, appointment_id=appointment.id)
            await _schedule_customer_event(
                session,
                appointment=appointment,
                context=context,
                code=NotificationEventType.APPOINTMENT_CANCELLED,
                short="cancelled",
                scheduled_for=_now(),
            )
        elif to_status == AppointmentStatus.COMPLETED.value:
            await _cancel_pending(session, tenant_id=appointment.tenant_id, appointment_id=appointment.id)
            await _schedule_customer_event(
                session,
                appointment=appointment,
                context=context,
                code=NotificationEventType.APPOINTMENT_COMPLETED,
                short="completed",
                scheduled_for=_now(),
            )
        elif to_status == AppointmentStatus.NO_SHOW.value:
            await _cancel_pending(session, tenant_id=appointment.tenant_id, appointment_id=appointment.id)
