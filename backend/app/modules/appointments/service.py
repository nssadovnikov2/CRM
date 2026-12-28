import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal, NoReturn
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, ForbiddenError, NotFoundError, ValidationAppError
from app.core.text import like_pattern
from app.modules.appointments import lifecycle
from app.modules.appointments.enums import (
    AppointmentAction,
    AppointmentEventType,
    AppointmentStatus,
    DiscountType,
    PaymentStatus,
)
from app.modules.appointments.models import Appointment, AppointmentEvent
from app.modules.appointments.notifications_port import notification_port
from app.modules.appointments.payments_port import PaymentTotals, load_payment_totals
from app.modules.appointments.pricing import (
    PricingResult,
    calculate_pricing,
    derive_payment_summary,
)
from app.modules.appointments.schemas import (
    AppointmentCancelRequest,
    AppointmentCreate,
    AppointmentCustomerRead,
    AppointmentEmployeeRead,
    AppointmentEventRead,
    AppointmentNoShowRequest,
    AppointmentRead,
    AppointmentUpdate,
    PaymentSummaryRead,
)
from app.modules.audit.service import jsonable, record_audit
from app.modules.catalog.models import Service
from app.modules.customers.models import Customer
from app.modules.employees.models import Employee
from app.modules.scheduling.intervals import local_boundary_to_utc
from app.modules.scheduling.service import ensure_slot_bookable
from app.modules.tenants.models import Tenant

MAX_LIST_RANGE_DAYS = 366
ACTIVE_STATUSES = (AppointmentStatus.BOOKED.value, AppointmentStatus.CONFIRMED.value)


def _now() -> datetime:
    return datetime.now(UTC)


def _field_error(field: str, message: str) -> ValidationAppError:
    return ValidationAppError(details={"fields": [{"path": field, "message": message}]})


def _iso_utc(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _local_label(value: datetime, tz: ZoneInfo) -> str:
    return value.astimezone(tz).strftime("%d.%m.%Y %H:%M")


def _is_slot_conflict(exc: IntegrityError) -> bool:
    orig = exc.orig
    for candidate in (orig, getattr(orig, "__cause__", None)):
        if getattr(candidate, "sqlstate", None) == "23P01":
            return True
    text = f"{exc}"
    return "appointments_no_overlap" in text or "23P01" in text


def _raise_slot_conflict(*, employee_id: uuid.UUID, starts_at: datetime, ends_at: datetime) -> NoReturn:
    raise ConflictError(
        "Выбранное время уже занято",
        code="APPOINTMENT_SLOT_CONFLICT",
        details={
            "employee_id": str(employee_id),
            "starts_at": _iso_utc(starts_at),
            "ends_at": _iso_utc(ends_at),
        },
    )


def _compute_pricing(base_price_minor: int, discount_type: str, discount_value: int) -> PricingResult:
    try:
        return calculate_pricing(base_price_minor, discount_type, discount_value)
    except ValueError as exc:
        raise ValidationAppError(
            details={"fields": [{"path": "discount.value", "message": str(exc)}]}
        ) from exc


# ---------------------------------------------------------------------------
# Loading helpers
# ---------------------------------------------------------------------------


async def _get_appointment(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    appointment_id: uuid.UUID,
    for_update: bool = False,
) -> Appointment:
    stmt = select(Appointment).where(Appointment.tenant_id == tenant_id, Appointment.id == appointment_id)
    if for_update:
        stmt = stmt.with_for_update()
    appointment = await session.scalar(stmt)
    if appointment is None:
        raise NotFoundError("Запись не найдена")
    return appointment


def _check_employee_scope(
    appointment: Appointment, *, is_admin: bool, actor_employee_id: uuid.UUID | None
) -> None:
    if not is_admin and appointment.employee_id != actor_employee_id:
        raise ForbiddenError("Сотрудник может работать только со своими записями")


async def _get_authorized_appointment(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    appointment_id: uuid.UUID,
    is_admin: bool,
    actor_employee_id: uuid.UUID | None,
    for_update: bool = False,
) -> Appointment:
    appointment = await _get_appointment(
        session, tenant_id=tenant_id, appointment_id=appointment_id, for_update=for_update
    )
    _check_employee_scope(appointment, is_admin=is_admin, actor_employee_id=actor_employee_id)
    return appointment


async def _get_customer(session: AsyncSession, *, tenant_id: uuid.UUID, customer_id: uuid.UUID) -> Customer:
    customer = await session.scalar(
        select(Customer).where(Customer.tenant_id == tenant_id, Customer.id == customer_id)
    )
    if customer is None:
        raise NotFoundError("Клиент не найден")
    return customer


async def _get_service(session: AsyncSession, *, tenant_id: uuid.UUID, service_id: uuid.UUID) -> Service:
    service = await session.scalar(
        select(Service).where(Service.tenant_id == tenant_id, Service.id == service_id)
    )
    if service is None:
        raise NotFoundError("Услуга не найдена")
    return service


async def _get_employee(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    employee_id: uuid.UUID,
    for_update: bool = False,
) -> Employee:
    stmt = select(Employee).where(Employee.tenant_id == tenant_id, Employee.id == employee_id)
    if for_update:
        stmt = stmt.with_for_update()
    employee = await session.scalar(stmt)
    if employee is None:
        raise NotFoundError("Сотрудник не найден")
    return employee


def _add_event(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    appointment_id: uuid.UUID,
    actor_user_id: uuid.UUID | None,
    event_type: AppointmentEventType,
    from_status: str | None,
    to_status: str | None,
    comment: str | None = None,
    changes: dict[str, Any] | None = None,
) -> AppointmentEvent:
    event = AppointmentEvent(
        tenant_id=tenant_id,
        appointment_id=appointment_id,
        actor_user_id=actor_user_id,
        type=event_type.value,
        from_status=from_status,
        to_status=to_status,
        comment=comment,
        changes=jsonable(changes) if changes is not None else None,
    )
    session.add(event)
    return event


def _to_read(
    appointment: Appointment,
    customer: Customer,
    employee: Employee,
    totals: PaymentTotals,
    *,
    now: datetime,
) -> AppointmentRead:
    summary = derive_payment_summary(appointment.total_due_minor, totals.paid_minor, totals.refunded_minor)
    return AppointmentRead(
        id=appointment.id,
        status=AppointmentStatus(appointment.status),
        starts_at=appointment.starts_at,
        ends_at=appointment.ends_at,
        blocked_start_at=appointment.blocked_start_at,
        blocked_end_at=appointment.blocked_end_at,
        customer_id=appointment.customer_id,
        employee_id=appointment.employee_id,
        service_id=appointment.service_id,
        customer=AppointmentCustomerRead.model_validate(customer),
        employee=AppointmentEmployeeRead.model_validate(employee),
        service_name=appointment.service_name,
        duration_minutes=appointment.duration_minutes,
        buffer_before_minutes=appointment.buffer_before_minutes,
        buffer_after_minutes=appointment.buffer_after_minutes,
        base_price_minor=appointment.base_price_minor,
        currency=appointment.currency,
        discount_type=DiscountType(appointment.discount_type),
        discount_value=appointment.discount_value,
        discount_amount_minor=appointment.discount_amount_minor,
        total_due_minor=appointment.total_due_minor,
        client_comment=appointment.client_comment,
        internal_note=appointment.internal_note,
        cancellation_reason=appointment.cancellation_reason,
        cancelled_at=appointment.cancelled_at,
        cancelled_by_user_id=appointment.cancelled_by_user_id,
        created_by_user_id=appointment.created_by_user_id,
        updated_by_user_id=appointment.updated_by_user_id,
        created_at=appointment.created_at,
        updated_at=appointment.updated_at,
        payment_summary=PaymentSummaryRead(
            total_due_minor=summary.total_due_minor,
            paid_minor=summary.paid_minor,
            refunded_minor=summary.refunded_minor,
            balance_minor=summary.balance_minor,
            payment_status=PaymentStatus(summary.payment_status),
        ),
        allowed_actions=[
            AppointmentAction(item)
            for item in lifecycle.allowed_actions(
                appointment.status, now=now, starts_at=appointment.starts_at
            )
        ],
    )


async def _read_appointment(
    session: AsyncSession, appointment: Appointment, *, now: datetime | None = None
) -> AppointmentRead:
    customer = await _get_customer(
        session, tenant_id=appointment.tenant_id, customer_id=appointment.customer_id
    )
    employee = await _get_employee(
        session, tenant_id=appointment.tenant_id, employee_id=appointment.employee_id
    )
    totals_map = await load_payment_totals(
        session, tenant_id=appointment.tenant_id, appointment_ids=[appointment.id]
    )
    return _to_read(
        appointment,
        customer,
        employee,
        totals_map.get(appointment.id, PaymentTotals()),
        now=now or _now(),
    )


async def get_appointment_detail(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    appointment_id: uuid.UUID,
    is_admin: bool,
    actor_employee_id: uuid.UUID | None,
) -> AppointmentRead:
    appointment = await _get_authorized_appointment(
        session,
        tenant_id=tenant_id,
        appointment_id=appointment_id,
        is_admin=is_admin,
        actor_employee_id=actor_employee_id,
    )
    return await _read_appointment(session, appointment)


# ---------------------------------------------------------------------------
# List and history
# ---------------------------------------------------------------------------


def _validate_list_range(date_from: date | None, date_to: date | None) -> None:
    if date_from is None or date_to is None:
        return
    if date_from > date_to:
        raise _field_error("date_from", "Дата начала не может быть позже даты окончания")
    if (date_to - date_from).days + 1 > MAX_LIST_RANGE_DAYS:
        raise _field_error(
            "date_to", f"Диапазон списка записей не должен превышать {MAX_LIST_RANGE_DAYS} дней"
        )


async def list_appointments(
    session: AsyncSession,
    *,
    tenant: Tenant,
    is_admin: bool,
    actor_employee_id: uuid.UUID | None,
    date_from: date | None,
    date_to: date | None,
    employee_id: uuid.UUID | None,
    customer_id: uuid.UUID | None,
    service_id: uuid.UUID | None,
    statuses: list[AppointmentStatus] | None,
    q: str | None,
    page: int,
    page_size: int,
    sort: Literal["starts_at", "-starts_at"],
) -> tuple[list[AppointmentRead], int]:
    _validate_list_range(date_from, date_to)
    if not is_admin and actor_employee_id is None:
        return [], 0

    conditions: list[Any] = [Appointment.tenant_id == tenant.id]
    if not is_admin:
        conditions.append(Appointment.employee_id == actor_employee_id)
    if employee_id is not None:
        conditions.append(Appointment.employee_id == employee_id)
    if customer_id is not None:
        conditions.append(Appointment.customer_id == customer_id)
    if service_id is not None:
        conditions.append(Appointment.service_id == service_id)
    if statuses:
        conditions.append(Appointment.status.in_([item.value for item in statuses]))

    tz = ZoneInfo(tenant.timezone)
    if date_from is not None:
        conditions.append(Appointment.starts_at >= local_boundary_to_utc(date_from, 0, tz))
    if date_to is not None:
        conditions.append(Appointment.starts_at < local_boundary_to_utc(date_to + timedelta(days=1), 0, tz))
    if q and q.strip():
        pattern = like_pattern(q.strip())
        full_name = (
            Customer.last_name + " " + Customer.first_name + " " + func.coalesce(Customer.middle_name, "")
        )
        phone_expr = func.coalesce(Customer.phone, "") + " " + func.coalesce(Customer.phone_normalized, "")
        conditions.append(
            or_(
                full_name.ilike(pattern, escape="\\"),
                phone_expr.ilike(pattern, escape="\\"),
                func.coalesce(Customer.email, "").ilike(pattern, escape="\\"),
            )
        )

    customer_join = and_(Customer.tenant_id == Appointment.tenant_id, Customer.id == Appointment.customer_id)
    employee_join = and_(Employee.tenant_id == Appointment.tenant_id, Employee.id == Appointment.employee_id)
    total = int(
        await session.scalar(
            select(func.count()).select_from(Appointment).join(Customer, customer_join).where(*conditions)
        )
        or 0
    )
    order_by = {
        "starts_at": (Appointment.starts_at.asc(), Appointment.id.asc()),
        "-starts_at": (Appointment.starts_at.desc(), Appointment.id.desc()),
    }[sort]
    stmt = (
        select(Appointment, Customer, Employee)
        .join(Customer, customer_join)
        .join(Employee, employee_join)
        .where(*conditions)
        .order_by(*order_by)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    rows = (await session.execute(stmt)).all()
    ids = [row[0].id for row in rows]
    totals_map = await load_payment_totals(session, tenant_id=tenant.id, appointment_ids=ids)
    now = _now()
    items = [
        _to_read(
            appointment,
            customer,
            employee,
            totals_map.get(appointment.id, PaymentTotals()),
            now=now,
        )
        for appointment, customer, employee in rows
    ]
    return items, total


async def list_appointment_events(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    appointment_id: uuid.UUID,
    is_admin: bool,
    actor_employee_id: uuid.UUID | None,
) -> list[AppointmentEventRead]:
    from app.modules.iam.models import User

    await _get_authorized_appointment(
        session,
        tenant_id=tenant_id,
        appointment_id=appointment_id,
        is_admin=is_admin,
        actor_employee_id=actor_employee_id,
    )
    stmt = (
        select(AppointmentEvent, User.full_name)
        .outerjoin(User, User.id == AppointmentEvent.actor_user_id)
        .where(
            AppointmentEvent.tenant_id == tenant_id,
            AppointmentEvent.appointment_id == appointment_id,
        )
        .order_by(AppointmentEvent.created_at.asc(), AppointmentEvent.id.asc())
    )
    rows = (await session.execute(stmt)).all()
    return [
        AppointmentEventRead(
            id=event.id,
            appointment_id=event.appointment_id,
            actor_user_id=event.actor_user_id,
            actor_full_name=actor_full_name,
            type=AppointmentEventType(event.type),
            from_status=AppointmentStatus(event.from_status) if event.from_status else None,
            to_status=AppointmentStatus(event.to_status) if event.to_status else None,
            comment=event.comment,
            changes=event.changes,
            created_at=event.created_at,
        )
        for event, actor_full_name in rows
    ]


# ---------------------------------------------------------------------------
# Creation
# ---------------------------------------------------------------------------


async def create_appointment(
    session: AsyncSession,
    *,
    tenant: Tenant,
    actor_user_id: uuid.UUID,
    is_admin: bool,
    actor_employee_id: uuid.UUID | None,
    data: AppointmentCreate,
    request_id: str | None,
    ip_address: str | None,
) -> AppointmentRead:
    if not is_admin:
        if actor_employee_id != data.employee_id:
            raise ForbiddenError("Сотрудник может создавать записи только к себе")
        if data.discount is not None and data.discount.type != DiscountType.NONE:
            raise ForbiddenError("Сотрудник не может применять скидки")

    current = _now()
    starts_at = data.starts_at.astimezone(UTC)
    customer = await _get_customer(session, tenant_id=tenant.id, customer_id=data.customer_id)
    service = await _get_service(session, tenant_id=tenant.id, service_id=data.service_id)
    employee = await _get_employee(
        session, tenant_id=tenant.id, employee_id=data.employee_id, for_update=True
    )
    await ensure_slot_bookable(
        session,
        tenant=tenant,
        service=service,
        employee=employee,
        starts_at=starts_at,
        now=current,
    )

    if data.discount is not None:
        discount_type = data.discount.type.value
        discount_value = data.discount.value
    else:
        discount_type = DiscountType.NONE.value
        discount_value = 0
    pricing = _compute_pricing(service.price_minor, discount_type, discount_value)

    ends_at = starts_at + timedelta(minutes=service.duration_minutes)
    blocked_start_at = starts_at - timedelta(minutes=service.buffer_before_minutes)
    blocked_end_at = ends_at + timedelta(minutes=service.buffer_after_minutes)
    appointment = Appointment(
        tenant_id=tenant.id,
        customer_id=customer.id,
        employee_id=employee.id,
        service_id=service.id,
        status=AppointmentStatus.BOOKED.value,
        starts_at=starts_at,
        ends_at=ends_at,
        blocked_start_at=blocked_start_at,
        blocked_end_at=blocked_end_at,
        service_name=service.name,
        duration_minutes=service.duration_minutes,
        buffer_before_minutes=service.buffer_before_minutes,
        buffer_after_minutes=service.buffer_after_minutes,
        base_price_minor=service.price_minor,
        currency=service.currency,
        discount_type=pricing.discount_type,
        discount_value=pricing.discount_value,
        discount_amount_minor=pricing.discount_amount_minor,
        total_due_minor=pricing.total_due_minor,
        client_comment=data.client_comment,
        internal_note=data.internal_note,
        created_by_user_id=actor_user_id,
        updated_by_user_id=actor_user_id,
    )
    session.add(appointment)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        if _is_slot_conflict(exc):
            _raise_slot_conflict(employee_id=data.employee_id, starts_at=starts_at, ends_at=ends_at)
        raise

    changes: dict[str, Any] = {
        "status": appointment.status,
        "customer_id": customer.id,
        "employee_id": employee.id,
        "service_id": service.id,
        "service_name": appointment.service_name,
        "starts_at": starts_at,
        "ends_at": ends_at,
        "base_price_minor": appointment.base_price_minor,
        "currency": appointment.currency,
        "discount_type": appointment.discount_type,
        "discount_value": appointment.discount_value,
        "discount_amount_minor": appointment.discount_amount_minor,
        "total_due_minor": appointment.total_due_minor,
    }
    _add_event(
        session,
        tenant_id=tenant.id,
        appointment_id=appointment.id,
        actor_user_id=actor_user_id,
        event_type=AppointmentEventType.CREATED,
        from_status=None,
        to_status=appointment.status,
        changes=changes,
    )
    record_audit(
        session,
        tenant_id=tenant.id,
        actor_user_id=actor_user_id,
        action="APPOINTMENT_CREATED",
        entity_type="appointment",
        entity_id=appointment.id,
        summary=(
            f"Создана запись на услугу «{appointment.service_name}» "
            f"на {_local_label(starts_at, ZoneInfo(tenant.timezone))}"
        ),
        changes=changes,
        request_id=request_id,
        ip_address=ip_address,
    )
    await notification_port.on_appointment_created(
        session, appointment=appointment, actor_user_id=actor_user_id
    )
    await session.commit()
    return await _read_appointment(session, appointment, now=current)


# ---------------------------------------------------------------------------
# Update and reschedule
# ---------------------------------------------------------------------------


async def update_appointment(
    session: AsyncSession,
    *,
    tenant: Tenant,
    appointment_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    is_admin: bool,
    actor_employee_id: uuid.UUID | None,
    data: AppointmentUpdate,
    request_id: str | None,
    ip_address: str | None,
) -> AppointmentRead:
    appointment = await _get_authorized_appointment(
        session,
        tenant_id=tenant.id,
        appointment_id=appointment_id,
        is_admin=is_admin,
        actor_employee_id=actor_employee_id,
        for_update=True,
    )
    fields = data.model_dump(exclude_unset=True)
    if not fields:
        return await _read_appointment(session, appointment)

    if not is_admin:
        if "discount" in fields:
            raise ForbiddenError("Сотрудник не может изменять скидку")
        if "employee_id" in fields and fields["employee_id"] != actor_employee_id:
            raise ForbiddenError("Сотрудник не может назначить запись другому сотруднику")

    if appointment.status not in ACTIVE_STATUSES and any(
        key not in ("client_comment", "internal_note") for key in fields
    ):
        raise ConflictError(
            "Для записи в терминальном статусе можно изменить только комментарии",
            code="INVALID_STATUS_TRANSITION",
            details={"from_status": appointment.status},
        )

    current = _now()
    new_starts_at: datetime = appointment.starts_at
    if "starts_at" in fields:
        new_starts_at = fields["starts_at"].astimezone(UTC)
    new_employee_id: uuid.UUID = appointment.employee_id
    if "employee_id" in fields:
        new_employee_id = fields["employee_id"]
    new_service_id: uuid.UUID = appointment.service_id
    if "service_id" in fields:
        new_service_id = fields["service_id"]

    service_changed = new_service_id != appointment.service_id
    rescheduled = new_starts_at != appointment.starts_at or new_employee_id != appointment.employee_id
    time_affecting = service_changed or rescheduled

    target: dict[str, Any] = {
        "service_id": appointment.service_id,
        "employee_id": appointment.employee_id,
        "starts_at": appointment.starts_at,
        "ends_at": appointment.ends_at,
        "blocked_start_at": appointment.blocked_start_at,
        "blocked_end_at": appointment.blocked_end_at,
        "service_name": appointment.service_name,
        "duration_minutes": appointment.duration_minutes,
        "buffer_before_minutes": appointment.buffer_before_minutes,
        "buffer_after_minutes": appointment.buffer_after_minutes,
        "base_price_minor": appointment.base_price_minor,
        "currency": appointment.currency,
    }

    if time_affecting:
        employee = await _get_employee(
            session, tenant_id=tenant.id, employee_id=new_employee_id, for_update=True
        )
        service = await _get_service(session, tenant_id=tenant.id, service_id=new_service_id)
        await ensure_slot_bookable(
            session,
            tenant=tenant,
            service=service,
            employee=employee,
            starts_at=new_starts_at,
            exclude_appointment_id=appointment.id,
            now=current,
        )
        target["service_id"] = new_service_id
        target["employee_id"] = new_employee_id
        target["starts_at"] = new_starts_at
        if service_changed:
            target["service_name"] = service.name
            target["duration_minutes"] = service.duration_minutes
            target["buffer_before_minutes"] = service.buffer_before_minutes
            target["buffer_after_minutes"] = service.buffer_after_minutes
            target["base_price_minor"] = service.price_minor
            target["currency"] = service.currency
        duration_minutes = int(target["duration_minutes"])
        buffer_before = int(target["buffer_before_minutes"])
        buffer_after = int(target["buffer_after_minutes"])
        target["ends_at"] = new_starts_at + timedelta(minutes=duration_minutes)
        target["blocked_start_at"] = new_starts_at - timedelta(minutes=buffer_before)
        target["blocked_end_at"] = target["ends_at"] + timedelta(minutes=buffer_after)

    if "discount" in fields:
        if data.discount is None:
            target_discount_type = DiscountType.NONE.value
            target_discount_value = 0
        else:
            target_discount_type = data.discount.type.value
            target_discount_value = data.discount.value
    else:
        target_discount_type = appointment.discount_type
        target_discount_value = appointment.discount_value
    pricing = _compute_pricing(int(target["base_price_minor"]), target_discount_type, target_discount_value)
    target["discount_type"] = pricing.discount_type
    target["discount_value"] = pricing.discount_value
    target["discount_amount_minor"] = pricing.discount_amount_minor
    target["total_due_minor"] = pricing.total_due_minor

    total_changed = int(target["total_due_minor"]) != appointment.total_due_minor
    if total_changed or service_changed or "discount" in fields:
        totals_map = await load_payment_totals(session, tenant_id=tenant.id, appointment_ids=[appointment.id])
        totals = totals_map.get(appointment.id, PaymentTotals())
        net_paid = totals.paid_minor - totals.refunded_minor
        if int(target["total_due_minor"]) < net_paid:
            raise ConflictError(
                "Итоговая стоимость не может быть меньше уже оплаченной суммы",
                code="APPOINTMENT_HAS_PAYMENTS",
                details={
                    "net_paid_minor": net_paid,
                    "total_due_minor": int(target["total_due_minor"]),
                },
            )

    if "client_comment" in fields:
        target["client_comment"] = fields["client_comment"]
    if "internal_note" in fields:
        target["internal_note"] = fields["internal_note"]

    changes: dict[str, dict[str, Any]] = {}
    for attr, new_value in target.items():
        old_value = getattr(appointment, attr)
        if old_value != new_value:
            changes[attr] = {"from": old_value, "to": new_value}
    if not changes:
        return await _read_appointment(session, appointment)

    for attr, change in changes.items():
        setattr(appointment, attr, change["to"])
    appointment.updated_by_user_id = actor_user_id

    event_type = AppointmentEventType.RESCHEDULED if rescheduled else AppointmentEventType.UPDATED
    action = "APPOINTMENT_RESCHEDULED" if rescheduled else "APPOINTMENT_UPDATED"
    summary = (
        f"Перенесена запись на услугу «{appointment.service_name}» "
        f"на {_local_label(appointment.starts_at, ZoneInfo(tenant.timezone))}"
        if rescheduled
        else f"Изменена запись на услугу «{appointment.service_name}»"
    )
    _add_event(
        session,
        tenant_id=tenant.id,
        appointment_id=appointment.id,
        actor_user_id=actor_user_id,
        event_type=event_type,
        from_status=appointment.status,
        to_status=appointment.status,
        changes=changes,
    )
    record_audit(
        session,
        tenant_id=tenant.id,
        actor_user_id=actor_user_id,
        action=action,
        entity_type="appointment",
        entity_id=appointment.id,
        summary=summary,
        changes=changes,
        request_id=request_id,
        ip_address=ip_address,
    )
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        if _is_slot_conflict(exc):
            _raise_slot_conflict(
                employee_id=target["employee_id"],
                starts_at=target["starts_at"],
                ends_at=target["ends_at"],
            )
        raise
    await notification_port.on_appointment_updated(
        session,
        appointment=appointment,
        actor_user_id=actor_user_id,
        rescheduled=rescheduled,
        changes=changes,
    )
    await session.commit()
    return await get_appointment_detail(
        session,
        tenant_id=tenant.id,
        appointment_id=appointment.id,
        is_admin=True,
        actor_employee_id=None,
    )


# ---------------------------------------------------------------------------
# Status transitions
# ---------------------------------------------------------------------------


async def _transition_appointment(
    session: AsyncSession,
    *,
    tenant: Tenant,
    appointment_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    is_admin: bool,
    actor_employee_id: uuid.UUID | None,
    target_status: AppointmentStatus,
    event_type: AppointmentEventType,
    audit_action: str,
    comment: str | None,
    reason: str | None,
    request_id: str | None,
    ip_address: str | None,
) -> AppointmentRead:
    appointment = await _get_authorized_appointment(
        session,
        tenant_id=tenant.id,
        appointment_id=appointment_id,
        is_admin=is_admin,
        actor_employee_id=actor_employee_id,
        for_update=True,
    )
    current = _now()
    old_status = appointment.status
    if not lifecycle.can_transition(
        old_status, target_status.value, now=current, starts_at=appointment.starts_at
    ):
        if (
            old_status in ACTIVE_STATUSES
            and target_status in (AppointmentStatus.COMPLETED, AppointmentStatus.NO_SHOW)
            and current < appointment.starts_at
        ):
            message = "Действие доступно только после начала записи"
            details: dict[str, Any] = {
                "from_status": old_status,
                "to_status": target_status.value,
                "reason": "APPOINTMENT_NOT_STARTED",
            }
        else:
            message = "Недопустимый переход статуса записи"
            details = {"from_status": old_status, "to_status": target_status.value}
        raise ConflictError(message, code="INVALID_STATUS_TRANSITION", details=details)

    appointment.status = target_status.value
    appointment.updated_by_user_id = actor_user_id
    changes: dict[str, Any] = {"status": {"from": old_status, "to": target_status.value}}
    if target_status == AppointmentStatus.CANCELLED:
        appointment.cancellation_reason = reason
        appointment.cancelled_at = current
        appointment.cancelled_by_user_id = actor_user_id
        if reason is not None:
            changes["cancellation_reason"] = {"from": None, "to": reason}
        changes["cancelled_at"] = {"from": None, "to": current}
        summary = f"Отменена запись на услугу «{appointment.service_name}»"
    elif target_status == AppointmentStatus.CONFIRMED:
        summary = f"Подтверждена запись на услугу «{appointment.service_name}»"
        if comment is not None:
            changes["comment"] = comment
    elif target_status == AppointmentStatus.COMPLETED:
        summary = f"Завершена запись на услугу «{appointment.service_name}»"
    else:
        summary = f"Отмечена неявка по записи на услугу «{appointment.service_name}»"
        if comment is not None:
            changes["comment"] = comment

    _add_event(
        session,
        tenant_id=tenant.id,
        appointment_id=appointment.id,
        actor_user_id=actor_user_id,
        event_type=event_type,
        from_status=old_status,
        to_status=target_status.value,
        comment=comment,
        changes=changes,
    )
    record_audit(
        session,
        tenant_id=tenant.id,
        actor_user_id=actor_user_id,
        action=audit_action,
        entity_type="appointment",
        entity_id=appointment.id,
        summary=summary,
        changes=changes,
        request_id=request_id,
        ip_address=ip_address,
    )
    await session.flush()
    await notification_port.on_appointment_status_changed(
        session,
        appointment=appointment,
        actor_user_id=actor_user_id,
        from_status=old_status,
        to_status=target_status.value,
        comment=comment,
    )
    await session.commit()
    return await get_appointment_detail(
        session,
        tenant_id=tenant.id,
        appointment_id=appointment.id,
        is_admin=True,
        actor_employee_id=None,
    )


async def confirm_appointment(
    session: AsyncSession,
    *,
    tenant: Tenant,
    appointment_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    is_admin: bool,
    actor_employee_id: uuid.UUID | None,
    request_id: str | None,
    ip_address: str | None,
) -> AppointmentRead:
    return await _transition_appointment(
        session,
        tenant=tenant,
        appointment_id=appointment_id,
        actor_user_id=actor_user_id,
        is_admin=is_admin,
        actor_employee_id=actor_employee_id,
        target_status=AppointmentStatus.CONFIRMED,
        event_type=AppointmentEventType.CONFIRMED,
        audit_action="APPOINTMENT_CONFIRMED",
        comment=None,
        reason=None,
        request_id=request_id,
        ip_address=ip_address,
    )


async def cancel_appointment(
    session: AsyncSession,
    *,
    tenant: Tenant,
    appointment_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    is_admin: bool,
    actor_employee_id: uuid.UUID | None,
    data: AppointmentCancelRequest,
    request_id: str | None,
    ip_address: str | None,
) -> AppointmentRead:
    return await _transition_appointment(
        session,
        tenant=tenant,
        appointment_id=appointment_id,
        actor_user_id=actor_user_id,
        is_admin=is_admin,
        actor_employee_id=actor_employee_id,
        target_status=AppointmentStatus.CANCELLED,
        event_type=AppointmentEventType.CANCELLED,
        audit_action="APPOINTMENT_CANCELLED",
        comment=data.reason,
        reason=data.reason,
        request_id=request_id,
        ip_address=ip_address,
    )


async def complete_appointment(
    session: AsyncSession,
    *,
    tenant: Tenant,
    appointment_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    is_admin: bool,
    actor_employee_id: uuid.UUID | None,
    request_id: str | None,
    ip_address: str | None,
) -> AppointmentRead:
    return await _transition_appointment(
        session,
        tenant=tenant,
        appointment_id=appointment_id,
        actor_user_id=actor_user_id,
        is_admin=is_admin,
        actor_employee_id=actor_employee_id,
        target_status=AppointmentStatus.COMPLETED,
        event_type=AppointmentEventType.COMPLETED,
        audit_action="APPOINTMENT_COMPLETED",
        comment=None,
        reason=None,
        request_id=request_id,
        ip_address=ip_address,
    )


async def no_show_appointment(
    session: AsyncSession,
    *,
    tenant: Tenant,
    appointment_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    is_admin: bool,
    actor_employee_id: uuid.UUID | None,
    data: AppointmentNoShowRequest,
    request_id: str | None,
    ip_address: str | None,
) -> AppointmentRead:
    return await _transition_appointment(
        session,
        tenant=tenant,
        appointment_id=appointment_id,
        actor_user_id=actor_user_id,
        is_admin=is_admin,
        actor_employee_id=actor_employee_id,
        target_status=AppointmentStatus.NO_SHOW,
        event_type=AppointmentEventType.NO_SHOW,
        audit_action="APPOINTMENT_NO_SHOW",
        comment=data.comment,
        reason=None,
        request_id=request_id,
        ip_address=ip_address,
    )
