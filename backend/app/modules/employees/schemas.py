import re
import uuid
from datetime import datetime

from pydantic import EmailStr, Field, field_validator, model_validator

from app.core.schemas import APIModel, ReadModel
from app.modules.catalog.schemas import ServiceBrief
from app.modules.employees.enums import EmployeeStatus

_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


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


def _empty_to_none(value: object) -> object:
    if isinstance(value, str) and not value.strip():
        return None
    return value


def _validate_color(value: str) -> str:
    value = value.strip()
    if not _COLOR_RE.match(value):
        raise ValueError("Цвет должен быть в формате #RRGGBB")
    return value.upper()


def _clean_specializations(values: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for raw in values:
        item = raw.strip()
        if not item:
            raise ValueError("Специализация не может быть пустой")
        if len(item) > 100:
            raise ValueError("Специализация не должна превышать 100 символов")
        key = item.lower()
        if key not in seen:
            seen.add(key)
            result.append(item)
    if len(result) > 50:
        raise ValueError("Слишком много специализаций (максимум 50)")
    return result


class EmployeeCreate(APIModel):
    last_name: str = Field(min_length=1, max_length=100)
    first_name: str = Field(min_length=1, max_length=100)
    middle_name: str | None = Field(default=None, max_length=100)
    phone: str | None = Field(default=None, max_length=32)
    email: EmailStr | None = None
    specializations: list[str] = Field(default_factory=list)
    bio: str | None = Field(default=None, max_length=5000)
    color: str = Field(default="#3B82F6", max_length=7)
    status: EmployeeStatus = EmployeeStatus.ACTIVE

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

    @field_validator("phone")
    @classmethod
    def clean_phone(cls, value: str | None) -> str | None:
        return _strip_optional(value)

    @field_validator("email", mode="before")
    @classmethod
    def clean_email(cls, value: object) -> object:
        return _empty_to_none(value)

    @field_validator("specializations")
    @classmethod
    def clean_specializations(cls, value: list[str]) -> list[str]:
        return _clean_specializations(value)

    @field_validator("bio")
    @classmethod
    def clean_bio(cls, value: str | None) -> str | None:
        return _strip_optional(value)

    @field_validator("color")
    @classmethod
    def clean_color(cls, value: str) -> str:
        return _validate_color(value)


class EmployeeUpdate(APIModel):
    last_name: str | None = Field(default=None, min_length=1, max_length=100)
    first_name: str | None = Field(default=None, min_length=1, max_length=100)
    middle_name: str | None = Field(default=None, max_length=100)
    phone: str | None = Field(default=None, max_length=32)
    email: EmailStr | None = None
    specializations: list[str] | None = None
    bio: str | None = Field(default=None, max_length=5000)
    color: str | None = Field(default=None, max_length=7)
    status: EmployeeStatus | None = None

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

    @field_validator("phone")
    @classmethod
    def clean_phone(cls, value: str | None) -> str | None:
        return _strip_optional(value)

    @field_validator("email", mode="before")
    @classmethod
    def clean_email(cls, value: object) -> object:
        return _empty_to_none(value)

    @field_validator("specializations")
    @classmethod
    def clean_specializations(cls, value: list[str] | None) -> list[str] | None:
        return _clean_specializations(value) if value is not None else None

    @field_validator("bio")
    @classmethod
    def clean_bio(cls, value: str | None) -> str | None:
        return _strip_optional(value)

    @field_validator("color")
    @classmethod
    def clean_color(cls, value: str | None) -> str | None:
        return _validate_color(value) if value is not None else None

    @model_validator(mode="after")
    def reject_invalid_nulls(self) -> "EmployeeUpdate":
        for field in ("last_name", "first_name", "specializations", "color", "status"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"Поле {field} не может быть пустым")
        return self


class EmployeeAccessRead(ReadModel):
    membership_id: uuid.UUID
    user_id: uuid.UUID
    email: str
    full_name: str
    is_active: bool


class EmployeeRead(ReadModel):
    id: uuid.UUID
    last_name: str
    first_name: str
    middle_name: str | None
    phone: str | None
    email: str | None
    specializations: list[str]
    bio: str | None
    color: str
    status: EmployeeStatus
    service_ids: list[uuid.UUID] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class EmployeeDetail(EmployeeRead):
    services: list[ServiceBrief] = Field(default_factory=list)
    access: EmployeeAccessRead | None = None


class EmployeeServicesUpdate(APIModel):
    service_ids: list[uuid.UUID] = Field(max_length=500)
