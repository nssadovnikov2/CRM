import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    AuthContext,
    client_ip,
    get_current_context,
    get_db,
    require_admin,
)
from app.core.config import settings
from app.core.errors import AppError, ForbiddenError, error_response
from app.core.schemas import Page
from app.modules.iam import service as iam_service
from app.modules.iam.enums import Role
from app.modules.iam.schemas import (
    ChangePasswordRequest,
    LoginRequest,
    MembershipRead,
    PasswordResetRequest,
    SessionResponse,
    TenantSummary,
    TenantSwitchRequest,
    TenantUserRead,
    TokenResponse,
    UserCreate,
    UserRead,
    UserUpdate,
)

router = APIRouter(tags=["auth"])


def _cookie_path() -> str:
    return f"{settings.api_v1_prefix}/auth"


def _set_refresh_cookie(response: Response, raw_token: str) -> None:
    response.set_cookie(
        key=settings.refresh_cookie_name,
        value=raw_token,
        max_age=settings.refresh_token_ttl_days * 24 * 60 * 60,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        path=_cookie_path(),
    )


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(
        key=settings.refresh_cookie_name,
        path=_cookie_path(),
        secure=settings.cookie_secure,
        httponly=True,
        samesite=settings.cookie_samesite,
    )


def _verify_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    if not origin:
        return
    allowed = {item.rstrip("/") for item in settings.cors_origin_list}
    if origin.rstrip("/") not in allowed:
        raise ForbiddenError("Источник запроса не разрешён", code="ORIGIN_NOT_ALLOWED")


def _token_response(issued: iam_service.IssuedSession) -> TokenResponse:
    return TokenResponse(
        access_token=issued.access_token,
        expires_in=issued.expires_in,
        user=UserRead.model_validate(issued.user),
        tenant=TenantSummary.model_validate(issued.tenant),
        membership=MembershipRead.model_validate(issued.membership),
    )


def _session_response(ctx: AuthContext) -> SessionResponse:
    return SessionResponse(
        user=UserRead.model_validate(ctx.user),
        tenant=TenantSummary.model_validate(ctx.tenant),
        membership=MembershipRead.model_validate(ctx.membership),
    )


def _cleared_cookie_error(request: Request, exc: AppError) -> JSONResponse | None:
    if exc.status_code != 401:
        return None
    response = error_response(
        request,
        status_code=exc.status_code,
        code=exc.code,
        message=exc.message,
        details=exc.details,
    )
    _clear_refresh_cookie(response)
    return response


@router.post("/auth/login", response_model=TokenResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db),
) -> TokenResponse:
    issued = await iam_service.login(
        session,
        email=str(payload.email),
        password=payload.password,
        tenant_slug=payload.tenant_slug,
        ip_address=client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    _set_refresh_cookie(response, issued.refresh_raw)
    return _token_response(issued)


@router.post("/auth/refresh", response_model=TokenResponse)
async def refresh(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db),
) -> Any:
    _verify_origin(request)
    raw = request.cookies.get(settings.refresh_cookie_name)
    try:
        issued = await iam_service.refresh_session(
            session,
            raw_refresh=raw,
            ip_address=client_ip(request),
            user_agent=request.headers.get("user-agent"),
        )
    except AppError as exc:
        cleared = _cleared_cookie_error(request, exc)
        if cleared is not None:
            return cleared
        raise
    _set_refresh_cookie(response, issued.refresh_raw)
    return _token_response(issued)


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db),
) -> None:
    _verify_origin(request)
    await iam_service.logout(session, request.cookies.get(settings.refresh_cookie_name))
    _clear_refresh_cookie(response)


@router.post("/auth/switch-tenant", response_model=TokenResponse)
async def switch_tenant(
    payload: TenantSwitchRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db),
) -> Any:
    _verify_origin(request)
    try:
        issued = await iam_service.switch_tenant(
            session,
            raw_refresh=request.cookies.get(settings.refresh_cookie_name),
            tenant_slug=payload.tenant_slug,
            ip_address=client_ip(request),
            user_agent=request.headers.get("user-agent"),
        )
    except AppError as exc:
        cleared = _cleared_cookie_error(request, exc)
        if cleared is not None:
            return cleared
        raise
    _set_refresh_cookie(response, issued.refresh_raw)
    return _token_response(issued)


@router.post("/auth/change-password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    payload: ChangePasswordRequest,
    response: Response,
    ctx: AuthContext = Depends(get_current_context),
    session: AsyncSession = Depends(get_db),
) -> None:
    await iam_service.change_password(
        session,
        user_id=ctx.user.id,
        current_password=payload.current_password,
        new_password=payload.new_password,
    )
    _clear_refresh_cookie(response)


@router.get("/auth/me", response_model=SessionResponse)
async def me(ctx: AuthContext = Depends(get_current_context)) -> SessionResponse:
    return _session_response(ctx)


@router.get("/users", response_model=Page[TenantUserRead], tags=["users"])
async def list_users(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    q: str | None = Query(default=None, max_length=100),
    role: Role | None = Query(default=None),
    ctx: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> Page[TenantUserRead]:
    rows, total = await iam_service.list_users(
        session, tenant_id=ctx.tenant_id, page=page, page_size=page_size, q=q, role=role
    )
    return Page(
        items=[iam_service.membership_to_read(row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post(
    "/users",
    response_model=TenantUserRead,
    status_code=status.HTTP_201_CREATED,
    tags=["users"],
)
async def create_user(
    payload: UserCreate,
    ctx: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> TenantUserRead:
    return await iam_service.create_user(
        session,
        actor=ctx.user,
        tenant_id=ctx.tenant_id,
        data=payload,
        request_id=ctx.request_id,
        ip_address=ctx.ip_address,
    )


@router.get("/users/{user_id}", response_model=TenantUserRead, tags=["users"])
async def get_user(
    user_id: uuid.UUID,
    ctx: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> TenantUserRead:
    return await iam_service.get_user(session, tenant_id=ctx.tenant_id, user_id=user_id)


@router.patch("/users/{user_id}", response_model=TenantUserRead, tags=["users"])
async def update_user(
    user_id: uuid.UUID,
    payload: UserUpdate,
    ctx: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> TenantUserRead:
    return await iam_service.update_user(
        session,
        actor=ctx.user,
        actor_membership=ctx.membership,
        tenant_id=ctx.tenant_id,
        user_id=user_id,
        data=payload,
        request_id=ctx.request_id,
        ip_address=ctx.ip_address,
    )


@router.post(
    "/users/{user_id}/reset-password",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["users"],
)
async def reset_password(
    user_id: uuid.UUID,
    payload: PasswordResetRequest,
    ctx: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> None:
    await iam_service.reset_password(
        session,
        actor=ctx.user,
        tenant_id=ctx.tenant_id,
        user_id=user_id,
        data=payload,
        request_id=ctx.request_id,
        ip_address=ctx.ip_address,
    )
