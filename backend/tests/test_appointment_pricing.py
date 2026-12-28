from datetime import UTC, datetime, timedelta

import pytest

from app.modules.appointments.enums import AppointmentStatus
from app.modules.appointments.lifecycle import allowed_actions, can_transition
from app.modules.appointments.pricing import calculate_pricing, derive_payment_summary

NOW = datetime(2026, 3, 10, 9, 0, tzinfo=UTC)


def test_calculate_pricing_none_percent_and_fixed():
    none = calculate_pricing(350000, "NONE", 0)
    assert (none.discount_amount_minor, none.total_due_minor) == (0, 350000)

    percent = calculate_pricing(350000, "PERCENT", 10)
    assert (percent.discount_amount_minor, percent.total_due_minor) == (35000, 315000)

    # PERCENT rounds the discount down to whole minor units.
    rounded = calculate_pricing(333333, "PERCENT", 7)
    assert rounded.discount_amount_minor == 23333
    assert rounded.total_due_minor == 310000

    zero_percent = calculate_pricing(500000, "PERCENT", 0)
    assert (zero_percent.discount_amount_minor, zero_percent.total_due_minor) == (0, 500000)

    full_percent = calculate_pricing(500000, "PERCENT", 100)
    assert (full_percent.discount_amount_minor, full_percent.total_due_minor) == (500000, 0)

    fixed = calculate_pricing(500000, "FIXED", 123456)
    assert (fixed.discount_amount_minor, fixed.total_due_minor) == (123456, 376544)

    fixed_full = calculate_pricing(500000, "FIXED", 500000)
    assert (fixed_full.discount_amount_minor, fixed_full.total_due_minor) == (500000, 0)

    free = calculate_pricing(0, "NONE", 0)
    assert (free.discount_amount_minor, free.total_due_minor) == (0, 0)


@pytest.mark.parametrize(
    ("base", "discount_type", "value"),
    [
        (1000, "NONE", 1),
        (1000, "NONE", -1),
        (1000, "PERCENT", -1),
        (1000, "PERCENT", 101),
        (1000, "FIXED", -1),
        (1000, "FIXED", 1001),
        (1000, "BOGUS", 0),
        (-1, "NONE", 0),
    ],
)
def test_calculate_pricing_rejects_invalid_inputs(base: int, discount_type: str, value: int):
    with pytest.raises(ValueError):
        calculate_pricing(base, discount_type, value)


def test_derive_payment_summary_statuses():
    not_required = derive_payment_summary(0)
    assert not_required.payment_status == "NOT_REQUIRED"
    assert not_required.balance_minor == 0

    unpaid = derive_payment_summary(350000)
    assert (unpaid.paid_minor, unpaid.refunded_minor, unpaid.balance_minor) == (0, 0, 350000)
    assert unpaid.payment_status == "UNPAID"

    partially_paid = derive_payment_summary(350000, paid_minor=100000)
    assert partially_paid.balance_minor == 250000
    assert partially_paid.payment_status == "PARTIALLY_PAID"

    paid = derive_payment_summary(350000, paid_minor=350000)
    assert paid.balance_minor == 0
    assert paid.payment_status == "PAID"

    refunded = derive_payment_summary(350000, paid_minor=350000, refunded_minor=350000)
    assert (refunded.balance_minor, refunded.payment_status) == (350000, "REFUNDED")

    partial_refund = derive_payment_summary(350000, paid_minor=350000, refunded_minor=100000)
    assert (partial_refund.balance_minor, partial_refund.payment_status) == (100000, "PARTIALLY_PAID")

    partial_refund_of_partial_payment = derive_payment_summary(
        350000, paid_minor=200000, refunded_minor=50000
    )
    assert partial_refund_of_partial_payment.balance_minor == 200000
    assert partial_refund_of_partial_payment.payment_status == "PARTIALLY_PAID"

    # Overpayment can never be produced by the service, but balance never goes negative.
    overpaid = derive_payment_summary(100000, paid_minor=150000)
    assert overpaid.balance_minor == 0
    assert overpaid.payment_status == "PAID"


def test_lifecycle_transition_matrix():
    future = NOW + timedelta(hours=2)
    started = NOW - timedelta(minutes=1)

    assert can_transition("BOOKED", "CONFIRMED", now=NOW, starts_at=future)
    assert can_transition("BOOKED", "CANCELLED", now=NOW, starts_at=future)
    assert can_transition("CONFIRMED", "CANCELLED", now=NOW, starts_at=future)
    assert can_transition("BOOKED", "COMPLETED", now=NOW, starts_at=started)
    assert can_transition("CONFIRMED", "COMPLETED", now=NOW, starts_at=started)
    assert can_transition("BOOKED", "NO_SHOW", now=NOW, starts_at=started)
    assert can_transition("BOOKED", "NO_SHOW", now=NOW, starts_at=NOW)

    assert not can_transition("BOOKED", "COMPLETED", now=NOW, starts_at=future)
    assert not can_transition("BOOKED", "NO_SHOW", now=NOW, starts_at=future)
    assert not can_transition("CONFIRMED", "COMPLETED", now=NOW, starts_at=future)
    assert not can_transition("CONFIRMED", "CONFIRMED", now=NOW, starts_at=future)
    assert not can_transition("CONFIRMED", "BOOKED", now=NOW, starts_at=future)

    for terminal in ("COMPLETED", "CANCELLED", "NO_SHOW"):
        for target in ("BOOKED", "CONFIRMED", "CANCELLED", "COMPLETED", "NO_SHOW"):
            assert not can_transition(terminal, target, now=NOW, starts_at=started)
    for status in AppointmentStatus:
        assert not can_transition(status.value, "BOGUS", now=NOW, starts_at=started)


def test_allowed_actions_by_status_and_time():
    future = NOW + timedelta(hours=2)
    started = NOW - timedelta(minutes=1)

    assert allowed_actions("BOOKED", now=NOW, starts_at=future) == ["CONFIRM", "CANCEL", "EDIT"]
    assert allowed_actions("BOOKED", now=NOW, starts_at=started) == [
        "CONFIRM",
        "COMPLETE",
        "NO_SHOW",
        "CANCEL",
        "EDIT",
    ]
    assert allowed_actions("CONFIRMED", now=NOW, starts_at=future) == ["CANCEL", "EDIT"]
    assert allowed_actions("CONFIRMED", now=NOW, starts_at=NOW) == [
        "COMPLETE",
        "NO_SHOW",
        "CANCEL",
        "EDIT",
    ]
    for terminal in ("COMPLETED", "CANCELLED", "NO_SHOW"):
        assert allowed_actions(terminal, now=NOW, starts_at=started) == ["EDIT_COMMENTS"]
    assert allowed_actions("UNKNOWN", now=NOW, starts_at=started) == []
