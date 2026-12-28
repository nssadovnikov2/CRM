import uuid
from datetime import datetime

from pydantic import Field, field_validator, model_validator

from app.core.schemas import APIModel, ReadModel


def _strip_required(value: str, label: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError(f"{label} не может быть пустым")
    return value


def _strip_optional(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


class ServiceBrief(ReadModel):
    id: uuid.UUID
    name: str
    price_minor: int
    currency: str
    duration_minutes: int
    is_active: bool


class ServiceCategoryRead(ReadModel):
    id: uuid.UUID
    name: str
    description: str | None
    sort_order: int
    created_at: datetime
    updated_at: datetime


class ServiceCategoryCreate(APIModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    sort_order: int = Field(default=0, ge=-100000, le=100000)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        return _strip_required(value, "Название категории")

    @field_validator("description")
    @classmethod
    def clean_description(cls, value: str | None) -> str | None:
        return _strip_optional(value)


class ServiceCategoryUpdate(APIModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    sort_order: int | None = Field(default=None, ge=-100000, le=100000)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str | None) -> str | None:
        return _strip_required(value, "Название категории") if value is not None else None

    @field_validator("description")
    @classmethod
    def clean_description(cls, value: str | None) -> str | None:
        return _strip_optional(value)

    @model_validator(mode="after")
    def reject_invalid_nulls(self) -> "ServiceCategoryUpdate":
        for field in ("name", "sort_order"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"Поле {field} не может быть пустым")
        return self


class ServiceRead(ReadModel):
    id: uuid.UUID
    category_id: uuid.UUID | None
    category_name: str | None
    name: str
    description: str | None
    price_minor: int
    currency: str
    duration_minutes: int
    buffer_before_minutes: int
    buffer_after_minutes: int
    is_active: bool
    employee_ids: list[uuid.UUID] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class ServiceCreate(APIModel):
    name: str = Field(min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=5000)
    category_id: uuid.UUID | None = None
    price_minor: int = Field(ge=0, le=10**15)
    duration_minutes: int = Field(ge=5, le=1440)
    buffer_before_minutes: int = Field(default=0, ge=0, le=240)
    buffer_after_minutes: int = Field(default=0, ge=0, le=240)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        return _strip_required(value, "Название услуги")

    @field_validator("description")
    @classmethod
    def clean_description(cls, value: str | None) -> str | None:
        return _strip_optional(value)


class ServiceUpdate(APIModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=5000)
    category_id: uuid.UUID | None = None
    price_minor: int | None = Field(default=None, ge=0, le=10**15)
    duration_minutes: int | None = Field(default=None, ge=5, le=1440)
    buffer_before_minutes: int | None = Field(default=None, ge=0, le=240)
    buffer_after_minutes: int | None = Field(default=None, ge=0, le=240)
    is_active: bool | None = None

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str | None) -> str | None:
        return _strip_required(value, "Название услуги") if value is not None else None

    @field_validator("description")
    @classmethod
    def clean_description(cls, value: str | None) -> str | None:
        return _strip_optional(value)

    @model_validator(mode="after")
    def reject_invalid_nulls(self) -> "ServiceUpdate":
        non_nullable = (
            "name",
            "price_minor",
            "duration_minutes",
            "buffer_before_minutes",
            "buffer_after_minutes",
            "is_active",
        )
        for field in non_nullable:
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"Поле {field} не может быть пустым")
        return self


class ServiceEmployeesUpdate(APIModel):
    employee_ids: list[uuid.UUID] = Field(max_length=500)
