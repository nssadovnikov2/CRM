"""Payment totals used by appointments.

The payments table is introduced in iteration 5. Until then no payment rows
can exist, so the honest totals are zero. In iteration 5 this module is
replaced with a batched aggregate query over ``payments`` keeping the same
interface.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession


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
    return {appointment_id: PaymentTotals() for appointment_id in appointment_ids}
