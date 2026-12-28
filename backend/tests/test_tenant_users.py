import uuid

from app.core.config import settings
from tests.helpers import bearer, login


async def test_get_and_update_tenant(client, tenant_factory):
    tenant = await tenant_factory()
    data = await login(client, tenant)
    headers = bearer(data["access_token"])

    got = await client.get("/api/v1/tenant", headers=headers)
    assert got.status_code == 200
    body = got.json()
    assert body["name"] == tenant.name
    assert body["timezone"] == "Europe/Moscow"
    assert body["slot_step_minutes"] == 15

    updated = await client.patch(
        "/api/v1/tenant",
        headers=headers,
        json={
            "description": "Кабинет лечебного массажа",
            "contact_phone": "+7 999 123-45-67",
            "address": "Москва, ул. Примерная, 1",
            "slot_step_minutes": 30,
            "min_lead_minutes": 60,
            "reminder_hours_before": 12,
        },
    )
    assert updated.status_code == 200
    body = updated.json()
    assert body["description"] == "Кабинет лечебного массажа"
    assert body["slot_step_minutes"] == 30
    assert body["min_lead_minutes"] == 60

    invalid_tz = await client.patch(
        "/api/v1/tenant", headers=headers, json={"timezone": "Mars/Olympus"}
    )
    assert invalid_tz.status_code == 409
    assert invalid_tz.json()["error"]["code"] == "INVALID_TIMEZONE"

    invalid_currency = await client.patch(
        "/api/v1/tenant", headers=headers, json={"currency": "rub"}
    )
    assert invalid_currency.status_code == 422

    unknown_field = await client.patch(
        "/api/v1/tenant", headers=headers, json={"tenant_id": str(uuid.uuid4())}
    )
    assert unknown_field.status_code == 422
    assert unknown_field.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_tenant_requires_auth(client):
    assert (await client.get("/api/v1/tenant")).status_code == 401
    assert (await client.patch("/api/v1/tenant", json={"name": "X"})).status_code == 401


async def test_users_crud_and_password_reset(client, tenant_factory):
    tenant = await tenant_factory()
    data = await login(client, tenant)
    headers = bearer(data["access_token"])

    created = await client.post(
        "/api/v1/users",
        headers=headers,
        json={
            "email": "Manager@Balance-CRM.ru",
            "full_name": "Мария Управляющая",
            "password": "manager12345",
            "role": "ADMIN",
        },
    )
    assert created.status_code == 201, created.text
    created_body = created.json()
    assert created_body["email"] == "manager@balance-crm.ru"
    assert created_body["role"] == "ADMIN"
    assert created_body["is_active"] is True
    manager_id = created_body["id"]

    duplicate = await client.post(
        "/api/v1/users",
        headers=headers,
        json={
            "email": "manager@balance-crm.ru",
            "full_name": "Дубликат",
            "password": "manager12345",
            "role": "ADMIN",
        },
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "DUPLICATE_EMAIL"

    listing = await client.get("/api/v1/users?page=1&page_size=10", headers=headers)
    assert listing.status_code == 200
    assert listing.json()["total"] == 2

    search = await client.get("/api/v1/users?q=мария", headers=headers)
    assert search.status_code == 200
    assert search.json()["total"] == 1
    assert search.json()["items"][0]["email"] == "manager@balance-crm.ru"

    got = await client.get(f"/api/v1/users/{manager_id}", headers=headers)
    assert got.status_code == 200

    updated = await client.patch(
        f"/api/v1/users/{manager_id}",
        headers=headers,
        json={"full_name": "Мария Петрова", "is_active": False},
    )
    assert updated.status_code == 200
    assert updated.json()["full_name"] == "Мария Петрова"
    assert updated.json()["is_active"] is False

    # Deactivated user cannot log in.
    blocked_login = await client.post(
        "/api/v1/auth/login", json={"email": "manager@balance-crm.ru", "password": "manager12345"}
    )
    assert blocked_login.status_code == 403

    reactivated = await client.patch(
        f"/api/v1/users/{manager_id}", headers=headers, json={"is_active": True}
    )
    assert reactivated.status_code == 200

    # Manager gets a session, then admin resets the password -> session is revoked.
    manager_client = await _new_client()
    async with manager_client:
        manager_login = await manager_client.post(
            "/api/v1/auth/login", json={"email": "manager@balance-crm.ru", "password": "manager12345"}
        )
        assert manager_login.status_code == 200
        reset = await client.post(
            f"/api/v1/users/{manager_id}/reset-password",
            headers=headers,
            json={"new_password": "newmanager12345"},
        )
        assert reset.status_code == 204
        refresh = await manager_client.post("/api/v1/auth/refresh")
        assert refresh.status_code == 401
        old_password = await manager_client.post(
            "/api/v1/auth/login", json={"email": "manager@balance-crm.ru", "password": "manager12345"}
        )
        assert old_password.status_code == 401
        new_password = await manager_client.post(
            "/api/v1/auth/login",
            json={"email": "manager@balance-crm.ru", "password": "newmanager12345"},
        )
        assert new_password.status_code == 200


async def test_admin_cannot_deactivate_or_demote_self(client, tenant_factory):
    tenant = await tenant_factory()
    data = await login(client, tenant)
    headers = bearer(data["access_token"])

    deactivate = await client.patch(
        f"/api/v1/users/{tenant.admin_id}", headers=headers, json={"is_active": False}
    )
    assert deactivate.status_code == 422

    demote = await client.patch(
        f"/api/v1/users/{tenant.admin_id}", headers=headers, json={"role": "EMPLOYEE"}
    )
    assert demote.status_code == 422


async def test_user_validation_mass_assignment_and_weak_password(client, tenant_factory):
    tenant = await tenant_factory()
    data = await login(client, tenant)
    headers = bearer(data["access_token"])

    tenant_id_mass_assignment = await client.post(
        "/api/v1/users",
        headers=headers,
        json={
            "email": "other@balance-crm.ru",
            "full_name": "Чужой",
            "password": "password12345",
            "role": "ADMIN",
            "tenant_id": str(uuid.uuid4()),
        },
    )
    assert tenant_id_mass_assignment.status_code == 422

    weak = await client.post(
        "/api/v1/users",
        headers=headers,
        json={
            "email": "weak@balance-crm.ru",
            "full_name": "Слабый пароль",
            "password": "short",
            "role": "ADMIN",
        },
    )
    assert weak.status_code == 422

    employee_without_profile = await client.post(
        "/api/v1/users",
        headers=headers,
        json={
            "email": "emp@balance-crm.ru",
            "full_name": "Сотрудник",
            "password": "password12345",
            "role": "EMPLOYEE",
        },
    )
    assert employee_without_profile.status_code == 422


async def test_tenant_isolation_for_users(client, tenant_factory, other_tenant_factory):
    tenant_a = await tenant_factory()
    tenant_b = await other_tenant_factory()
    data_a = await login(client, tenant_a)
    headers_a = bearer(data_a["access_token"])

    other_client = await _new_client()
    async with other_client:
        data_b = await login(other_client, tenant_b)
        token_b = data_b["access_token"]

    # Tenant A cannot read or modify tenant B's user.
    read = await client.get(f"/api/v1/users/{tenant_b.admin_id}", headers=headers_a)
    assert read.status_code == 404

    patch = await client.patch(
        f"/api/v1/users/{tenant_b.admin_id}", headers=headers_a, json={"full_name": "Взлом"}
    )
    assert patch.status_code == 404

    reset = await client.post(
        f"/api/v1/users/{tenant_b.admin_id}/reset-password",
        headers=headers_a,
        json={"new_password": "hacked123456"},
    )
    assert reset.status_code == 404

    # Tenant A token cannot be used to read tenant B's profile; lists are scoped.
    listing = await client.get("/api/v1/users", headers=headers_a)
    emails = {item["email"] for item in listing.json()["items"]}
    assert emails == {tenant_a.email}

    # Token B still works and is not affected by attempts from tenant A.
    me_b = await client.get("/api/v1/auth/me", headers=bearer(token_b))
    assert me_b.status_code == 200
    assert me_b.json()["tenant"]["id"] == str(tenant_b.id)


async def _new_client():
    import httpx

    from app.main import app

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


async def test_cookie_flags(client, tenant_factory):
    tenant = await tenant_factory()
    response = await client.post(
        "/api/v1/auth/login", json={"email": tenant.email, "password": tenant.password}
    )
    assert response.status_code == 200
    set_cookie = response.headers.get("set-cookie", "")
    assert f"{settings.refresh_cookie_name}=" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "Path=/api/v1/auth" in set_cookie
    assert "SameSite=strict" in set_cookie.lower() or "samesite=strict" in set_cookie.lower()
