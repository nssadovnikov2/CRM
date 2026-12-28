import uuid
from dataclasses import dataclass

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.db import get_db
from app.core.errors import ForbiddenError, UnauthorizedError
from app.core.security import decode_access_token
from app.modules.iam.enums import Role
from app.modules.iam.models import TenantMembership, User
from app.modules.tenants.models import Tenant

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass
class AuthContext:
    user: User
    tenant: Tenant
    membership: TenantMembership
    request_id: str | None = None
    ip_address: str | None = None

    @property
    def tenant_id(self) -> uuid.UUID:
        return self.tenant.id

    @property
    def user_id(self) -> uuid.UUID:
        return self.user.id


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


async def get_current_context(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    session: AsyncSession = Depends(get_db),
) -> AuthContext:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise UnauthorizedError()

    payload = decode_access_token(credentials.credentials)
    membership = await session.scalar(
        select(TenantMembership)
        .where(
            TenantMembership.id == payload.membership_id,
            TenantMembership.user_id == payload.user_id,
            TenantMembership.tenant_id == payload.tenant_id,
        )
        .options(
            joinedload(TenantMembership.user),
            joinedload(TenantMembership.tenant),
        )
        .execution_options(populate_existing=True)
    )
    if membership is None or not membership.is_active:
        raise UnauthorizedError("Сессия недействительна", code="SESSION_REVOKED")
    if not membership.user.is_active:
        raise UnauthorizedError("Учётная запись отключена", code="USER_DISABLED")
    if not membership.tenant.is_active:
        raise UnauthorizedError("Организация недоступна", code="TENANT_ACCESS_DENIED")

    return AuthContext(
        user=membership.user,
        tenant=membership.tenant,
        membership=membership,
        request_id=getattr(request.state, "request_id", None),
        ip_address=client_ip(request),
    )


def require_roles(*roles: Role):
    allowed = {role.value for role in roles}

    async def dependency(ctx: AuthContext = Depends(get_current_context)) -> AuthContext:
        if ctx.membership.role not in allowed:
            raise ForbiddenError()
        return ctx

    return dependency


require_admin = require_roles(Role.ADMIN)
require_staff = require_roles(Role.ADMIN, Role.EMPLOYEE)
require_authenticated = get_current_context
