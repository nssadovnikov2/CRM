import re
import uuid
from datetime import datetime

from pydantic import EmailStr, Field, field_validator, model_validator

from app.core.schemas import APIModel, ReadModel
from app.modules.iam.enums import Role

_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def _strip_or_none(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


class LoginRequest(APIModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)
    tenant_slug: str | None = Field(default=None, min_length=2, max_length=63)

    @field_validator("tenant_slug")
    @classmethod
    def normalize_slug(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip().lower()
        if not _SLUG_RE.match(value):
            raise ValueError("Некорректный slug организации")
        return value


class TenantSwitchRequest(APIModel):
    tenant_slug: str = Field(min_length=2, max_length=63)

    @field_validator("tenant_slug")
    @classmethod
    def normalize_slug(cls, value: str) -> str:
        value = value.strip().lower()
        if not _SLUG_RE.match(value):
            raise ValueError("Некорректный slug организации")
        return value


class ChangePasswordRequest(APIModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=10, max_length=128)


class UserRead(ReadModel):
    id: uuid.UUID
    email: str
    full_name: str
    is_active: bool


class TenantSummary(ReadModel):
    id: uuid.UUID
    name: str
    slug: str
    timezone: str
    currency: str


class MembershipRead(ReadModel):
    id: uuid.UUID
    role: Role
    employee_id: uuid.UUID | None
    customer_id: uuid.UUID | None
    is_active: bool


class SessionResponse(ReadModel):
    user: UserRead
    tenant: TenantSummary
    membership: MembershipRead


class TokenResponse(SessionResponse):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class TenantUserRead(ReadModel):
    id: uuid.UUID
    membership_id: uuid.UUID
    email: str
    full_name: str
    role: Role
    employee_id: uuid.UUID | None
    customer_id: uuid.UUID | None
    is_active: bool
    last_login_at: datetime | None
    created_at: datetime


def _validate_role_links(role: Role, employee_id: uuid.UUID | None, customer_id: uuid.UUID | None) -> None:
    if role == Role.EMPLOYEE and employee_id is None:
        raise ValueError("Для роли EMPLOYEE требуется профиль сотрудника")
    if role == Role.CUSTOMER and customer_id is None:
        raise ValueError("Для роли CUSTOMER требуется профиль клиента")
    if role == Role.CUSTOMER and employee_id is not None:
        raise ValueError("Клиент не может быть привязан к профилю сотрудника")
    if role != Role.CUSTOMER and customer_id is not None:
        raise ValueError("Профиль клиента допустим только для роли CUSTOMER")


class UserCreate(APIModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=160)
    password: str = Field(min_length=10, max_length=128)
    role: Role = Role.ADMIN
    employee_id: uuid.UUID | None = None
    customer_id: uuid.UUID | None = None

    @field_validator("full_name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Имя не может быть пустым")
        return value

    @model_validator(mode="after")
    def validate_links(self) -> "UserCreate":
        _validate_role_links(self.role, self.employee_id, self.customer_id)
        return self


class UserUpdate(APIModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=160)
    role: Role | None = None
    employee_id: uuid.UUID | None = None
    customer_id: uuid.UUID | None = None
    is_active: bool | None = None

    @field_validator("full_name")
    @classmethod
    def strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("Имя не может быть пустым")
        return value

    @model_validator(mode="after")
    def reject_null_for_required(self) -> "UserUpdate":
        for field in ("full_name", "role", "is_active"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"Поле {field} не может быть пустым")
        return self


class PasswordResetRequest(APIModel):
    new_password: str = Field(min_length=10, max_length=128)


class LoginMembershipOption(ReadModel):
    tenant_name: str
    tenant_slug: str
