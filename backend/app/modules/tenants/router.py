from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AuthContext, get_current_context, get_db, require_admin
from app.modules.tenants.schemas import TenantRead, TenantUpdate
from app.modules.tenants.service import update_tenant

router = APIRouter(prefix="/tenant", tags=["tenant"])


@router.get("", response_model=TenantRead)
async def get_tenant(ctx: AuthContext = Depends(get_current_context)) -> TenantRead:
    return TenantRead.model_validate(ctx.tenant)


@router.patch("", response_model=TenantRead)
async def patch_tenant(
    payload: TenantUpdate,
    ctx: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> TenantRead:
    tenant = await update_tenant(
        session,
        tenant=ctx.tenant,
        data=payload,
        actor_user_id=ctx.user.id,
        request_id=ctx.request_id,
        ip_address=ctx.ip_address,
    )
    return TenantRead.model_validate(tenant)
