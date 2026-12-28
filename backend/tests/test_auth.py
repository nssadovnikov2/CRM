import uuid

import httpx
from sqlalchemy import select

from app.core.config import settings
from app.core.db import SessionLocal
from app.modules.iam.enums import Role
from app.modules.iam.models import TenantMembership
from tests.helpers import bearer, login


async def test_login_me_refresh_logout(client, tenant_factory):
    tenant = await tenant_factory()
    data = await login(client, tenant)
    assert data["token_type"] == "bearer"
    assert data["expires_in"] == settings.access_token_ttl_minutes * 60
    assert data["tenant"]["id"] == str(tenant.id)
    assert data["membership"]["role"] == "ADMIN"

    me = await client.get("/api/v1/auth/me", headers=bearer(data["access_token"]))
    assert me.status_code == 200
    assert me.json()["user"]["email"] == tenant.email

    assert client.cookies.get(settings.refresh_cookie_name)
    refreshed = await client.post("/api/v1/auth/refresh")
    assert refreshed.status_code == 200
    assert refreshed.json()["access_token"] != data["access_token"]
    me2 = await client.get("/api/v1/auth/me", headers=bearer(refreshed.json()["access_token"]))
    assert me2.status_code == 200

    logout = await client.post("/api/v1/auth/logout")
    assert logout.status_code == 204
    again = await client.post("/api/v1/auth/refresh")
    assert again.status_code == 401
    # Cookie was cleared by the logout response.
    assert not client.cookies.get(settings.refresh_cookie_name)


async def test_login_invalid_credentials(client, tenant_factory):
    tenant = await tenant_factory()
    response = await client.post(
        "/api/v1/auth/login", json={"email": tenant.email, "password": "wrong-password"}
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_CREDENTIALS"
    assert response.json()["error"]["request_id"]

    unknown = await client.post(
        "/api/v1/auth/login", json={"email": "nobody@example.org", "password": "whatever12345"}
    )
    assert unknown.status_code == 401
    assert unknown.json()["error"]["code"] == "INVALID_CREDENTIALS"


async def test_refresh_token_rotation_and_reuse_detection(client, tenant_factory):
    tenant = await tenant_factory()
    await login(client, tenant)
    old_cookie = client.cookies.get(settings.refresh_cookie_name)
    assert old_cookie

    first_refresh = await client.post("/api/v1/auth/refresh")
    assert first_refresh.status_code == 200
    new_cookie = client.cookies.get(settings.refresh_cookie_name)
    assert new_cookie and new_cookie != old_cookie

    # Replaying the already rotated token must fail and revoke the whole family.
    transport = httpx.ASGITransport(app=client._transport.app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as replay_client:
        replay = await replay_client.post(
            "/api/v1/auth/refresh", headers={"Cookie": f"{settings.refresh_cookie_name}={old_cookie}"}
        )
    assert replay.status_code == 401
    assert replay.json()["error"]["code"] == "TOKEN_REUSE_DETECTED"

    # The token issued by the legitimate refresh is revoked as part of the family.
    after_reuse = await client.post("/api/v1/auth/refresh")
    assert after_reuse.status_code == 401


async def test_refresh_requires_cookie_and_valid_origin(client, tenant_factory):
    no_cookie = await client.post("/api/v1/auth/refresh")
    assert no_cookie.status_code == 401
    assert no_cookie.json()["error"]["code"] == "UNAUTHENTICATED"

    tenant = await tenant_factory()
    await login(client, tenant)
    bad_origin = await client.post(
        "/api/v1/auth/refresh", headers={"Origin": "https://evil.example.com"}
    )
    assert bad_origin.status_code == 403
    assert bad_origin.json()["error"]["code"] == "ORIGIN_NOT_ALLOWED"


async def test_login_rate_limit(client, tenant_factory, monkeypatch):
    tenant = await tenant_factory()
    monkeypatch.setattr(settings, "login_rate_limit", 3)
    for _ in range(3):
        response = await client.post(
            "/api/v1/auth/login", json={"email": tenant.email, "password": "wrong-password"}
        )
        assert response.status_code == 401
    limited = await client.post(
        "/api/v1/auth/login", json={"email": tenant.email, "password": tenant.password}
    )
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "RATE_LIMITED"


async def test_access_token_required_and_tenant_consistency(client, tenant_factory):
    response = await client.get("/api/v1/tenant")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"

    bad = await client.get("/api/v1/tenant", headers={"Authorization": "Bearer not-a-jwt"})
    assert bad.status_code == 401
    assert bad.json()["error"]["code"] == "INVALID_TOKEN"

    tenant = await tenant_factory()
    data = await login(client, tenant)
    token = data["access_token"]

    # Corrupt the tid claim but keep valid signature with the same secret.
    import jwt

    payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    payload["tid"] = str(uuid.uuid4())
    forged = jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)
    denied = await client.get("/api/v1/tenant", headers=bearer(forged))
    assert denied.status_code == 401


async def test_login_requires_tenant_selection_and_switch(client, tenant_factory, other_tenant_factory):
    tenant_a = await tenant_factory()
    tenant_b = await other_tenant_factory()

    # Add the same user as an admin to the second organization.
    async with SessionLocal() as session:
        session.add(
            TenantMembership(
                tenant_id=tenant_b.id,
                user_id=tenant_a.admin_id,
                role=Role.ADMIN.value,
            )
        )
        await session.commit()

    ambiguous = await client.post(
        "/api/v1/auth/login", json={"email": tenant_a.email, "password": tenant_a.password}
    )
    assert ambiguous.status_code == 409
    error = ambiguous.json()["error"]
    assert error["code"] == "TENANT_SELECTION_REQUIRED"
    slugs = {item["tenant_slug"] for item in error["details"]["memberships"]}
    assert slugs == {tenant_a.slug, tenant_b.slug}

    data = await login(client, tenant_a, tenant_slug=tenant_a.slug)
    assert data["tenant"]["slug"] == tenant_a.slug

    switched = await client.post(
        "/api/v1/auth/switch-tenant", json={"tenant_slug": tenant_b.slug}
    )
    assert switched.status_code == 200
    assert switched.json()["tenant"]["slug"] == tenant_b.slug
    me = await client.get(
        "/api/v1/auth/me", headers=bearer(switched.json()["access_token"])
    )
    assert me.json()["tenant"]["slug"] == tenant_b.slug

    denied_switch = await client.post(
        "/api/v1/auth/switch-tenant", json={"tenant_slug": "does-not-exist"}
    )
    assert denied_switch.status_code == 403
    assert denied_switch.json()["error"]["code"] == "TENANT_ACCESS_DENIED"


async def test_change_password_revokes_sessions(client, tenant_factory):
    tenant = await tenant_factory()
    data = await login(client, tenant)
    token = data["access_token"]

    wrong = await client.post(
        "/api/v1/auth/change-password",
        headers=bearer(token),
        json={"current_password": "wrong", "new_password": "newpassword12345"},
    )
    assert wrong.status_code == 422
    assert wrong.json()["error"]["code"] == "INVALID_CURRENT_PASSWORD"

    changed = await client.post(
        "/api/v1/auth/change-password",
        headers=bearer(token),
        json={"current_password": tenant.password, "new_password": "newpassword12345"},
    )
    assert changed.status_code == 204
    assert not client.cookies.get(settings.refresh_cookie_name)

    refresh = await client.post("/api/v1/auth/refresh")
    assert refresh.status_code == 401

    old_login = await client.post(
        "/api/v1/auth/login", json={"email": tenant.email, "password": tenant.password}
    )
    assert old_login.status_code == 401
    new_login = await client.post(
        "/api/v1/auth/login", json={"email": tenant.email, "password": "newpassword12345"}
    )
    assert new_login.status_code == 200


async def test_inactive_membership_blocks_login_and_access(client, tenant_factory):
    tenant = await tenant_factory()
    data = await login(client, tenant)
    token = data["access_token"]
    async with SessionLocal() as session:
        membership = await session.scalar(
            select(TenantMembership).where(TenantMembership.id == tenant.membership_id)
        )
        membership.is_active = False
        await session.commit()

    me = await client.get("/api/v1/auth/me", headers=bearer(token))
    assert me.status_code == 401
    assert me.json()["error"]["code"] == "SESSION_REVOKED"
    relogin = await client.post(
        "/api/v1/auth/login", json={"email": tenant.email, "password": tenant.password}
    )
    assert relogin.status_code == 403
    assert relogin.json()["error"]["code"] == "TENANT_ACCESS_DENIED"
