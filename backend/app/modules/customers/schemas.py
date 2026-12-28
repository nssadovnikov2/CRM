import re
import uuid
from datetime import date, datetime

from pydantic import EmailStr, Field, field_validator, model_validator

from app.core.schemas import APIModel, ReadModel
from app.modules.customers.enums import CustomerStatus, InteractionType

_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


def _strip_required(value: str, field_label: str = "Значение") -> str:
    value = value.strip()
    if not value:
        raise ValueError(f"{field_label} не может быть пустым")
    return value


def _strip_optional(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


def _empty_to_none(value: object) -> object:
    if isinstance(value, str) and not value.strip():
        return None
    return value


def validate_color(value: str) -> str:
    value = value.strip()
    if not _COLOR_RE.match(value):
        raise ValueError("Цвет должен быть в формате #RRGGBB")
    return value.upper()


def validate_birth_date(value: date | None) -> date | None:
    if value is not None and value > date.today():
        raise ValueError("Дата рождения не может быть в будущем")
    return value


class TagCreate(APIModel):
    name: str = Field(min_length=1, max_length=60)
    color: str = Field(default="#64748B", max_length=7)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        return _strip_required(value, "Название тега")

    @field_validator("color")
    @classmethod
    def clean_color(cls, value: str) -> str:
        return validate_color(value)


class TagUpdate(APIModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    color: str | None = Field(default=None, max_length=7)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str | None) -> str | None:
        return _strip_required(value, "Название тега") if value is not None else None

    @field_validator("color")
    @classmethod
    def clean_color(cls, value: str | None) -> str | None:
        return validate_color(value) if value is not None else None

    @model_validator(mode="after")
    def reject_nulls(self) -> "TagUpdate":
        for field in ("name", "color"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"Поле {field} не может быть пустым")
        return self


class TagRead(ReadModel):
    id: uuid.UUID
    name: str
    color: str
    created_at: datetime
    updated_at: datetime


class CustomerRead(ReadModel):
    id: uuid.UUID
    last_name: str
    first_name: str
    middle_name: str | None
    phone: str | None
    email: str | None
    birth_date: date | None
    notes: str
    status: CustomerStatus
    tags: list[TagRead] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class CustomerStats(ReadModel):
    total_visits: int = 0
    cancellations: int = 0
    no_shows: int = 0
    total_paid_minor: int = 0
    total_refunded_minor: int = 0
    average_check_minor: int = 0
    first_visit_at: datetime | None = None
    last_visit_at: datetime | None = None
    next_appointment_at: datetime | None = None


class CustomerDetail(CustomerRead):
    stats: CustomerStats


class CustomerCreate(APIModel):
    last_name: str = Field(min_length=1, max_length=100)
    first_name: str = Field(min_length=1, max_length=100)
    middle_name: str | None = Field(default=None, max_length=100)
    phone: str | None = Field(default=None, max_length=32)
    email: EmailStr | None = None
    birth_date: date | None = None
    notes: str | None = Field(default=None, max_length=5000)
    tag_ids: list[uuid.UUID] = Field(default_factory=list, max_length=100)

    @field_validator("last_name")
    @classmethod
    def clean_last_name(cls, value: str) -> str:
        return _strip_required(value, "Фамилия")

    @field_validator("first_name")
    @classmethod
    def clean_first_name(cls, value: str) -> str:
        return _strip_required(value, "Имя")

    @field_validator("middle_name")
    @classmethod
    def clean_middle_name(cls, value: str | None) -> str | None:
        return _strip_optional(value)

    @field_validator("email", mode="before")
    @classmethod
    def clean_email(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value

    @field_validator("notes")
    @classmethod
    def clean_notes(cls, value: str | None) -> str:
        return value.strip() if value else ""

    @field_validator("birth_date")
    @classmethod
    def clean_birth_date(cls, value: date | None) -> date | None:
        return validate_birth_date(value)


class CustomerUpdate(APIModel):
    last_name: str | None = Field(default=None, min_length=1, max_length=100)
    first_name: str | None = Field(default=None, min_length=1, max_length=100)
    middle_name: str | None = Field(default=None, max_length=100)
    phone: str | None = Field(default=None, max_length=32)
    email: EmailStr | None = None
    birth_date: date | None = None
    notes: str | None = Field(default=None, max_length=5000)
    tag_ids: list[uuid.UUID] | None = Field(default=None, max_length=100)
    status: CustomerStatus | None = None

    @field_validator("last_name")
    @classmethod
    def clean_last_name(cls, value: str | None) -> str | None:
        return _strip_required(value, "Фамилия") if value is not None else None

    @field_validator("first_name")
    @classmethod
    def clean_first_name(cls, value: str | None) -> str | None:
        return _strip_required(value, "Имя") if value is not None else None

    @field_validator("middle_name")
    @classmethod
    def clean_middle_name(cls, value: str | None) -> str | None:
        return _strip_optional(value)

    @field_validator("email", mode="before")
    @classmethod
    def clean_email(cls, value: object) -> object:
        return _empty_to_none(value)

    @field_validator("notes")
    @classmethod
    def clean_notes(cls, value: str | None) -> str | None:
        if value is None:
            return ""
        return value.strip()

    @field_validator("birth_date")
    @classmethod
    def clean_birth_date(cls, value: date | None) -> date | None:
        return validate_birth_date(value)

    @model_validator(mode="after")
    def reject_invalid_nulls(self) -> "CustomerUpdate":
        non_nullable = ("last_name", "first_name", "status", "tag_ids")
        for field in non_nullable:
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"Поле {field} не может быть пустым")
        return self


class InteractionCreate(APIModel):
    type: InteractionType
    content: str = Field(min_length=1, max_length=5000)

    @field_validator("content")
    @classmethod
    def clean_content(cls, value: str) -> str:
        return _strip_required(value, "Содержание")


class InteractionRead(ReadModel):
    id: uuid.UUID
    customer_id: uuid.UUID
    type: InteractionType
    content: str
    author_user_id: uuid.UUID | None
    author_full_name: str | None = None
    created_at: datetime
