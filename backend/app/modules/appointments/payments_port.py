"""Batched payment totals for appointments.

The ``payments`` module owns the append-only register; appointments read the
aggregated received/refunded amounts through this small port so the core
appointment module stays independent from payment commands.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.payments.enums import PaymentKind
from app.modules.payments.models import Payment


@dataclass(frozen=True)
class PaymentTotals:
    paid_minor: int = 0
    refunded_minor: int = 0


async def load_payment_totals(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    appointment_ids: list[uuid.UUID],
) -> dict[uuid.UUID, PaymentTotals]:
    if not appointment_ids:
        return {}
    stmt = (
        select(
            Payment.appointment_id,
            func.coalesce(
                func.sum(case((Payment.kind == PaymentKind.RECEIVED.value, Payment.amount_minor), else_=0)),
                0,
            ),
            func.coalesce(
                func.sum(case((Payment.kind == PaymentKind.REFUND.value, Payment.amount_minor), else_=0)),
                0,
            ),
        )
        .where(Payment.tenant_id == tenant_id, Payment.appointment_id.in_(appointment_ids))
        .group_by(Payment.appointment_id)
    )
    totals: dict[uuid.UUID, PaymentTotals] = {
        appointment_id: PaymentTotals() for appointment_id in appointment_ids
    }
    for appointment_id, paid_minor, refunded_minor in (await session.execute(stmt)).all():
        totals[appointment_id] = PaymentTotals(
            paid_minor=int(paid_minor or 0), refunded_minor=int(refunded_minor or 0)
        )
    return totals
