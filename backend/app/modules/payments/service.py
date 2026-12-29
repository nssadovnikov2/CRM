import uuid
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.core.errors import ConflictError, ForbiddenError, NotFoundError, ValidationAppError
from app.modules.appointments.enums import AppointmentEventType, AppointmentStatus, PaymentStatus
from app.modules.appointments.models import Appointment, AppointmentEvent
from app.modules.appointments.payments_port import PaymentTotals, load_payment_totals
from app.modules.appointments.pricing import PaymentSummaryData, derive_payment_summary
from app.modules.appointments.schemas import PaymentSummaryRead
from app.modules.audit.service import jsonable, record_audit
from app.modules.payments.enums import PaymentKind, PaymentMethod
from app.modules.payments.models import Payment
from app.modules.payments.schemas import (
    PaymentCreate,
    PaymentRead,
    PaymentResultRead,
    RefundCreate,
)
from app.modules.scheduling.intervals import local_boundary_to_utc
from app.modules.tenants.models import Tenant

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
                        "message": f"Диапазон списка платежей не должен превышать {MAX_LIST_RANGE_DAYS} дней",
                    }
                ]
            }
        )


def _summary_read(summary: PaymentSummaryData) -> PaymentSummaryRead:
    return PaymentSummaryRead(
        total_due_minor=summary.total_due_minor,
        paid_minor=summary.paid_minor,
        refunded_minor=summary.refunded_minor,
        balance_minor=summary.balance_minor,
        payment_status=PaymentStatus(summary.payment_status),
    )


def _summary_dict(summary: PaymentSummaryData) -> dict[str, object]:
    return {
        "total_due_minor": summary.total_due_minor,
        "paid_minor": summary.paid_minor,
        "refunded_minor": summary.refunded_minor,
        "balance_minor": summary.balance_minor,
        "payment_status": summary.payment_status,
    }


def _format_amount(amount_minor: int) -> str:
    return f"{amount_minor // 100}.{amount_minor % 100:02d}"


async def _get_appointment_for_update(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    appointment_id: uuid.UUID,
    is_admin: bool = True,
    actor_employee_id: uuid.UUID | None = None,
) -> Appointment:
    appointment = await session.scalar(
        select(Appointment)
        .where(Appointment.tenant_id == tenant_id, Appointment.id == appointment_id)
        .with_for_update()
    )
    if appointment is None:
        raise NotFoundError("Запись не найдена")
    if not is_admin and appointment.employee_id != actor_employee_id:
        raise ForbiddenError("Сотрудник может работать только со своими записями")
    return appointment


async def _totals_for(
    session: AsyncSession, *, tenant_id: uuid.UUID, appointment_id: uuid.UUID
) -> PaymentTotals:
    totals_map = await load_payment_totals(session, tenant_id=tenant_id, appointment_ids=[appointment_id])
    return totals_map.get(appointment_id, PaymentTotals())


def _payment_audit_changes(
    *,
    payment: Payment,
    appointment: Appointment,
    summary: PaymentSummaryData,
    original_payment_id: uuid.UUID | None = None,
) -> dict[str, object]:
    changes: dict[str, object] = {
        "payment_id": payment.id,
        "appointment_id": appointment.id,
        "kind": payment.kind,
        "amount_minor": payment.amount_minor,
        "currency": appointment.currency,
        "method": payment.method,
        "paid_at": payment.paid_at,
        "payment_summary": _summary_dict(summary),
    }
    if original_payment_id is not None:
        changes["original_payment_id"] = original_payment_id
    return changes


async def record_payment(
    session: AsyncSession,
    *,
    tenant: Tenant,
    appointment_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    is_admin: bool,
    actor_employee_id: uuid.UUID | None,
    data: PaymentCreate,
    request_id: str | None,
    ip_address: str | None,
) -> PaymentResultRead:
    appointment = await _get_appointment_for_update(
        session,
        tenant_id=tenant.id,
        appointment_id=appointment_id,
        is_admin=is_admin,
        actor_employee_id=actor_employee_id,
    )
    if appointment.status == AppointmentStatus.CANCELLED.value:
        raise ConflictError(
            "Нельзя принять оплату по отменённой записи",
            code="PAYMENT_NOT_ALLOWED",
            details={"status": appointment.status},
        )

    totals = await _totals_for(session, tenant_id=tenant.id, appointment_id=appointment.id)
    net_paid = totals.paid_minor - totals.refunded_minor
    balance = appointment.total_due_minor - net_paid
    if balance <= 0:
        raise ConflictError(
            "Запись уже полностью оплачена",
            code="PAYMENT_EXCEEDS_BALANCE",
            details={"balance_minor": 0, "amount_minor": data.amount_minor},
        )
    if data.amount_minor > balance:
        raise ConflictError(
            "Сумма платежа превышает остаток к оплате",
            code="PAYMENT_EXCEEDS_BALANCE",
            details={"balance_minor": balance, "amount_minor": data.amount_minor},
        )

    paid_at = data.paid_at or _now()
    payment = Payment(
        tenant_id=tenant.id,
        appointment_id=appointment.id,
        kind=PaymentKind.RECEIVED.value,
        amount_minor=data.amount_minor,
        method=data.method.value,
        paid_at=paid_at,
        note=data.note,
        created_by_user_id=actor_user_id,
    )
    session.add(payment)
    await session.flush()

    totals = await _totals_for(session, tenant_id=tenant.id, appointment_id=appointment.id)
    summary = derive_payment_summary(appointment.total_due_minor, totals.paid_minor, totals.refunded_minor)
    changes = _payment_audit_changes(payment=payment, appointment=appointment, summary=summary)
    session.add(
        AppointmentEvent(
            tenant_id=tenant.id,
            appointment_id=appointment.id,
            actor_user_id=actor_user_id,
            type=AppointmentEventType.PAYMENT_RECORDED.value,
            from_status=None,
            to_status=None,
            comment=payment.note,
            changes=jsonable(changes),
        )
    )
    record_audit(
        session,
        tenant_id=tenant.id,
        actor_user_id=actor_user_id,
        action="PAYMENT_RECORDED",
        entity_type="payment",
        entity_id=payment.id,
        summary=(
            f"Принята оплата {_format_amount(payment.amount_minor)} {appointment.currency} "
            f"по записи на услугу «{appointment.service_name}»"
        ),
        changes=changes,
        request_id=request_id,
        ip_address=ip_address,
    )
    await session.commit()
    await session.refresh(payment)
    return PaymentResultRead(
        payment=PaymentRead.model_validate(payment), payment_summary=_summary_read(summary)
    )


async def refund_payment(
    session: AsyncSession,
    *,
    tenant: Tenant,
    payment_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    data: RefundCreate,
    request_id: str | None,
    ip_address: str | None,
) -> PaymentResultRead:
    original = await session.scalar(
        select(Payment).where(Payment.tenant_id == tenant.id, Payment.id == payment_id)
    )
    if original is None:
        raise NotFoundError("Платёж не найден")

    appointment = await _get_appointment_for_update(
        session, tenant_id=tenant.id, appointment_id=original.appointment_id
    )
    if original.kind != PaymentKind.RECEIVED.value:
        raise ConflictError(
            "Возврат можно оформить только по поступлению",
            code="PAYMENT_NOT_REFUNDABLE",
            details={"payment_id": str(original.id), "kind": original.kind},
        )

    totals = await _totals_for(session, tenant_id=tenant.id, appointment_id=appointment.id)
    net_paid = totals.paid_minor - totals.refunded_minor
    if data.amount_minor > net_paid:
        raise ConflictError(
            "Сумма возврата превышает оплаченную сумму",
            code="REFUND_EXCEEDS_PAID",
            details={"net_paid_minor": net_paid, "amount_minor": data.amount_minor},
        )

    refund = Payment(
        tenant_id=tenant.id,
        appointment_id=appointment.id,
        kind=PaymentKind.REFUND.value,
        amount_minor=data.amount_minor,
        method=data.method.value if data.method is not None else original.method,
        paid_at=_now(),
        note=data.note,
        created_by_user_id=actor_user_id,
    )
    session.add(refund)
    await session.flush()

    totals = await _totals_for(session, tenant_id=tenant.id, appointment_id=appointment.id)
    summary = derive_payment_summary(appointment.total_due_minor, totals.paid_minor, totals.refunded_minor)
    changes = _payment_audit_changes(
        payment=refund,
        appointment=appointment,
        summary=summary,
        original_payment_id=original.id,
    )
    session.add(
        AppointmentEvent(
            tenant_id=tenant.id,
            appointment_id=appointment.id,
            actor_user_id=actor_user_id,
            type=AppointmentEventType.REFUND_RECORDED.value,
            from_status=None,
            to_status=None,
            comment=refund.note,
            changes=jsonable(changes),
        )
    )
    record_audit(
        session,
        tenant_id=tenant.id,
        actor_user_id=actor_user_id,
        action="REFUND_RECORDED",
        entity_type="payment",
        entity_id=refund.id,
        summary=(
            f"Оформлен возврат {_format_amount(refund.amount_minor)} {appointment.currency} "
            f"по записи на услугу «{appointment.service_name}»"
        ),
        changes=changes,
        request_id=request_id,
        ip_address=ip_address,
    )
    await session.commit()
    await session.refresh(refund)
    return PaymentResultRead(
        payment=PaymentRead.model_validate(refund), payment_summary=_summary_read(summary)
    )


async def list_payments(
    session: AsyncSession,
    *,
    tenant: Tenant,
    is_admin: bool,
    actor_employee_id: uuid.UUID | None,
    date_from: date | None,
    date_to: date | None,
    customer_id: uuid.UUID | None,
    appointment_id: uuid.UUID | None,
    methods: list[PaymentMethod] | None,
    kinds: list[PaymentKind] | None,
    page: int,
    page_size: int,
) -> tuple[list[PaymentRead], int]:
    _validate_list_range(date_from, date_to)
    if not is_admin and actor_employee_id is None:
        return [], 0

    appointment_join = and_(
        Appointment.tenant_id == Payment.tenant_id,
        Appointment.id == Payment.appointment_id,
    )
    conditions: list[ColumnElement[bool]] = [Payment.tenant_id == tenant.id]
    if not is_admin:
        conditions.append(Appointment.employee_id == actor_employee_id)
    if customer_id is not None:
        conditions.append(Appointment.customer_id == customer_id)
    if appointment_id is not None:
        conditions.append(Payment.appointment_id == appointment_id)
    if methods:
        conditions.append(Payment.method.in_([item.value for item in methods]))
    if kinds:
        conditions.append(Payment.kind.in_([item.value for item in kinds]))

    tz = ZoneInfo(tenant.timezone)
    if date_from is not None:
        conditions.append(Payment.paid_at >= local_boundary_to_utc(date_from, 0, tz))
    if date_to is not None:
        conditions.append(Payment.paid_at < local_boundary_to_utc(date_to + timedelta(days=1), 0, tz))

    total = int(
        await session.scalar(
            select(func.count()).select_from(Payment).join(Appointment, appointment_join).where(*conditions)
        )
        or 0
    )
    rows = (
        await session.scalars(
            select(Payment)
            .join(Appointment, appointment_join)
            .where(*conditions)
            .order_by(Payment.paid_at.desc(), Payment.created_at.desc(), Payment.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return [PaymentRead.model_validate(payment) for payment in rows], total
