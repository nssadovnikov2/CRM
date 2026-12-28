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
