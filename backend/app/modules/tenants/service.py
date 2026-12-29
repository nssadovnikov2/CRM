import re
import uuid
from dataclasses import dataclass
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, ValidationAppError
from app.core.security import hash_password
from app.core.text import normalize_email
from app.modules.audit.service import record_audit
from app.modules.iam.enums import Role
from app.modules.iam.models import TenantMembership, User
from app.modules.notifications.defaults import ensure_default_templates
from app.modules.tenants.models import Tenant
from app.modules.tenants.schemas import TenantBootstrap, TenantUpdate

_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")


@dataclass
class BootstrapResult:
    tenant: Tenant
    admin: User
    membership: TenantMembership


def validate_timezone(value: str) -> None:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ConflictError("Неизвестный часовой пояс", code="INVALID_TIMEZONE") from exc


def _validate_currency(value: str) -> None:
    if not _CURRENCY_RE.match(value):
        raise ValidationAppError(
            "Валюта должна быть кодом ISO 4217 из трех букв",
            details={"fields": [{"path": "currency", "message": "Некорректный код валюты"}]},
        )


async def update_tenant(
    session: AsyncSession,
    *,
    tenant: Tenant,
    data: TenantUpdate,
    actor_user_id: uuid.UUID,
    request_id: str | None,
    ip_address: str | None,
) -> Tenant:
    fields = data.model_dump(exclude_unset=True)
    if not fields:
        return tenant

    if "timezone" in fields:
        validate_timezone(fields["timezone"])
    if "currency" in fields:
        _validate_currency(fields["currency"])

    # Locks for timezone/currency once appointments/payments exist are enforced in later iterations.
    changes: dict[str, dict[str, object]] = {}
    for key, new_value in fields.items():
        old_value = getattr(tenant, key)
        if old_value != new_value:
            setattr(tenant, key, new_value)
            changes[key] = {"from": old_value, "to": new_value}

    if not changes:
        return tenant

    if "currency" in changes:
        # While the organization has no appointments/payments yet, services follow the new currency.
        from app.modules.catalog.models import Service

        await session.execute(
            update(Service).where(Service.tenant_id == tenant.id).values(currency=tenant.currency)
        )

    record_audit(
        session,
        tenant_id=tenant.id,
        actor_user_id=actor_user_id,
        action="TENANT_SETTINGS_UPDATED",
        entity_type="tenant",
        entity_id=tenant.id,
        summary="Изменены настройки организации",
        changes=changes,
        request_id=request_id,
        ip_address=ip_address,
    )
    await session.commit()
    await session.refresh(tenant)
    return tenant


async def bootstrap_tenant(session: AsyncSession, data: TenantBootstrap) -> BootstrapResult:
    validate_timezone(data.timezone)

    existing_slug = await session.scalar(select(Tenant.id).where(Tenant.slug == data.slug))
    if existing_slug:
        raise ConflictError("Организация с таким slug уже существует", code="DUPLICATE_SLUG")

    email = normalize_email(str(data.admin_email))
    existing_email = await session.scalar(select(User.id).where(User.email == email))
    if existing_email:
        raise ConflictError("Пользователь с таким email уже существует", code="DUPLICATE_EMAIL")

    tenant = Tenant(
        name=data.name,
        slug=data.slug,
        timezone=data.timezone,
        currency=data.currency,
    )
    session.add(tenant)
    await session.flush()

    admin = User(
        email=email,
        password_hash=hash_password(data.admin_password),
        full_name=data.admin_full_name,
    )
    session.add(admin)
    await session.flush()

    membership = TenantMembership(
        tenant_id=tenant.id,
        user_id=admin.id,
        role=Role.ADMIN.value,
    )
    session.add(membership)
    await session.flush()

    await ensure_default_templates(session, tenant.id)

    record_audit(
        session,
        tenant_id=tenant.id,
        actor_user_id=None,
        action="TENANT_CREATED",
        entity_type="tenant",
        entity_id=tenant.id,
        summary=f"Создана организация «{tenant.name}»",
        changes={"name": tenant.name, "slug": tenant.slug, "timezone": tenant.timezone},
    )
    record_audit(
        session,
        tenant_id=tenant.id,
        actor_user_id=None,
        action="USER_CREATED",
        entity_type="user",
        entity_id=admin.id,
        summary=f"Создан администратор {admin.email}",
        changes={"email": admin.email, "role": Role.ADMIN.value},
    )
    await session.commit()
    await session.refresh(tenant)
    await session.refresh(admin)
    await session.refresh(membership)
    return BootstrapResult(tenant=tenant, admin=admin, membership=membership)
