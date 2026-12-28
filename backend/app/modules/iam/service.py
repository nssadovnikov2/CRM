import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.errors import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
    ValidationAppError,
)
from app.core.rate_limit import check_rate_limit
from app.core.security import (
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    refresh_token_expiry,
    verify_password,
)
from app.core.text import normalize_email
from app.modules.audit.service import record_audit
from app.modules.iam.enums import Role
from app.modules.iam.models import RefreshToken, TenantMembership, User
from app.modules.iam.schemas import (
    PasswordResetRequest,
    TenantUserRead,
    UserCreate,
    UserUpdate,
)
from app.modules.tenants.models import Tenant

_DUMMY_HASH = hash_password("dummy-password-for-timing-protection")


@dataclass
class IssuedSession:
    access_token: str
    expires_in: int
    refresh_raw: str
    user: User
    tenant: Tenant
    membership: TenantMembership


def _now() -> datetime:
    return datetime.now(UTC)


def _short_ua(user_agent: str | None) -> str | None:
    if not user_agent:
        return None
    return user_agent[:500]


def _principal_is_active(user: User, membership: TenantMembership, tenant: Tenant) -> bool:
    return bool(user.is_active and membership.is_active and tenant.is_active)


async def _issue_refresh_token(
    session: AsyncSession,
    membership: TenantMembership,
    *,
    family_id: uuid.UUID | None,
    ip_address: str | None,
    user_agent: str | None,
) -> tuple[str, RefreshToken]:
    raw, token_hash = generate_refresh_token()
    token = RefreshToken(
        user_id=membership.user_id,
        tenant_id=membership.tenant_id,
        membership_id=membership.id,
        family_id=family_id or uuid.uuid4(),
        token_hash=token_hash,
        expires_at=refresh_token_expiry(),
        ip_address=ip_address,
        user_agent=_short_ua(user_agent),
    )
    session.add(token)
    await session.flush()
    return raw, token


def _build_issued(membership: TenantMembership, raw_refresh: str) -> IssuedSession:
    access_token, expires_in = create_access_token(
        user_id=membership.user_id,
        tenant_id=membership.tenant_id,
        membership_id=membership.id,
        role=membership.role,
    )
    return IssuedSession(
        access_token=access_token,
        expires_in=expires_in,
        refresh_raw=raw_refresh,
        user=membership.user,
        tenant=membership.tenant,
        membership=membership,
    )


async def _revoke_family(session: AsyncSession, family_id: uuid.UUID, now: datetime) -> None:
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )


async def _get_locked_token(session: AsyncSession, raw: str | None) -> RefreshToken:
    if not raw:
        raise UnauthorizedError("Сессия не найдена", code="UNAUTHENTICATED")
    token = await session.scalar(
        select(RefreshToken)
        .where(RefreshToken.token_hash == hash_refresh_token(raw))
        .with_for_update(of=RefreshToken)
    )
    if token is None:
        raise UnauthorizedError("Сессия не найдена", code="UNAUTHENTICATED")
    return token


async def _assert_refresh_usable(session: AsyncSession, token: RefreshToken) -> None:
    """Checks revocation/expiry. Commits when revoking a token family on reuse."""
    now = _now()
    if token.revoked_at is not None:
        await _revoke_family(session, token.family_id, now)
        await session.commit()
        raise UnauthorizedError(
            "Обнаружено повторное использование токена. Войдите снова",
            code="TOKEN_REUSE_DETECTED",
        )
    if token.expires_at <= now:
        raise UnauthorizedError("Сессия истекла. Войдите снова", code="TOKEN_EXPIRED")


async def login(
    session: AsyncSession,
    *,
    email: str,
    password: str,
    tenant_slug: str | None,
    ip_address: str | None,
    user_agent: str | None,
) -> IssuedSession:
    normalized_email = normalize_email(email)
    check_rate_limit(f"{ip_address or 'unknown'}:{normalized_email}")

    user = await session.scalar(select(User).where(User.email == normalized_email))
    if user is None:
        verify_password(password, _DUMMY_HASH)
        raise UnauthorizedError("Неверный email или пароль", code="INVALID_CREDENTIALS")
    if not verify_password(password, user.password_hash):
        raise UnauthorizedError("Неверный email или пароль", code="INVALID_CREDENTIALS")
    if not user.is_active:
        raise ForbiddenError("Учётная запись отключена", code="USER_DISABLED")

    memberships = list(
        (
            await session.execute(
                select(TenantMembership)
                .where(
                    TenantMembership.user_id == user.id,
                    TenantMembership.is_active.is_(True),
                )
                .options(
                    joinedload(TenantMembership.user),
                    joinedload(TenantMembership.tenant),
                )
            )
        )
        .scalars()
        .all()
    )
    active = [m for m in memberships if m.tenant.is_active]
    if not active:
        raise ForbiddenError("Нет доступа к организациям", code="TENANT_ACCESS_DENIED")

    if tenant_slug:
        membership = next((m for m in active if m.tenant.slug == tenant_slug), None)
        if membership is None:
            raise ForbiddenError("Нет доступа к организации", code="TENANT_ACCESS_DENIED")
    elif len(active) == 1:
        membership = active[0]
    else:
        options = [
            {"tenant_name": m.tenant.name, "tenant_slug": m.tenant.slug}
            for m in sorted(active, key=lambda item: item.tenant.name.lower())
        ]
        raise ConflictError(
            "Выберите организацию для входа",
            code="TENANT_SELECTION_REQUIRED",
            details={"memberships": options},
        )

    raw_refresh, _ = await _issue_refresh_token(
        session, membership, family_id=None, ip_address=ip_address, user_agent=user_agent
    )
    user.last_login_at = _now()
    issued = _build_issued(membership, raw_refresh)
    await session.commit()
    return issued


async def refresh_session(
    session: AsyncSession,
    *,
    raw_refresh: str | None,
    ip_address: str | None,
    user_agent: str | None,
) -> IssuedSession:
    token = await _get_locked_token(session, raw_refresh)
    await _assert_refresh_usable(session, token)

    membership = token.membership
    user = token.user
    if not _principal_is_active(user, membership, token.tenant):
        await _revoke_family(session, token.family_id, _now())
        await session.commit()
        raise UnauthorizedError("Сессия недействительна", code="SESSION_REVOKED")

    now = _now()
    token.revoked_at = now
    new_raw, new_token = await _issue_refresh_token(
        session,
        membership,
        family_id=token.family_id,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    token.replaced_by_id = new_token.id
    issued = _build_issued(membership, new_raw)
    await session.commit()
    return issued


async def logout(session: AsyncSession, raw_refresh: str | None) -> None:
    if not raw_refresh:
        return
    token = await session.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(raw_refresh))
    )
    if token is not None and token.revoked_at is None:
        await _revoke_family(session, token.family_id, _now())
        await session.commit()


async def switch_tenant(
    session: AsyncSession,
    *,
    raw_refresh: str | None,
    tenant_slug: str,
    ip_address: str | None,
    user_agent: str | None,
) -> IssuedSession:
    token = await _get_locked_token(session, raw_refresh)
    await _assert_refresh_usable(session, token)
    if not token.user.is_active:
        raise ForbiddenError("Учётная запись отключена", code="USER_DISABLED")

    target = await session.scalar(
        select(TenantMembership)
        .join(Tenant, Tenant.id == TenantMembership.tenant_id)
        .where(
            TenantMembership.user_id == token.user_id,
            TenantMembership.is_active.is_(True),
            Tenant.slug == tenant_slug,
            Tenant.is_active.is_(True),
        )
        .options(
            joinedload(TenantMembership.user),
            joinedload(TenantMembership.tenant),
        )
    )
    if target is None:
        raise ForbiddenError("Нет доступа к организации", code="TENANT_ACCESS_DENIED")

    now = _now()
    await _revoke_family(session, token.family_id, now)
    raw, _ = await _issue_refresh_token(
        session, target, family_id=None, ip_address=ip_address, user_agent=user_agent
    )
    issued = _build_issued(target, raw)
    await session.commit()
    return issued


async def change_password(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    current_password: str,
    new_password: str,
) -> None:
    user = await session.get(User, user_id)
    if user is None:
        raise UnauthorizedError()
    if not verify_password(current_password, user.password_hash):
        raise ValidationAppError(
            "Неверный текущий пароль",
            code="INVALID_CURRENT_PASSWORD",
            details={"fields": [{"path": "current_password", "message": "Неверный текущий пароль"}]},
        )
    user.password_hash = hash_password(new_password)
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=_now())
    )
    await session.commit()


# ---------------------------------------------------------------------------
# Tenant users / access management
# ---------------------------------------------------------------------------


def membership_to_read(membership: TenantMembership) -> TenantUserRead:
    return TenantUserRead(
        id=membership.user_id,
        membership_id=membership.id,
        email=membership.user.email,
        full_name=membership.user.full_name,
        role=Role(membership.role),
        employee_id=membership.employee_id,
        customer_id=membership.customer_id,
        is_active=membership.is_active,
        last_login_at=membership.user.last_login_at,
        created_at=membership.created_at,
    )


def _validate_role_link_rules(
    role: str, employee_id: uuid.UUID | None, customer_id: uuid.UUID | None
) -> None:
    fields: list[dict[str, str]] = []
    if role == Role.EMPLOYEE.value and employee_id is None:
        fields.append({"path": "employee_id", "message": "Для роли EMPLOYEE требуется сотрудник"})
    if role == Role.CUSTOMER.value and customer_id is None:
        fields.append({"path": "customer_id", "message": "Для роли CUSTOMER требуется клиент"})
    if role == Role.CUSTOMER.value and employee_id is not None:
        fields.append({"path": "employee_id", "message": "Клиент не может быть привязан к сотруднику"})
    if role != Role.CUSTOMER.value and customer_id is not None:
        fields.append({"path": "customer_id", "message": "Профиль клиента допустим только для CUSTOMER"})
    if fields:
        raise ValidationAppError(details={"fields": fields})


async def _validate_membership_links(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    role: str,
    employee_id: uuid.UUID | None,
    customer_id: uuid.UUID | None,
    exclude_membership_id: uuid.UUID | None = None,
) -> None:
    _validate_role_link_rules(role, employee_id, customer_id)

    if employee_id is not None:
        from app.modules.employees.models import Employee

        exists = await session.scalar(
            select(Employee.id).where(Employee.id == employee_id, Employee.tenant_id == tenant_id)
        )
        if exists is None:
            raise ValidationAppError(
                "Сотрудник не найден",
                details={"fields": [{"path": "employee_id", "message": "Сотрудник не найден"}]},
            )
        linked_stmt = select(TenantMembership.id).where(
            TenantMembership.tenant_id == tenant_id,
            TenantMembership.employee_id == employee_id,
        )
        if exclude_membership_id is not None:
            linked_stmt = linked_stmt.where(TenantMembership.id != exclude_membership_id)
        if await session.scalar(linked_stmt) is not None:
            raise ConflictError(
                "Этот профиль сотрудника уже привязан к другому пользователю",
                code="LINKED_ACCOUNT_EXISTS",
            )

    if customer_id is not None:
        from app.modules.customers.models import Customer

        exists = await session.scalar(
            select(Customer.id).where(Customer.id == customer_id, Customer.tenant_id == tenant_id)
        )
        if exists is None:
            raise ValidationAppError(
                "Клиент не найден",
                details={"fields": [{"path": "customer_id", "message": "Клиент не найден"}]},
            )
        linked_stmt = select(TenantMembership.id).where(
            TenantMembership.tenant_id == tenant_id,
            TenantMembership.customer_id == customer_id,
        )
        if exclude_membership_id is not None:
            linked_stmt = linked_stmt.where(TenantMembership.id != exclude_membership_id)
        if await session.scalar(linked_stmt) is not None:
            raise ConflictError(
                "Этот профиль клиента уже привязан к другому пользователю",
                code="LINKED_ACCOUNT_EXISTS",
            )


async def list_users(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    page: int,
    page_size: int,
    q: str | None = None,
    role: Role | None = None,
) -> tuple[list[TenantMembership], int]:
    conditions = [TenantMembership.tenant_id == tenant_id]
    if role is not None:
        conditions.append(TenantMembership.role == role.value)
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        conditions.append(or_(User.full_name.ilike(pattern), User.email.ilike(pattern)))

    count_stmt = (
        select(func.count())
        .select_from(TenantMembership)
        .join(User, User.id == TenantMembership.user_id)
        .where(*conditions)
    )
    total = int(await session.scalar(count_stmt) or 0)
    stmt = (
        select(TenantMembership)
        .join(User, User.id == TenantMembership.user_id)
        .where(*conditions)
        .options(joinedload(TenantMembership.user), joinedload(TenantMembership.tenant))
        .order_by(User.full_name.asc(), User.email.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    rows = list((await session.execute(stmt)).scalars().all())
    return rows, total


async def _get_membership(
    session: AsyncSession, *, tenant_id: uuid.UUID, user_id: uuid.UUID
) -> TenantMembership:
    membership = await session.scalar(
        select(TenantMembership)
        .where(TenantMembership.tenant_id == tenant_id, TenantMembership.user_id == user_id)
        .options(joinedload(TenantMembership.user), joinedload(TenantMembership.tenant))
        .execution_options(populate_existing=True)
    )
    if membership is None:
        raise NotFoundError("Пользователь не найден")
    return membership


async def get_user(
    session: AsyncSession, *, tenant_id: uuid.UUID, user_id: uuid.UUID
) -> TenantUserRead:
    membership = await _get_membership(session, tenant_id=tenant_id, user_id=user_id)
    return membership_to_read(membership)


async def create_user(
    session: AsyncSession,
    *,
    actor: User,
    tenant_id: uuid.UUID,
    data: UserCreate,
    request_id: str | None,
    ip_address: str | None,
) -> TenantUserRead:
    email = normalize_email(str(data.email))
    existing = await session.scalar(select(User.id).where(User.email == email))
    if existing is not None:
        raise ConflictError("Пользователь с таким email уже существует", code="DUPLICATE_EMAIL")

    await _validate_membership_links(
        session,
        tenant_id=tenant_id,
        role=data.role.value,
        employee_id=data.employee_id,
        customer_id=data.customer_id,
    )

    user = User(
        email=email,
        password_hash=hash_password(data.password),
        full_name=data.full_name,
    )
    session.add(user)
    await session.flush()
    membership = TenantMembership(
        tenant_id=tenant_id,
        user_id=user.id,
        role=data.role.value,
        employee_id=data.employee_id,
        customer_id=data.customer_id,
    )
    session.add(membership)
    await session.flush()
    membership.user = user

    record_audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor.id,
        action="USER_CREATED",
        entity_type="user",
        entity_id=user.id,
        summary=f"Создан пользователь {user.email} ({data.role.value})",
        changes={
            "email": user.email,
            "full_name": user.full_name,
            "role": data.role.value,
            "employee_id": data.employee_id,
            "customer_id": data.customer_id,
        },
        request_id=request_id,
        ip_address=ip_address,
    )
    await session.commit()
    return membership_to_read(membership)


async def update_user(
    session: AsyncSession,
    *,
    actor: User,
    actor_membership: TenantMembership,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    data: UserUpdate,
    request_id: str | None,
    ip_address: str | None,
) -> TenantUserRead:
    membership = await _get_membership(session, tenant_id=tenant_id, user_id=user_id)
    fields = data.model_dump(exclude_unset=True)
    if not fields:
        return membership_to_read(membership)

    is_self = membership.id == actor_membership.id
    if is_self and fields.get("is_active") is False:
        raise ValidationAppError(
            "Нельзя деактивировать собственную учётную запись",
            details={"fields": [{"path": "is_active", "message": "Нельзя деактивировать себя"}]},
        )
    if is_self and "role" in fields and fields["role"] != Role.ADMIN:
        raise ValidationAppError(
            "Нельзя снять роль администратора с себя",
            details={"fields": [{"path": "role", "message": "Нельзя изменить свою роль"}]},
        )

    new_role = fields.get("role", membership.role)
    new_role_value = new_role.value if isinstance(new_role, Role) else str(new_role)
    new_employee_id = fields.get("employee_id", membership.employee_id)
    new_customer_id = fields.get("customer_id", membership.customer_id)

    if any(key in fields for key in ("role", "employee_id", "customer_id")):
        await _validate_membership_links(
            session,
            tenant_id=tenant_id,
            role=new_role_value,
            employee_id=new_employee_id,
            customer_id=new_customer_id,
            exclude_membership_id=membership.id,
        )

    changes: dict[str, dict[str, object]] = {}
    if "full_name" in fields and fields["full_name"] != membership.user.full_name:
        changes["full_name"] = {"from": membership.user.full_name, "to": fields["full_name"]}
        membership.user.full_name = fields["full_name"]
    for attr in ("role", "employee_id", "customer_id", "is_active"):
        if attr in fields:
            new_value = fields[attr].value if isinstance(fields[attr], Role) else fields[attr]
            old_value = getattr(membership, attr)
            if old_value != new_value:
                changes[attr] = {"from": old_value, "to": new_value}
                setattr(membership, attr, new_value)

    if not changes:
        return membership_to_read(membership)

    if fields.get("is_active") is False:
        await session.execute(
            update(RefreshToken)
            .where(RefreshToken.membership_id == membership.id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=_now())
        )

    record_audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor.id,
        action="USER_UPDATED",
        entity_type="user",
        entity_id=user_id,
        summary=f"Изменён доступ пользователя {membership.user.email}",
        changes=changes,
        request_id=request_id,
        ip_address=ip_address,
    )
    await session.commit()
    return membership_to_read(membership)


async def reset_password(
    session: AsyncSession,
    *,
    actor: User,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    data: PasswordResetRequest,
    request_id: str | None,
    ip_address: str | None,
) -> None:
    membership = await _get_membership(session, tenant_id=tenant_id, user_id=user_id)
    membership.user.password_hash = hash_password(data.new_password)
    await session.execute(
        update(RefreshToken)
        .where(
            RefreshToken.user_id == user_id,
            RefreshToken.tenant_id == tenant_id,
            RefreshToken.revoked_at.is_(None),
        )
        .values(revoked_at=_now())
    )
    record_audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor.id,
        action="USER_PASSWORD_RESET",
        entity_type="user",
        entity_id=user_id,
        summary=f"Сброшен пароль пользователя {membership.user.email}",
        request_id=request_id,
        ip_address=ip_address,
    )
    await session.commit()
