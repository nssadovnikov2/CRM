import os
import subprocess
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import text

from app.core.db import SessionLocal, engine
from app.core.rate_limit import reset_rate_limits
from app.main import app
from app.modules.tenants.schemas import TenantBootstrap
from app.modules.tenants.service import bootstrap_tenant
from tests.helpers import TenantData

BACKEND_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session", autouse=True)
def apply_migrations() -> None:
    env = os.environ.copy()
    result = subprocess.run(
        ["alembic", "upgrade", "head"],
        cwd=BACKEND_ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"alembic upgrade failed:\n{result.stdout}\n{result.stderr}")


async def _truncate_all() -> None:
    async with engine.begin() as conn:
        rows = (
            (
                await conn.execute(
                    text(
                        "SELECT tablename FROM pg_tables "
                        "WHERE schemaname = 'public' AND tablename <> 'alembic_version'"
                    )
                )
            )
            .scalars()
            .all()
        )
        if rows:
            await conn.execute(text(f"TRUNCATE TABLE {', '.join(rows)} RESTART IDENTITY CASCADE"))


@pytest.fixture(autouse=True)
async def clean_database() -> AsyncIterator[None]:
    await _truncate_all()
    reset_rate_limits()
    yield


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as test_client:
        yield test_client


@pytest.fixture
def tenant_factory() -> Callable[..., Any]:
    async def _create(
        *,
        name: str = "Массажный кабинет «Баланс»",
        slug: str = "balance",
        email: str = "admin@balance-crm.ru",
        password: str = "admin12345678",
        timezone: str = "Europe/Moscow",
        currency: str = "RUB",
        admin_full_name: str = "Администратор",
    ) -> TenantData:
        data = TenantBootstrap(
            name=name,
            slug=slug,
            admin_email=email,
            admin_password=password,
            admin_full_name=admin_full_name,
            timezone=timezone,
            currency=currency,
        )
        async with SessionLocal() as session:
            result = await bootstrap_tenant(session, data)
        return TenantData(
            id=result.tenant.id,
            name=result.tenant.name,
            slug=result.tenant.slug,
            admin_id=result.admin.id,
            membership_id=result.membership.id,
            email=email,
            password=password,
            timezone=timezone,
            currency=currency,
        )

    return _create


@pytest.fixture
def other_tenant_factory(tenant_factory: Callable[..., Any]) -> Callable[..., Any]:
    async def _create(**overrides: Any) -> TenantData:
        params: dict[str, Any] = {
            "name": "Студия «Другая»",
            "slug": "other-studio",
            "email": "admin@other-studio.ru",
            "password": "otherpass12345",
        }
        params.update(overrides)
        return await tenant_factory(**params)

    return _create
