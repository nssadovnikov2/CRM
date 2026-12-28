"""Pure pricing and payment summary calculations for appointments."""

from dataclasses import dataclass

from app.modules.appointments.enums import DiscountType, PaymentStatus


@dataclass(frozen=True)
class PricingResult:
    discount_type: str
    discount_value: int
    discount_amount_minor: int
    total_due_minor: int


@dataclass(frozen=True)
class PaymentSummaryData:
    total_due_minor: int
    paid_minor: int
    refunded_minor: int
    balance_minor: int
    payment_status: str


def calculate_pricing(base_price_minor: int, discount_type: str, discount_value: int) -> PricingResult:
    """Calculate the discount and total due in minor currency units.

    PERCENT discounts are rounded down to whole minor units. FIXED discounts
    are minor units and cannot exceed the base price. NONE requires value 0.
    """
    if base_price_minor < 0:
        raise ValueError("Стоимость услуги не может быть отрицательной")
    if discount_type == DiscountType.NONE.value:
        if discount_value != 0:
            raise ValueError("Для скидки NONE значение должно быть 0")
        amount = 0
    elif discount_type == DiscountType.PERCENT.value:
        if not 0 <= discount_value <= 100:
            raise ValueError("Процент скидки должен быть от 0 до 100")
        amount = base_price_minor * discount_value // 100
    elif discount_type == DiscountType.FIXED.value:
        if discount_value < 0:
            raise ValueError("Размер скидки не может быть отрицательным")
        if discount_value > base_price_minor:
            raise ValueError("Скидка не может превышать стоимость услуги")
        amount = discount_value
    else:
        raise ValueError("Неизвестный тип скидки")
    return PricingResult(
        discount_type=discount_type,
        discount_value=discount_value,
        discount_amount_minor=amount,
        total_due_minor=base_price_minor - amount,
    )


def derive_payment_summary(
    total_due_minor: int, paid_minor: int = 0, refunded_minor: int = 0
) -> PaymentSummaryData:
    """Derive the payment summary that is not stored in the database."""
    net_paid = paid_minor - refunded_minor
    balance = max(total_due_minor - net_paid, 0)
    if total_due_minor == 0:
        status = PaymentStatus.NOT_REQUIRED.value
    elif refunded_minor > 0 and net_paid == 0:
        status = PaymentStatus.REFUNDED.value
    elif net_paid == 0:
        status = PaymentStatus.UNPAID.value
    elif net_paid < total_due_minor:
        status = PaymentStatus.PARTIALLY_PAID.value
    else:
        status = PaymentStatus.PAID.value
    return PaymentSummaryData(
        total_due_minor=total_due_minor,
        paid_minor=paid_minor,
        refunded_minor=refunded_minor,
        balance_minor=balance,
        payment_status=status,
    )
