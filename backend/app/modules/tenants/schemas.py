import re
import uuid
from datetime import datetime

from pydantic import EmailStr, Field, field_validator, model_validator

from app.core.schemas import APIModel, ReadModel

_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class TenantRead(ReadModel):
    id: uuid.UUID
    name: str
    slug: str
    description: str | None
    contact_email: str | None
    contact_phone: str | None
    address: str | None
    timezone: str
    currency: str
    slot_step_minutes: int
    min_lead_minutes: int
    max_advance_days: int
    reminder_hours_before: int
    cancellation_cutoff_hours: int
    is_active: bool
    created_at: datetime
    updated_at: datetime


class TenantUpdate(APIModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=2000)
    contact_email: EmailStr | None = None
    contact_phone: str | None = Field(default=None, max_length=32)
    address: str | None = Field(default=None, max_length=500)
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    slot_step_minutes: int | None = Field(default=None, ge=5, le=240)
    min_lead_minutes: int | None = Field(default=None, ge=0, le=10080)
    max_advance_days: int | None = Field(default=None, ge=1, le=365)
    reminder_hours_before: int | None = Field(default=None, ge=1, le=168)
    cancellation_cutoff_hours: int | None = Field(default=None, ge=0, le=168)

    @field_validator("contact_email", mode="before")
    @classmethod
    def empty_email(cls, value: object) -> object:
        if value == "":
            return None
        return value

    @field_validator("name", "timezone", "currency")
    @classmethod
    def strip_required(cls, value: str | None) -> str | None:
        return value.strip() if isinstance(value, str) else value

    @field_validator("description", "contact_phone", "address")
    @classmethod
    def strip_nullable(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator("currency")
    @classmethod
    def validate_currency_format(cls, value: str | None) -> str | None:
        if value is not None and not _CURRENCY_RE.match(value):
            raise ValueError("Валюта должна быть кодом ISO 4217 из трех заглавных латинских букв")
        return value

    @model_validator(mode="after")
    def reject_null_for_required(self) -> "TenantUpdate":
        required = (
            "name",
            "timezone",
            "currency",
            "slot_step_minutes",
            "min_lead_minutes",
            "max_advance_days",
            "reminder_hours_before",
            "cancellation_cutoff_hours",
        )
        for field in required:
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"Поле {field} не может быть пустым")
        return self


class TenantBootstrap(APIModel):
    name: str = Field(min_length=1, max_length=160)
    slug: str = Field(min_length=2, max_length=63)
    admin_email: EmailStr
    admin_password: str = Field(min_length=10, max_length=128)
    admin_full_name: str = Field(default="Администратор", min_length=1, max_length=160)
    timezone: str = Field(default="Europe/Moscow", min_length=1, max_length=64)
    currency: str = Field(default="RUB", min_length=3, max_length=3)

    @field_validator("name", "admin_full_name", "timezone")
    @classmethod
    def strip_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Значение не может быть пустым")
        return value

    @field_validator("slug")
    @classmethod
    def validate_slug(cls, value: str) -> str:
        value = value.strip().lower()
        if not _SLUG_RE.match(value):
            raise ValueError("Slug: только строчные латинские буквы, цифры и дефис")
        return value

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str) -> str:
        value = value.strip().upper()
        if not _CURRENCY_RE.match(value):
            raise ValueError("Валюта должна быть кодом ISO 4217 из трех букв")
        return value
