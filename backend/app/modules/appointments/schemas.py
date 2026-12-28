import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import Field, field_validator, model_validator

from app.core.schemas import APIModel, ReadModel
from app.modules.appointments.enums import (
    AppointmentAction,
    AppointmentEventType,
    AppointmentStatus,
    DiscountType,
    PaymentStatus,
)


def _clean_optional(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


def _require_aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Время должно быть указано с часовым поясом")
    return value.astimezone(UTC)


class DiscountInput(APIModel):
    type: DiscountType = DiscountType.NONE
    value: int = Field(default=0, ge=0, le=10**15)

    @model_validator(mode="after")
    def validate_value(self) -> "DiscountInput":
        if self.type == DiscountType.NONE and self.value != 0:
            raise ValueError("Для скидки NONE значение должно быть 0")
        if self.type == DiscountType.PERCENT and self.value > 100:
            raise ValueError("Процент скидки должен быть от 0 до 100")
        return self


class AppointmentCreate(APIModel):
    customer_id: uuid.UUID
    service_id: uuid.UUID
    employee_id: uuid.UUID
    starts_at: datetime
    client_comment: str | None = Field(default=None, max_length=2000)
    internal_note: str | None = Field(default=None, max_length=5000)
    discount: DiscountInput | None = None

    @field_validator("starts_at")
    @classmethod
    def validate_starts_at(cls, value: datetime) -> datetime:
        return _require_aware(value)

    @field_validator("client_comment", "internal_note")
    @classmethod
    def clean_comments(cls, value: str | None) -> str | None:
        return _clean_optional(value)


class AppointmentUpdate(APIModel):
    service_id: uuid.UUID | None = None
    employee_id: uuid.UUID | None = None
    starts_at: datetime | None = None
    discount: DiscountInput | None = None
    client_comment: str | None = Field(default=None, max_length=2000)
    internal_note: str | None = Field(default=None, max_length=5000)

    @field_validator("starts_at")
    @classmethod
    def validate_starts_at(cls, value: datetime | None) -> datetime | None:
        return _require_aware(value) if value is not None else None

    @field_validator("client_comment", "internal_note")
    @classmethod
    def clean_comments(cls, value: str | None) -> str | None:
        return _clean_optional(value)

    @model_validator(mode="after")
    def reject_invalid_nulls(self) -> "AppointmentUpdate":
        for field in ("service_id", "employee_id", "starts_at"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"Поле {field} не может быть пустым")
        return self


class AppointmentCancelRequest(APIModel):
    reason: str | None = Field(default=None, max_length=500)

    @field_validator("reason")
    @classmethod
    def clean_reason(cls, value: str | None) -> str | None:
        return _clean_optional(value)


class AppointmentNoShowRequest(APIModel):
    comment: str | None = Field(default=None, max_length=2000)

    @field_validator("comment")
    @classmethod
    def clean_comment(cls, value: str | None) -> str | None:
        return _clean_optional(value)


class AppointmentCustomerRead(ReadModel):
    id: uuid.UUID
    last_name: str
    first_name: str
    middle_name: str | None
    phone: str | None
    email: str | None


class AppointmentEmployeeRead(ReadModel):
    id: uuid.UUID
    last_name: str
    first_name: str
    middle_name: str | None
    color: str


class PaymentSummaryRead(ReadModel):
    total_due_minor: int
    paid_minor: int
    refunded_minor: int
    balance_minor: int
    payment_status: PaymentStatus


class AppointmentRead(ReadModel):
    id: uuid.UUID
    status: AppointmentStatus
    starts_at: datetime
    ends_at: datetime
    blocked_start_at: datetime
    blocked_end_at: datetime

    customer_id: uuid.UUID
    employee_id: uuid.UUID
    service_id: uuid.UUID
    customer: AppointmentCustomerRead
    employee: AppointmentEmployeeRead

    service_name: str
    duration_minutes: int
    buffer_before_minutes: int
    buffer_after_minutes: int
    base_price_minor: int
    currency: str

    discount_type: DiscountType
    discount_value: int
    discount_amount_minor: int
    total_due_minor: int

    client_comment: str | None
    internal_note: str | None
    cancellation_reason: str | None
    cancelled_at: datetime | None
    cancelled_by_user_id: uuid.UUID | None

    created_by_user_id: uuid.UUID | None
    updated_by_user_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime

    payment_summary: PaymentSummaryRead
    allowed_actions: list[AppointmentAction]


class AppointmentEventRead(ReadModel):
    id: uuid.UUID
    appointment_id: uuid.UUID
    actor_user_id: uuid.UUID | None
    actor_full_name: str | None
    type: AppointmentEventType
    from_status: AppointmentStatus | None
    to_status: AppointmentStatus | None
    comment: str | None
    changes: dict[str, Any] | None
    created_at: datetime
