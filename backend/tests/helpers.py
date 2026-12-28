import uuid
from dataclasses import dataclass

import httpx


@dataclass(frozen=True)
class TenantData:
    id: uuid.UUID
    name: str
    slug: str
    admin_id: uuid.UUID
    membership_id: uuid.UUID
    email: str
    password: str
    timezone: str = "Europe/Moscow"
    currency: str = "RUB"


async def login(
    client: httpx.AsyncClient,
    tenant: TenantData,
    *,
    password: str | None = None,
    tenant_slug: str | None = None,
) -> dict:
    payload: dict[str, str] = {"email": tenant.email, "password": password or tenant.password}
    if tenant_slug is not None:
        payload["tenant_slug"] = tenant_slug
    response = await client.post("/api/v1/auth/login", json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def new_client() -> httpx.AsyncClient:
    from app.main import app

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


async def create_employee(client: httpx.AsyncClient, headers: dict[str, str], **overrides) -> dict:
    payload: dict = {
        "last_name": "Сотрудникова",
        "first_name": "Ольга",
        "phone": "+7 999 555-11-22",
        "email": "olga@balance-crm.ru",
        "specializations": ["Лечебный массаж"],
        "color": "#3B82F6",
    }
    payload.update(overrides)
    response = await client.post("/api/v1/employees", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


async def create_employee_user(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    *,
    email: str = "employee@balance-crm.ru",
    password: str = "employee12345",
    first_name: str = "Ольга",
    last_name: str = "Сотрудникова",
) -> tuple[dict, dict]:
    employee = await create_employee(
        client,
        headers,
        email=email,
        first_name=first_name,
        last_name=last_name,
    )
    response = await client.post(
        "/api/v1/users",
        headers=headers,
        json={
            "email": email,
            "full_name": f"{last_name} {first_name}",
            "password": password,
            "role": "EMPLOYEE",
            "employee_id": employee["id"],
        },
    )
    assert response.status_code == 201, response.text
    return employee, response.json()


async def login_employee(
    email: str = "employee@balance-crm.ru", password: str = "employee12345"
) -> tuple[httpx.AsyncClient, dict[str, str]]:
    client = new_client()
    response = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return client, bearer(response.json()["access_token"])


async def audit_actions(tenant_id: uuid.UUID) -> list[str]:
    return [action for action, _ in await audit_entries(tenant_id)]


async def audit_entries(tenant_id: uuid.UUID) -> list[tuple[str, uuid.UUID | None]]:
    from sqlalchemy import select

    from app.core.db import SessionLocal
    from app.modules.audit.models import AuditLog

    async with SessionLocal() as session:
        result = await session.execute(
            select(AuditLog.action, AuditLog.entity_id)
            .where(AuditLog.tenant_id == tenant_id)
            .order_by(AuditLog.created_at, AuditLog.id)
        )
        return [(row[0], row[1]) for row in result.all()]
