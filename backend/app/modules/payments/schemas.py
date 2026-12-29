import uuid
from datetime import UTC, datetime

from pydantic import Field, field_validator

from app.core.schemas import APIModel, ReadModel
from app.modules.appointments.schemas import PaymentSummaryRead
from app.modules.payments.enums import PaymentKind, PaymentMethod

MAX_AMOUNT_MINOR = 10**15


def _clean_optional(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


def _require_aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Время должно быть указано с часовым поясом")
    return value.astimezone(UTC)


class PaymentCreate(APIModel):
    amount_minor: int = Field(gt=0, le=MAX_AMOUNT_MINOR)
    method: PaymentMethod
    paid_at: datetime | None = None
    note: str | None = Field(default=None, max_length=500)

    @field_validator("paid_at")
    @classmethod
    def validate_paid_at(cls, value: datetime | None) -> datetime | None:
        return _require_aware(value) if value is not None else None

    @field_validator("note")
    @classmethod
    def clean_note(cls, value: str | None) -> str | None:
        return _clean_optional(value)


class RefundCreate(APIModel):
    amount_minor: int = Field(gt=0, le=MAX_AMOUNT_MINOR)
    method: PaymentMethod | None = None
    note: str | None = Field(default=None, max_length=500)

    @field_validator("note")
    @classmethod
    def clean_note(cls, value: str | None) -> str | None:
        return _clean_optional(value)


class PaymentRead(ReadModel):
    id: uuid.UUID
    appointment_id: uuid.UUID
    kind: PaymentKind
    amount_minor: int
    method: PaymentMethod
    paid_at: datetime
    note: str | None
    created_by_user_id: uuid.UUID | None
    created_at: datetime


class PaymentResultRead(ReadModel):
    payment: PaymentRead
    payment_summary: PaymentSummaryRead
