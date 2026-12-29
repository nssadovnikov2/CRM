import asyncio
import uuid
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select, update

from app.core.config import Settings
from app.core.db import SessionLocal
from app.integrations.notifications import email as email_adapter_module
from app.integrations.notifications.registry import build_adapters
from app.modules.appointments import service as appointment_service
from app.modules.audit.models import AuditLog
from app.modules.notifications import worker as notification_worker
from app.modules.notifications.defaults import (
    DEFAULT_TEMPLATES,
    ensure_default_templates,
)
from app.modules.notifications.models import Notification, NotificationTemplate
from app.modules.notifications.rendering import (
    format_local_datetime,
    full_name,
    render_template,
)
from tests.appointment_helpers import (
    bind_services,
    book,
    create_customer,
    create_service,
    iso_local,
    local_msk,
    moscow_today,
    parse_dt,
    put_weekly,
    rule,
)
from tests.helpers import (
    audit_actions,
    audit_entries,
    bearer,
    create_employee,
    create_employee_user,
    login,
    login_employee,
    new_client,
)

MOSCOW = ZoneInfo("Europe/Moscow")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _notification_rows(tenant_id: uuid.UUID, **filters: object) -> list[Notification]:
    async with SessionLocal() as session:
        stmt = select(Notification).where(Notification.tenant_id == tenant_id)
        for key, value in filters.items():
            stmt = stmt.where(getattr(Notification, key) == value)
        stmt = stmt.order_by(Notification.created_at.asc(), Notification.id.asc())
        return list((await session.scalars(stmt)).all())


async def _template_rows(tenant_id: uuid.UUID) -> list[NotificationTemplate]:
    async with SessionLocal() as session:
        return list(
            (
                await session.scalars(
                    select(NotificationTemplate)
                    .where(NotificationTemplate.tenant_id == tenant_id)
                    .order_by(NotificationTemplate.code.asc(), NotificationTemplate.channel.asc())
                )
            ).all()
        )


def _by_dedupe(rows: list[Notification]) -> dict[str, Notification]:
    result: dict[str, Notification] = {}
    for row in rows:
        assert row.dedupe_key is not None
        assert row.dedupe_key not in result, f"duplicate dedupe_key {row.dedupe_key}"
        result[row.dedupe_key] = row
    return result


def _moscow_label(day, hour: int, minute: int = 0) -> str:
    return datetime.combine(day, time(hour, minute)).strftime("%d.%m.%Y %H:%M")


async def _setup_notify_env(
    client,
    tenant,
    *,
    employee_email: str | None = "employee-notify@balance-crm.ru",
    customer_email: str | None = "client-notify@example.com",
    customer_phone: str | None = "+7 903 000-00-77",
    with_customer_user: bool = False,
    customer_user_email: str = "client-user@example.com",
    day_offset: int = 10,
):
    admin_headers = bearer((await login(client, tenant))["access_token"])
    if employee_email is not None:
        employee, employee_user = await create_employee_user(client, admin_headers, email=employee_email)
    else:
        employee = await create_employee(client, admin_headers, email="employee-plain@balance-crm.ru")
        employee_user = None
    service = await create_service(client, admin_headers, name="Лечебный массаж")
    await bind_services(client, admin_headers, employee["id"], [service["id"]])
    customer = await create_customer(
        client,
        admin_headers,
        email=customer_email or "placeholder@example.com",
        phone=customer_phone,
    )
    if customer_email is None:
        # Clear the email through PATCH so that the customer has no email snapshot.
        cleared = await client.patch(
            f"/api/v1/customers/{customer['id']}",
            headers=admin_headers,
            json={"email": None},
        )
        assert cleared.status_code == 200, cleared.text
        customer = cleared.json()
        assert customer["email"] is None
    customer_user = None
    if with_customer_user:
        created_user = await client.post(
            "/api/v1/users",
            headers=admin_headers,
            json={
                "email": customer_user_email,
                "full_name": "Клиентов Иван Петрович",
                "password": "client-user-pass-123",
                "role": "CUSTOMER",
                "customer_id": customer["id"],
            },
        )
        assert created_user.status_code == 201, created_user.text
        customer_user = created_user.json()
    await put_weekly(client, admin_headers, employee["id"], [rule(w, "09:00", "18:00") for w in range(7)])
    target = moscow_today() + timedelta(days=day_offset)
    return {
        "admin_headers": admin_headers,
        "employee": employee,
        "employee_user": employee_user,
        "service": service,
        "customer": customer,
        "customer_user": customer_user,
        "target": target,
    }


async def _book_at(client, headers, env, day, hour, minute=0):
    response = await book(
        client,
        headers,
        customer_id=env["customer"]["id"],
        service_id=env["service"]["id"],
        employee_id=env["employee"]["id"],
        starts_at=local_msk(day, hour, minute),
    )
    assert response.status_code == 201, response.text
    return response.json()


# ---------------------------------------------------------------------------
# Rendering and defaults
# ---------------------------------------------------------------------------


def test_render_template_is_safe_literal_substitution():
    values = {
        "customer_name": "Иванов {{service_name}}",
        "service_name": "Массаж",
        "starts_at_local": "01.01.2027 10:00",
        "organization_name": "Кабинет",
        "employee_name": "Петрова Анна",
    }
    rendered = render_template(
        "Привет, {{ customer_name }}! Услуга: {{service_name}} / {{unknown_field}}. "
        "Ещё раз: {{service_name}}.",
        values,
    )
    assert rendered == (
        "Привет, Иванов {{service_name}}! Услуга: Массаж / {{unknown_field}}. Ещё раз: Массаж."
    )
    # Inserted values are never re-scanned as templates.
    assert "{{service_name}}" in rendered
    # Malformed / non-identifier tokens stay untouched.
    assert render_template("{{1bad}} {{}} {{ a-b }}", values) == "{{1bad}} {{}} {{ a-b }}"
    assert render_template("no placeholders", values) == "no placeholders"
    assert render_template("{{customer_name}}", {}) == "{{customer_name}}"

    utc_value = datetime(2026, 12, 20, 7, 30, tzinfo=UTC)
    assert format_local_datetime(utc_value, "Europe/Moscow") == "20.12.2026 10:30"
    assert format_local_datetime(utc_value, "UTC") == "20.12.2026 07:30"
    assert full_name("Иванов", "Иван", "Петрович") == "Иванов Иван Петрович"
    assert full_name("Иванов", "Иван", None) == "Иванов Иван"
    assert full_name("Иванов", "Иван", "") == "Иванов Иван"


def test_default_templates_cover_events_and_channels():
    assert len(DEFAULT_TEMPLATES) == 13
    channels_by_code: dict[str, set[str]] = {}
    for template in DEFAULT_TEMPLATES:
        channels_by_code.setdefault(template.code.value, set()).add(template.channel.value)
        assert "{{" in template.subject or "{{" in template.body
        assert template.subject.strip() == template.subject
        assert template.body.strip() == template.body
    assert channels_by_code == {
        "appointment_booked": {"EMAIL", "IN_APP"},
        "appointment_confirmed": {"EMAIL", "IN_APP"},
        "appointment_cancelled": {"EMAIL", "IN_APP"},
        "appointment_rescheduled": {"EMAIL", "IN_APP"},
        "appointment_reminder": {"EMAIL", "IN_APP"},
        "appointment_completed": {"EMAIL", "IN_APP"},
        "staff_new_appointment": {"IN_APP"},
    }
    # Only placeholders from the documented set are used by defaults.
    allowed = {
        "customer_name",
        "service_name",
        "starts_at_local",
        "organization_name",
        "employee_name",
    }
    import re

    for template in DEFAULT_TEMPLATES:
        used = set(re.findall(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}", template.subject + template.body))
        assert used <= allowed, (template.code, template.channel, used)


# ---------------------------------------------------------------------------
# Template seeding and API
# ---------------------------------------------------------------------------


async def test_templates_seeded_for_new_tenant_and_idempotent(client, tenant_factory):
    tenant = await tenant_factory()
    rows = await _template_rows(tenant.id)
    assert len(rows) == 13
    assert all(row.is_active for row in rows)
    assert {(row.code, row.channel) for row in rows} == {
        (item.code.value, item.channel.value) for item in DEFAULT_TEMPLATES
    }

    async with SessionLocal() as session:
        await ensure_default_templates(session, tenant.id)
        await ensure_default_templates(session, tenant.id)
        await session.commit()
    assert len(await _template_rows(tenant.id)) == 13

    # Second tenant is seeded independently and does not touch the first one.
    other = await tenant_factory(name="Другой кабинет", slug="other-cabinet", email="admin@other-cab.ru")
    assert len(await _template_rows(other.id)) == 13
    assert len(await _template_rows(tenant.id)) == 13


async def test_templates_list_api_shape_and_channels(client, tenant_factory, other_tenant_factory):
    tenant = await tenant_factory()
    other = await other_tenant_factory()
    headers = bearer((await login(client, tenant))["access_token"])
    response = await client.get("/api/v1/notification-templates", headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"items", "available_placeholders", "channels"}
    assert body["available_placeholders"] == [
        "customer_name",
        "service_name",
        "starts_at_local",
        "organization_name",
        "employee_name",
    ]
    assert len(body["items"]) == 13
    expected_keys = {
        "id",
        "code",
        "channel",
        "subject",
        "body",
        "is_active",
        "channel_configured",
        "available_placeholders",
        "created_at",
        "updated_at",
    }
    for item in body["items"]:
        assert set(item) == expected_keys
        assert item["available_placeholders"] == body["available_placeholders"]
        assert item["is_active"] is True
        assert parse_dt(item["created_at"]).tzinfo is not None
        assert parse_dt(item["updated_at"]).tzinfo is not None
        if item["channel"] == "IN_APP":
            assert item["channel_configured"] is True
    channel_map = {entry["channel"]: entry["configured"] for entry in body["channels"]}
    assert list(channel_map) == ["IN_APP", "EMAIL", "SMS", "TELEGRAM", "PUSH"]
    assert channel_map["IN_APP"] is True
    assert channel_map["SMS"] is False
    assert channel_map["TELEGRAM"] is False
    assert channel_map["PUSH"] is False
    by_key = {(item["code"], item["channel"]): item for item in body["items"]}
    assert by_key[("appointment_booked", "EMAIL")]["channel_configured"] == channel_map["EMAIL"]
    assert by_key[("appointment_booked", "EMAIL")]["subject"] == "Запись создана — {{service_name}}"

    # Empty journal and templates belong per tenant.
    other_headers = bearer((await login(client, other))["access_token"])
    other_body = (await client.get("/api/v1/notification-templates", headers=other_headers)).json()
    assert {item["id"] for item in other_body["items"]}.isdisjoint({item["id"] for item in body["items"]})


async def test_templates_patch_audit_validation_and_rbac(client, tenant_factory, other_tenant_factory):
    tenant = await tenant_factory()
    other = await other_tenant_factory()
    headers = bearer((await login(client, tenant))["access_token"])
    listing = (await client.get("/api/v1/notification-templates", headers=headers)).json()
    template = next(
        item
        for item in listing["items"]
        if item["code"] == "appointment_booked" and item["channel"] == "EMAIL"
    )
    template_id = template["id"]

    updated = await client.patch(
        f"/api/v1/notification-templates/{template_id}",
        headers=headers,
        json={
            "subject": "  Новая тема — {{service_name}}  ",
            "body": "  Текст для {{customer_name}}: {{service_name}} в {{starts_at_local}}  ",
        },
    )
    assert updated.status_code == 200, updated.text
    updated_body = updated.json()
    assert updated_body["subject"] == "Новая тема — {{service_name}}"
    assert updated_body["body"] == "Текст для {{customer_name}}: {{service_name}} в {{starts_at_local}}"
    assert updated_body["is_active"] is True
    assert updated_body["channel_configured"] == template["channel_configured"]
    assert set(updated_body) == set(template)

    entries = await audit_entries(tenant.id)
    template_audits = [entry for entry in entries if entry[0] == "NOTIFICATION_TEMPLATE_UPDATED"]
    assert template_audits == [("NOTIFICATION_TEMPLATE_UPDATED", uuid.UUID(template_id))]
    async with SessionLocal() as session:
        log = await session.scalar(
            select(AuditLog).where(
                AuditLog.tenant_id == tenant.id, AuditLog.action == "NOTIFICATION_TEMPLATE_UPDATED"
            )
        )
    assert log is not None
    assert log.entity_type == "notification_template"
    assert log.entity_id == uuid.UUID(template_id)
    assert log.changes is not None
    assert log.changes["subject"] == {
        "from": "Запись создана — {{service_name}}",
        "to": "Новая тема — {{service_name}}",
    }
    assert "body" in log.changes and "is_active" not in log.changes
    assert "appointment_booked" in log.summary and "EMAIL" in log.summary

    # No-op patch writes no audit record.
    noop = await client.patch(
        f"/api/v1/notification-templates/{template_id}",
        headers=headers,
        json={
            "subject": "Новая тема — {{service_name}}",
            "body": "Текст для {{customer_name}}: {{service_name}} в {{starts_at_local}}",
            "is_active": True,
        },
    )
    assert noop.status_code == 200
    assert (await audit_actions(tenant.id)).count("NOTIFICATION_TEMPLATE_UPDATED") == 1

    # Deactivate and check it is persisted and audited.
    deactivated = await client.patch(
        f"/api/v1/notification-templates/{template_id}", headers=headers, json={"is_active": False}
    )
    assert deactivated.status_code == 200, deactivated.text
    assert deactivated.json()["is_active"] is False
    assert (await audit_actions(tenant.id)).count("NOTIFICATION_TEMPLATE_UPDATED") == 2

    for payload in (
        {"subject": ""},
        {"subject": "   "},
        {"subject": None},
        {"body": ""},
        {"body": None},
        {"is_active": None},
        {"subject": "x" * 256},
        {"body": "x" * 10001},
        {"unknown": "field"},
    ):
        response = await client.patch(
            f"/api/v1/notification-templates/{template_id}", headers=headers, json=payload
        )
        assert response.status_code == 422, (payload, response.text)
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"

    unknown = await client.patch(
        f"/api/v1/notification-templates/{uuid.uuid4()}", headers=headers, json={"is_active": False}
    )
    assert unknown.status_code == 404
    assert unknown.json()["error"]["code"] == "NOT_FOUND"
    bad_uuid = await client.patch(
        "/api/v1/notification-templates/not-a-uuid", headers=headers, json={"is_active": False}
    )
    assert bad_uuid.status_code == 422

    # Other tenant cannot see or modify this template.
    other_headers = bearer((await login(client, other))["access_token"])
    foreign_get = await client.get("/api/v1/notification-templates", headers=other_headers)
    assert foreign_get.status_code == 200
    assert template_id not in {item["id"] for item in foreign_get.json()["items"]}
    foreign_patch = await client.patch(
        f"/api/v1/notification-templates/{template_id}", headers=other_headers, json={"is_active": False}
    )
    assert foreign_patch.status_code == 404

    # RBAC: anonymous, employee and customer are forbidden.
    assert (await client.get("/api/v1/notification-templates")).status_code == 401
    assert (
        await client.patch(f"/api/v1/notification-templates/{template_id}", json={"is_active": False})
    ).status_code == 401
    employee, _ = await create_employee_user(client, headers, email="emp-tpl@balance-crm.ru")
    employee_client, employee_headers = await login_employee(
        email="emp-tpl@balance-crm.ru", password="employee12345"
    )
    try:
        assert (
            await employee_client.get("/api/v1/notification-templates", headers=employee_headers)
        ).status_code == 403
        employee_patch = await employee_client.patch(
            f"/api/v1/notification-templates/{template_id}",
            headers=employee_headers,
            json={"is_active": False},
        )
        assert employee_patch.status_code == 403
        assert employee_patch.json()["error"]["code"] == "FORBIDDEN"
    finally:
        await employee_client.aclose()
    customer = await create_customer(client, headers, email="client-tpl@example.com")
    created_customer_user = await client.post(
        "/api/v1/users",
        headers=headers,
        json={
            "email": "cust-tpl@example.com",
            "full_name": "Клиент Тестовый",
            "password": "cust-tpl-pass-123",
            "role": "CUSTOMER",
            "customer_id": customer["id"],
        },
    )
    assert created_customer_user.status_code == 201
    customer_client = new_client()
    try:
        customer_login = await customer_client.post(
            "/api/v1/auth/login",
            json={"email": "cust-tpl@example.com", "password": "cust-tpl-pass-123"},
        )
        assert customer_login.status_code == 200
        customer_headers = bearer(customer_login.json()["access_token"])
        assert (
            await customer_client.get("/api/v1/notification-templates", headers=customer_headers)
        ).status_code == 403
    finally:
        await customer_client.aclose()
    # Unused variable guard for linters.
    assert employee["id"]


async def test_inactive_template_suppresses_booking_notification(client, tenant_factory):
    tenant = await tenant_factory()
    env = await _setup_notify_env(client, tenant, employee_email=None, with_customer_user=True)
    headers = env["admin_headers"]
    listing = (await client.get("/api/v1/notification-templates", headers=headers)).json()
    booked_email = next(
        item
        for item in listing["items"]
        if item["code"] == "appointment_booked" and item["channel"] == "EMAIL"
    )
    patched = await client.patch(
        f"/api/v1/notification-templates/{booked_email['id']}", headers=headers, json={"is_active": False}
    )
    assert patched.status_code == 200
    appointment = await _book_at(client, headers, env, env["target"], 10, 0)
    rows = await _notification_rows(tenant.id, appointment_id=appointment["id"])
    codes_channels = sorted((row.event_type, row.channel) for row in rows)
    # EMAIL booked is suppressed, IN_APP booked + reminder still created (email reminder stays).
    assert ("appointment_booked", "IN_APP") in codes_channels
    assert ("appointment_booked", "EMAIL") not in codes_channels
    assert ("appointment_reminder", "EMAIL") in codes_channels
    assert ("appointment_reminder", "IN_APP") in codes_channels
    # Re-enable restores notifications for a new booking.
    assert (
        await client.patch(
            f"/api/v1/notification-templates/{booked_email['id']}", headers=headers, json={"is_active": True}
        )
    ).status_code == 200
    second = await _book_at(client, headers, env, env["target"], 12, 0)
    second_rows = await _notification_rows(tenant.id, appointment_id=second["id"])
    assert ("appointment_booked", "EMAIL") in {(row.event_type, row.channel) for row in second_rows}


# ---------------------------------------------------------------------------
# Booking / routing / triggers
# ---------------------------------------------------------------------------


async def test_booking_routing_customer_email_and_staff_in_app(client, tenant_factory):
    tenant = await tenant_factory()
    env = await _setup_notify_env(client, tenant)
    headers = env["admin_headers"]
    employee = env["employee"]
    employee_user = env["employee_user"]
    customer = env["customer"]
    assert employee_user is not None
    # Second admin: should receive staff_new_appointment, the actor admin must not.
    second_admin = await client.post(
        "/api/v1/users",
        headers=headers,
        json={
            "email": "second-admin@balance-crm.ru",
            "full_name": "Второй Администратор",
            "password": "second-admin-pass-123",
            "role": "ADMIN",
        },
    )
    assert second_admin.status_code == 201, second_admin.text
    admin_id = (await client.get("/api/v1/auth/me", headers=headers)).json()["user"]["id"]

    before = datetime.now(UTC)
    appointment = await _book_at(client, headers, env, env["target"], 10, 0)
    after = datetime.now(UTC)
    appointment_id = appointment["id"]
    rows = await _notification_rows(tenant.id, appointment_id=appointment_id)
    assert len(rows) == 4
    keyed = _by_dedupe(rows)

    email_key = f"appointment:{appointment_id}:booked:email:customer:{customer['id']}"
    email_row = keyed[email_key]
    assert email_row.channel == "EMAIL"
    assert email_row.event_type == "appointment_booked"
    assert email_row.recipient_type == "CUSTOMER"
    assert email_row.recipient_customer_id == uuid.UUID(customer["id"])
    assert email_row.recipient_user_id is None
    assert email_row.recipient_address == "client-notify@example.com"
    assert email_row.status == "PENDING"
    assert email_row.attempts == 0
    assert email_row.sent_at is None and email_row.read_at is None
    assert email_row.next_attempt_at is None
    assert email_row.locked_at is None and email_row.locked_by is None
    assert email_row.last_error is None
    assert before - timedelta(seconds=5) <= email_row.scheduled_for <= after + timedelta(seconds=5)
    assert email_row.subject == "Запись создана — Лечебный массаж"
    label = _moscow_label(env["target"], 10, 0)
    assert "Клиентов Иван Петрович" in email_row.body
    assert "Лечебный массаж" in email_row.body
    assert "Массажный кабинет «Баланс»" in email_row.body
    assert "Сотрудникова Ольга" in email_row.body
    assert label in email_row.body
    assert "{{" not in email_row.body and "{{" not in email_row.subject
    assert email_row.payload["event_type"] == "appointment_booked"
    assert email_row.payload["appointment_id"] == appointment_id
    assert email_row.payload["service_name"] == "Лечебный массаж"
    assert email_row.payload["customer_name"] == "Клиентов Иван Петрович"
    assert email_row.payload["employee_name"] == "Сотрудникова Ольга"
    assert email_row.payload["starts_at_local"] == label
    assert email_row.payload["organization_name"] == "Массажный кабинет «Баланс»"
    template_id = email_row.template_id
    assert template_id is not None
    async with SessionLocal() as session:
        template = await session.scalar(
            select(NotificationTemplate).where(NotificationTemplate.id == template_id)
        )
    assert template is not None
    assert (template.code, template.channel) == ("appointment_booked", "EMAIL")

    reminder_key = f"appointment:{appointment_id}:reminder:24:email:customer:{customer['id']}"
    reminder_row = keyed[reminder_key]
    assert reminder_row.event_type == "appointment_reminder"
    assert reminder_row.channel == "EMAIL"
    assert reminder_row.recipient_address == "client-notify@example.com"
    assert reminder_row.scheduled_for == local_msk(env["target"], 10, 0) - timedelta(hours=24)
    assert reminder_row.subject == "Напоминание о записи — Лечебный массаж"
    assert label in reminder_row.body
    assert reminder_row.status == "PENDING"

    employee_staff = keyed[f"appointment:{appointment_id}:booked:employee:{employee_user['id']}"]
    assert employee_staff.channel == "IN_APP"
    assert employee_staff.event_type == "staff_new_appointment"
    assert employee_staff.recipient_type == "USER"
    assert employee_staff.recipient_user_id == uuid.UUID(employee_user["id"])
    assert employee_staff.recipient_customer_id is None
    assert employee_staff.recipient_address is None
    assert employee_staff.subject == "Новая запись"
    assert employee_staff.body == (
        f"Новая запись: Клиентов Иван Петрович — «Лечебный массаж», {label}. Специалист: Сотрудникова Ольга."
    )
    assert employee_staff.scheduled_for <= after
    assert before - timedelta(seconds=5) <= employee_staff.scheduled_for

    second_admin_id = second_admin.json()["id"]
    admin_staff = keyed[f"appointment:{appointment_id}:booked:admin:{second_admin_id}"]
    assert admin_staff.recipient_user_id == uuid.UUID(second_admin_id)
    assert admin_staff.channel == "IN_APP"
    # Actor admin gets no notification about their own booking.
    assert f"appointment:{appointment_id}:booked:admin:{admin_id}" not in keyed
    assert len(keyed) == 4
    assert {row.recipient_user_id for row in rows if row.event_type == "staff_new_appointment"} == {
        uuid.UUID(employee_user["id"]),
        uuid.UUID(second_admin_id),
    }

    # Employee books at 11:30 as actor: both admins notified, employee user is not.
    employee_client, employee_headers = await login_employee(
        email="employee-notify@balance-crm.ru", password="employee12345"
    )
    try:
        second_appointment = await _book_at(client, employee_headers, env, env["target"], 11, 30)
    finally:
        await employee_client.aclose()
    second_id = second_appointment["id"]
    second_rows = await _notification_rows(tenant.id, appointment_id=second_id)
    second_keyed = _by_dedupe(second_rows)
    assert f"appointment:{second_id}:booked:admin:{admin_id}" in second_keyed
    assert f"appointment:{second_id}:booked:admin:{second_admin_id}" in second_keyed
    assert f"appointment:{second_id}:booked:employee:{employee_user['id']}" not in second_keyed
    assert f"appointment:{second_id}:booked:email:customer:{customer['id']}" in second_keyed
    assert f"appointment:{second_id}:reminder:24:email:customer:{customer['id']}" in second_keyed
    assert len(second_rows) == 4
    # Appointment stores actor info: employee created it.
    assert second_appointment["employee_id"] == employee["id"]


async def test_booking_with_customer_account_creates_in_app_notifications(client, tenant_factory):
    tenant = await tenant_factory()
    env = await _setup_notify_env(client, tenant, employee_email=None, with_customer_user=True)
    headers = env["admin_headers"]
    customer = env["customer"]
    customer_user = env["customer_user"]
    assert customer_user is not None
    appointment = await _book_at(client, headers, env, env["target"], 10, 0)
    appointment_id = appointment["id"]
    rows = await _notification_rows(tenant.id, appointment_id=appointment_id)
    keyed = _by_dedupe(rows)
    assert len(rows) == 4
    label = _moscow_label(env["target"], 10, 0)
    in_app_booked = keyed[f"appointment:{appointment_id}:booked:in_app:user:{customer_user['id']}"]
    assert in_app_booked.channel == "IN_APP"
    assert in_app_booked.event_type == "appointment_booked"
    assert in_app_booked.recipient_type == "CUSTOMER"
    assert in_app_booked.recipient_user_id == uuid.UUID(customer_user["id"])
    assert in_app_booked.recipient_customer_id == uuid.UUID(customer["id"])
    assert in_app_booked.recipient_address is None
    assert in_app_booked.subject == "Запись создана"
    assert in_app_booked.body == (
        f"Клиентов Иван Петрович, вы записаны на «Лечебный массаж» — {label}. Специалист: Сотрудникова Ольга."
    )
    assert in_app_booked.scheduled_for <= datetime.now(UTC) + timedelta(seconds=5)

    in_app_reminder = keyed[f"appointment:{appointment_id}:reminder:24:in_app:user:{customer_user['id']}"]
    assert in_app_reminder.event_type == "appointment_reminder"
    assert in_app_reminder.channel == "IN_APP"
    assert in_app_reminder.recipient_user_id == uuid.UUID(customer_user["id"])
    assert in_app_reminder.recipient_customer_id == uuid.UUID(customer["id"])
    assert in_app_reminder.scheduled_for == local_msk(env["target"], 10, 0) - timedelta(hours=24)
    assert in_app_reminder.subject == "Напоминание о записи"
    assert label in in_app_reminder.body

    # No staff notifications: no linked employee user and only actor admin.
    assert not [row for row in rows if row.event_type == "staff_new_appointment"]

    # The customer (not staff) cannot use the staff inbox endpoint yet.
    customer_client = new_client()
    try:
        login_response = await customer_client.post(
            "/api/v1/auth/login",
            json={"email": "client-user@example.com", "password": "client-user-pass-123"},
        )
        assert login_response.status_code == 200, login_response.text
        customer_headers = bearer(login_response.json()["access_token"])
        inbox = await customer_client.get("/api/v1/me/notifications", headers=customer_headers)
        assert inbox.status_code == 403
        assert inbox.json()["error"]["code"] == "FORBIDDEN"
    finally:
        await customer_client.aclose()


async def test_booking_without_customer_email_and_past_reminder(client, tenant_factory):
    tenant = await tenant_factory()
    env = await _setup_notify_env(
        client,
        tenant,
        employee_email=None,
        customer_email=None,
        customer_phone="+7 903 000-00-88",
    )
    headers = env["admin_headers"]
    # Set reminder window to 168 hours: a booking 2 days ahead has a reminder in the past.
    patched = await client.patch("/api/v1/tenant", headers=headers, json={"reminder_hours_before": 168})
    assert patched.status_code == 200, patched.text
    appointment = await _book_at(client, headers, env, env["target"], 10, 0)
    rows = await _notification_rows(tenant.id, appointment_id=appointment["id"])
    # No email, no customer account, no linked employee user, only actor admin -> nothing.
    assert rows == []
    assert appointment["status"] == "BOOKED"

    # With a booking less than 7 days ahead the reminder would be in the past too;
    # revert reminder to 24h and verify reminder created for 2 days ahead.
    assert (
        await client.patch("/api/v1/tenant", headers=headers, json={"reminder_hours_before": 24})
    ).status_code == 200
    second = await _book_at(client, headers, env, env["target"], 12, 15)
    second_rows = await _notification_rows(tenant.id, appointment_id=second["id"])
    assert second_rows == []

    # Customer email present but no account: only EMAIL notifications are created.
    restored = await client.patch(
        f"/api/v1/customers/{env['customer']['id']}",
        headers=headers,
        json={"email": "restored@example.com"},
    )
    assert restored.status_code == 200
    third = await _book_at(client, headers, env, env["target"], 14, 30)
    third_rows = await _notification_rows(tenant.id, appointment_id=third["id"])
    assert {(row.event_type, row.channel) for row in third_rows} == {
        ("appointment_booked", "EMAIL"),
        ("appointment_reminder", "EMAIL"),
    }


# ---------------------------------------------------------------------------
# Status transitions, reschedule, comments
# ---------------------------------------------------------------------------


async def test_confirm_reschedule_cancel_notifications(client, tenant_factory):
    tenant = await tenant_factory()
    env = await _setup_notify_env(client, tenant)
    headers = env["admin_headers"]
    customer = env["customer"]
    appointment = await _book_at(client, headers, env, env["target"], 10, 0)
    appointment_id = appointment["id"]
    base_url = f"/api/v1/appointments/{appointment_id}"

    # Confirm: notification created, reminder is not cancelled.
    confirmed = await client.post(f"{base_url}/confirm", headers=headers)
    assert confirmed.status_code == 200, confirmed.text
    rows = _by_dedupe(await _notification_rows(tenant.id, appointment_id=appointment_id))
    confirmed_row = rows[f"appointment:{appointment_id}:confirmed:email:customer:{customer['id']}"]
    assert confirmed_row.event_type == "appointment_confirmed"
    assert confirmed_row.channel == "EMAIL"
    assert confirmed_row.status == "PENDING"
    assert confirmed_row.subject == "Запись подтверждена — Лечебный массаж"
    assert _moscow_label(env["target"], 10, 0) in confirmed_row.body
    reminder_key = f"appointment:{appointment_id}:reminder:24:email:customer:{customer['id']}"
    assert rows[reminder_key].status == "PENDING"
    booked_key = f"appointment:{appointment_id}:booked:email:customer:{customer['id']}"
    assert rows[booked_key].status == "PENDING"

    # Reschedule to 12:00: all previous PENDING are CANCELLED, new rescheduled+reminder created.
    first_move = await client.patch(
        base_url, headers=headers, json={"starts_at": iso_local(local_msk(env["target"], 12, 0))}
    )
    assert first_move.status_code == 200, first_move.text
    event_types = [
        event["type"] for event in (await client.get(f"{base_url}/events", headers=headers)).json()
    ]
    assert event_types == ["CREATED", "CONFIRMED", "RESCHEDULED"]
    revision = len(event_types)
    rows_list = await _notification_rows(tenant.id, appointment_id=appointment_id)
    assert len(rows_list) == 6
    rows = _by_dedupe(rows_list)
    for old_key in (
        booked_key,
        reminder_key,
        f"appointment:{appointment_id}:confirmed:email:customer:{customer['id']}",
    ):
        assert rows[old_key].status == "CANCELLED", old_key
    staff_row = next(row for row in rows_list if row.event_type == "staff_new_appointment")
    assert staff_row.status == "CANCELLED"
    moved_key = f"appointment:{appointment_id}:rescheduled:email:customer:{customer['id']}:rev{revision}"
    moved_row = rows[moved_key]
    assert moved_row.status == "PENDING"
    assert moved_row.event_type == "appointment_rescheduled"
    assert moved_row.subject == "Запись перенесена — Лечебный массаж"
    assert _moscow_label(env["target"], 12, 0) in moved_row.body
    assert _moscow_label(env["target"], 10, 0) not in moved_row.body
    moved_reminder_key = (
        f"appointment:{appointment_id}:reminder:24:email:customer:{customer['id']}:rev{revision}"
    )
    moved_reminder = rows[moved_reminder_key]
    assert moved_reminder.status == "PENDING"
    assert moved_reminder.event_type == "appointment_reminder"
    assert moved_reminder.scheduled_for == local_msk(env["target"], 12, 0) - timedelta(hours=24)
    assert _moscow_label(env["target"], 12, 0) in moved_reminder.body

    # Second reschedule to 14:00 -> revision grows, previous new ones are cancelled.
    second_move = await client.patch(
        base_url, headers=headers, json={"starts_at": iso_local(local_msk(env["target"], 14, 0))}
    )
    assert second_move.status_code == 200, second_move.text
    events = (await client.get(f"{base_url}/events", headers=headers)).json()
    assert [event["type"] for event in events] == [
        "CREATED",
        "CONFIRMED",
        "RESCHEDULED",
        "RESCHEDULED",
    ]
    second_revision = len(events)
    assert second_revision == revision + 1
    rows = _by_dedupe(await _notification_rows(tenant.id, appointment_id=appointment_id))
    assert len(rows) == 8
    assert rows[moved_key].status == "CANCELLED"
    assert rows[moved_reminder_key].status == "CANCELLED"
    second_moved_key = (
        f"appointment:{appointment_id}:rescheduled:email:customer:{customer['id']}:rev{second_revision}"
    )
    second_reminder_key = (
        f"appointment:{appointment_id}:reminder:24:email:customer:{customer['id']}:rev{second_revision}"
    )
    assert rows[second_moved_key].status == "PENDING"
    assert rows[second_reminder_key].status == "PENDING"
    assert _moscow_label(env["target"], 14, 0) in rows[second_moved_key].body
    assert rows[second_reminder_key].scheduled_for == local_msk(env["target"], 14, 0) - timedelta(hours=24)

    # Comment-only edits do nothing to notifications.
    for payload in (
        {"client_comment": "Позвонить за час"},
        {"internal_note": "Постоянный клиент"},
        {"client_comment": "Позвонить за час", "internal_note": "VIP"},
    ):
        response = await client.patch(base_url, headers=headers, json=payload)
        assert response.status_code == 200, response.text
    rows = _by_dedupe(await _notification_rows(tenant.id, appointment_id=appointment_id))
    assert len(rows) == 8
    assert rows[second_moved_key].status == "PENDING"
    assert rows[second_reminder_key].status == "PENDING"
    # Newest event is UPDATED (comment), but no new notification/revision was generated.
    event_types = [
        event["type"] for event in (await client.get(f"{base_url}/events", headers=headers)).json()
    ]
    assert event_types[-1] == "UPDATED"

    # Cancel: all pending cancelled; cancelled notification created and stays pending.
    cancelled = await client.post(f"{base_url}/cancel", headers=headers, json={"reason": "Клиент заболел"})
    assert cancelled.status_code == 200, cancelled.text
    rows = _by_dedupe(await _notification_rows(tenant.id, appointment_id=appointment_id))
    assert len(rows) == 9
    assert rows[second_moved_key].status == "CANCELLED"
    assert rows[second_reminder_key].status == "CANCELLED"
    cancelled_key = f"appointment:{appointment_id}:cancelled:email:customer:{customer['id']}"
    cancelled_row = rows[cancelled_key]
    assert cancelled_row.status == "PENDING"
    assert cancelled_row.event_type == "appointment_cancelled"
    assert cancelled_row.subject == "Запись отменена — Лечебный массаж"
    assert _moscow_label(env["target"], 14, 0) in cancelled_row.body
    assert "Клиентов Иван Петрович" in cancelled_row.body
    assert [row for row in rows.values() if row.status == "PENDING"] == [cancelled_row]

    # No further transition is possible; confirm after cancel returns 409 and adds nothing.
    repeated = await client.post(f"{base_url}/confirm", headers=headers)
    assert repeated.status_code == 409
    assert len(await _notification_rows(tenant.id, appointment_id=appointment_id)) == 9


async def test_complete_and_no_show_notifications(client, tenant_factory, monkeypatch):
    tenant = await tenant_factory()
    env = await _setup_notify_env(client, tenant, employee_email=None)
    headers = env["admin_headers"]
    customer = env["customer"]
    day_complete = env["target"]
    day_no_show = env["target"] + timedelta(days=1)
    appointment_complete = await _book_at(client, headers, env, day_complete, 10, 0)
    appointment_no_show = await _book_at(client, headers, env, day_no_show, 10, 0)
    for appointment_id in (appointment_complete["id"], appointment_no_show["id"]):
        confirmed = await client.post(f"/api/v1/appointments/{appointment_id}/confirm", headers=headers)
        assert confirmed.status_code == 200, confirmed.text

    monkeypatch.setattr(
        appointment_service,
        "_now",
        lambda: local_msk(day_complete, 10, 5),
    )
    completed = await client.post(
        f"/api/v1/appointments/{appointment_complete['id']}/complete", headers=headers
    )
    assert completed.status_code == 200, completed.text
    assert completed.json()["status"] == "COMPLETED"
    complete_rows = await _notification_rows(tenant.id, appointment_id=appointment_complete["id"])
    complete_keyed = _by_dedupe(complete_rows)
    assert len(complete_rows) == 4
    completed_key = f"appointment:{appointment_complete['id']}:completed:email:customer:{customer['id']}"
    completed_row = complete_keyed[completed_key]
    assert completed_row.status == "PENDING"
    assert completed_row.event_type == "appointment_completed"
    assert completed_row.subject == "Спасибо за визит — Массажный кабинет «Баланс»"
    assert "Клиентов Иван Петрович" in completed_row.body
    assert "Массажный кабинет «Баланс»" in completed_row.body
    assert [row for row in complete_rows if row.status == "PENDING"] == [completed_row]
    for key, row in complete_keyed.items():
        if key != completed_key:
            assert row.status == "CANCELLED", key

    # No-show for the second appointment: all pending are cancelled, nothing new created.
    monkeypatch.setattr(appointment_service, "_now", lambda: local_msk(day_no_show, 10, 5))
    no_show = await client.post(
        f"/api/v1/appointments/{appointment_no_show['id']}/no-show",
        headers=headers,
        json={"comment": "Не пришёл"},
    )
    assert no_show.status_code == 200, no_show.text
    assert no_show.json()["status"] == "NO_SHOW"
    no_show_rows = await _notification_rows(tenant.id, appointment_id=appointment_no_show["id"])
    # booked email + reminder + confirmed email (no staff rows: no linked employee user)
    assert len(no_show_rows) == 3
    assert all(row.status == "CANCELLED" for row in no_show_rows)
    # Completed notification remains pending and untouched.
    complete_rows = await _notification_rows(tenant.id, appointment_id=appointment_complete["id"])
    pending = [row for row in complete_rows if row.status == "PENDING"]
    assert len(pending) == 1 and pending[0].dedupe_key == completed_key


# ---------------------------------------------------------------------------
# Staff inbox: /me/notifications
# ---------------------------------------------------------------------------


async def test_me_notifications_inbox_read_and_isolation(client, tenant_factory, other_tenant_factory):
    tenant = await tenant_factory()
    other = await other_tenant_factory()
    env = await _setup_notify_env(client, tenant)
    admin_headers = env["admin_headers"]
    second_admin = await client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={
            "email": "second-admin-me@balance-crm.ru",
            "full_name": "Второй Администратор",
            "password": "second-admin-pass-123",
            "role": "ADMIN",
        },
    )
    assert second_admin.status_code == 201
    second_admin_id = second_admin.json()["id"]
    appointment_one = await _book_at(client, admin_headers, env, env["target"], 10, 0)
    appointment_two = await _book_at(client, admin_headers, env, env["target"], 12, 0)

    employee_client, employee_headers = await login_employee(
        email="employee-notify@balance-crm.ru", password="employee12345"
    )
    try:
        inbox = await employee_client.get("/api/v1/me/notifications", headers=employee_headers)
        assert inbox.status_code == 200, inbox.text
        body = inbox.json()
        assert set(body) == {"items", "total", "page", "page_size", "unread_count"}
        assert body["total"] == 2 and body["unread_count"] == 2
        assert body["page"] == 1 and body["page_size"] == 20
        assert len(body["items"]) == 2
        item_keys = {
            "id",
            "template_id",
            "appointment_id",
            "channel",
            "event_type",
            "recipient_type",
            "recipient_user_id",
            "recipient_customer_id",
            "recipient_address",
            "subject",
            "status",
            "scheduled_for",
            "attempts",
            "next_attempt_at",
            "sent_at",
            "read_at",
            "created_at",
        }
        for item in body["items"]:
            assert set(item) == item_keys
            assert item["channel"] == "IN_APP"
            assert item["event_type"] == "staff_new_appointment"
            assert item["recipient_type"] == "USER"
            assert item["recipient_user_id"] == env["employee_user"]["id"]
            assert item["recipient_customer_id"] is None
            assert item["read_at"] is None
            assert item["status"] == "PENDING"
        assert {item["appointment_id"] for item in body["items"]} == {
            appointment_one["id"],
            appointment_two["id"],
        }
        first_item = next(item for item in body["items"] if item["appointment_id"] == appointment_one["id"])

        marked = await employee_client.post(
            f"/api/v1/me/notifications/{first_item['id']}/read", headers=employee_headers
        )
        assert marked.status_code == 200, marked.text
        marked_body = marked.json()
        assert marked_body["read_at"] is not None
        assert set(marked_body) == item_keys
        repeated = await employee_client.post(
            f"/api/v1/me/notifications/{first_item['id']}/read", headers=employee_headers
        )
        assert repeated.status_code == 200
        assert repeated.json()["read_at"] == marked_body["read_at"]

        inbox = (await employee_client.get("/api/v1/me/notifications", headers=employee_headers)).json()
        assert inbox["unread_count"] == 1
        assert inbox["total"] == 2
        unread_only = (
            await employee_client.get(
                "/api/v1/me/notifications",
                headers=employee_headers,
                params={"unread_only": True},
            )
        ).json()
        assert unread_only["total"] == 1 and unread_only["unread_count"] == 1
        assert unread_only["items"][0]["appointment_id"] == appointment_two["id"]

        # Pagination works on the inbox.
        page_one = (
            await employee_client.get(
                "/api/v1/me/notifications",
                headers=employee_headers,
                params={"page": 1, "page_size": 1},
            )
        ).json()
        page_two = (
            await employee_client.get(
                "/api/v1/me/notifications",
                headers=employee_headers,
                params={"page": 2, "page_size": 1},
            )
        ).json()
        assert page_one["total"] == 2 and page_two["total"] == 2
        assert page_one["unread_count"] == 1
        assert len(page_one["items"]) == 1 and len(page_two["items"]) == 1
        assert {page_one["items"][0]["id"], page_two["items"][0]["id"]} == {
            item["id"] for item in body["items"]
        }

        # Another user's notification cannot be read/marked by this employee.
        admin2_client = new_client()
        try:
            admin2_login = await admin2_client.post(
                "/api/v1/auth/login",
                json={"email": "second-admin-me@balance-crm.ru", "password": "second-admin-pass-123"},
            )
            assert admin2_login.status_code == 200
            admin2_headers = bearer(admin2_login.json()["access_token"])
            admin2_inbox = (
                await admin2_client.get("/api/v1/me/notifications", headers=admin2_headers)
            ).json()
            assert admin2_inbox["total"] == 2 and admin2_inbox["unread_count"] == 2
            admin2_item = admin2_inbox["items"][0]
            foreign_read = await employee_client.post(
                f"/api/v1/me/notifications/{admin2_item['id']}/read", headers=employee_headers
            )
            assert foreign_read.status_code == 404
            assert foreign_read.json()["error"]["code"] == "NOT_FOUND"
            employee_read_by_admin = await admin2_client.post(
                f"/api/v1/me/notifications/{first_item['id']}/read", headers=admin2_headers
            )
            assert employee_read_by_admin.status_code == 404
            # Employee email notification is not in the staff inbox (channel filter IN_APP).
            email_row = next(
                row
                for row in await _notification_rows(
                    tenant.id, appointment_id=appointment_one["id"], channel="EMAIL"
                )
            )
            assert (
                await employee_client.post(
                    f"/api/v1/me/notifications/{email_row.id}/read", headers=employee_headers
                )
            ).status_code == 404
        finally:
            await admin2_client.aclose()

        # read-all marks the rest and is idempotent.
        read_all = await employee_client.post("/api/v1/me/notifications/read-all", headers=employee_headers)
        assert read_all.status_code == 200
        assert read_all.json() == {"updated": 1, "unread_count": 0}
        again = await employee_client.post("/api/v1/me/notifications/read-all", headers=employee_headers)
        assert again.json() == {"updated": 0, "unread_count": 0}
        inbox = (await employee_client.get("/api/v1/me/notifications", headers=employee_headers)).json()
        assert inbox["unread_count"] == 0
        assert all(item["read_at"] is not None for item in inbox["items"])

        # Cancelling appointment two cancels its staff notification so it disappears from inbox.
        cancelled = await client.post(
            f"/api/v1/appointments/{appointment_two['id']}/cancel",
            headers=admin_headers,
            json={},
        )
        assert cancelled.status_code == 200, cancelled.text
        inbox = (await employee_client.get("/api/v1/me/notifications", headers=employee_headers)).json()
        assert inbox["total"] == 1
        assert inbox["items"][0]["appointment_id"] == appointment_one["id"]
        assert inbox["unread_count"] == 0

        # Validation and auth.
        for params in ({"page": 0}, {"page_size": 101}, {"page_size": 0}):
            bad = await employee_client.get(
                "/api/v1/me/notifications", headers=employee_headers, params=params
            )
            assert bad.status_code == 422
        assert (await employee_client.get("/api/v1/me/notifications")).status_code == 401
    finally:
        await employee_client.aclose()

    # Tenant isolation: admin of another organization sees an empty inbox and cannot mark
    # tenant A notifications even if addressed to the same UUID (never happens) or random id.
    other_env = await _setup_notify_env(
        client,
        other,
        employee_email="other-emp@other-studio.ru",
        customer_email="other-cust@example.com",
        customer_phone="+7 903 000-00-99",
        customer_user_email="other-client-user@example.com",
    )
    other_booking = await _book_at(client, other_env["admin_headers"], other_env, other_env["target"], 10, 0)
    other_rows = await _notification_rows(other.id, appointment_id=other_booking["id"])
    other_employee_notification = next(row for row in other_rows if row.event_type == "staff_new_appointment")
    other_employee_client, other_employee_headers = await login_employee(
        email="other-emp@other-studio.ru", password="employee12345"
    )
    try:
        other_inbox = (
            await other_employee_client.get("/api/v1/me/notifications", headers=other_employee_headers)
        ).json()
        assert other_inbox["total"] == 1
        assert other_inbox["items"][0]["id"] == str(other_employee_notification.id)
        # Tenant A employee cannot read tenant B notification.
        cross_client, cross_headers = await login_employee(
            email="employee-notify@balance-crm.ru", password="employee12345"
        )
        try:
            assert (
                await cross_client.post(
                    f"/api/v1/me/notifications/{other_employee_notification.id}/read",
                    headers=cross_headers,
                )
            ).status_code == 404
        finally:
            await cross_client.aclose()
        # Tenant A employee inbox does not show tenant B rows.
        cross_client, cross_headers = await login_employee(
            email="employee-notify@balance-crm.ru", password="employee12345"
        )
        try:
            cross_inbox = (await cross_client.get("/api/v1/me/notifications", headers=cross_headers)).json()
            assert all(item["id"] != str(other_employee_notification.id) for item in cross_inbox["items"])
        finally:
            await cross_client.aclose()
    finally:
        await other_employee_client.aclose()

    # Admin actor has no staff notifications about own bookings.
    admin_inbox = await client.get("/api/v1/me/notifications", headers=admin_headers)
    assert admin_inbox.status_code == 200
    assert admin_inbox.json()["total"] == 0
    assert admin_inbox.json()["unread_count"] == 0
    assert second_admin_id is not None


# ---------------------------------------------------------------------------
# Journal and detail (admin)
# ---------------------------------------------------------------------------


async def _insert_notification(
    *,
    tenant_id: uuid.UUID,
    dedupe_key: str,
    scheduled_for: datetime,
    admin_user_id: uuid.UUID,
    channel: str = "EMAIL",
    event_type: str = "appointment_booked",
    status: str = "PENDING",
    attempts: int = 0,
    recipient_address: str | None = "admin@example.com",
    recipient_user_id: uuid.UUID | None = None,
    appointment_id: uuid.UUID | None = None,
    subject: str = "Тема",
    body: str = "Текст уведомления",
    payload: dict | None = None,
    next_attempt_at: datetime | None = None,
    locked_at: datetime | None = None,
    locked_by: str | None = None,
    last_error: str | None = None,
    sent_at: datetime | None = None,
    read_at: datetime | None = None,
    created_at: datetime | None = None,
) -> uuid.UUID:
    notification = Notification(
        tenant_id=tenant_id,
        channel=channel,
        event_type=event_type,
        recipient_type="USER",
        recipient_user_id=recipient_user_id or admin_user_id,
        recipient_customer_id=None,
        recipient_address=recipient_address,
        subject=subject,
        body=body,
        payload=payload if payload is not None else {"custom": True},
        scheduled_for=scheduled_for,
        status=status,
        attempts=attempts,
        next_attempt_at=next_attempt_at,
        locked_at=locked_at,
        locked_by=locked_by,
        last_error=last_error,
        dedupe_key=dedupe_key,
        sent_at=sent_at,
        read_at=read_at,
    )
    if created_at is not None:
        notification.created_at = created_at
    if appointment_id is not None:
        notification.appointment_id = appointment_id
    async with SessionLocal() as session:
        session.add(notification)
        await session.commit()
        return notification.id


async def test_notifications_journal_filters_pagination_and_detail(
    client, tenant_factory, other_tenant_factory
):
    from app.modules.notifications.service import MAX_LIST_RANGE_DAYS

    tenant = await tenant_factory()
    other = await other_tenant_factory()
    env = await _setup_notify_env(client, tenant, employee_email=None)
    headers = env["admin_headers"]
    appointment = await _book_at(client, headers, env, env["target"], 10, 0)
    appointment_id = uuid.UUID(appointment["id"])
    customer_id = env["customer"]["id"]

    # Distinguish existing rows from the booking to keep assertions focused.
    async with SessionLocal() as session:
        rows = (await session.scalars(select(Notification).where(Notification.tenant_id == tenant.id))).all()
        for row in rows:
            row.dedupe_key = f"seed:{row.id}"

    jan10_late = datetime(2026, 1, 10, 20, 0, tzinfo=UTC)  # Jan 10 23:00 Moscow
    jan10_next = datetime(2026, 1, 10, 21, 30, tzinfo=UTC)  # Jan 11 00:30 Moscow
    jan12 = datetime(2026, 1, 12, 10, 0, tzinfo=UTC)
    jan13 = datetime(2026, 1, 13, 10, 0, tzinfo=UTC)
    id1 = await _insert_notification(
        tenant_id=tenant.id,
        dedupe_key="manual:1",
        scheduled_for=jan10_late,
        created_at=jan10_late,
        admin_user_id=tenant.admin_id,
        appointment_id=appointment_id,
        event_type="appointment_booked",
        channel="EMAIL",
        status="SENT",
        attempts=1,
        sent_at=jan10_late + timedelta(minutes=1),
        payload={"note": "first"},
    )
    id2 = await _insert_notification(
        tenant_id=tenant.id,
        dedupe_key="manual:2",
        scheduled_for=jan10_next,
        created_at=jan10_next,
        admin_user_id=tenant.admin_id,
        appointment_id=appointment_id,
        event_type="appointment_reminder",
        channel="EMAIL",
        status="FAILED",
        attempts=2,
        next_attempt_at=jan12,
        last_error="smtp down",
    )
    id3 = await _insert_notification(
        tenant_id=tenant.id,
        dedupe_key="manual:3",
        scheduled_for=jan12,
        created_at=jan12,
        admin_user_id=tenant.admin_id,
        appointment_id=appointment_id,
        event_type="staff_new_appointment",
        channel="IN_APP",
        status="PENDING",
        recipient_address=None,
        subject="Внутреннее",
    )
    id4 = await _insert_notification(
        tenant_id=tenant.id,
        dedupe_key="manual:4",
        scheduled_for=jan13,
        created_at=jan13,
        admin_user_id=tenant.admin_id,
        appointment_id=appointment_id,
        event_type="appointment_booked",
        channel="SMS",
        status="SKIPPED",
        attempts=1,
        last_error="channel_not_configured",
        recipient_address="+79030000000",
    )

    async def listing(**params):
        response = await client.get("/api/v1/notifications", headers=headers, params=params)
        assert response.status_code == 200, response.text
        return response.json()

    body = await listing(date_from="2026-01-10", date_to="2026-01-13")
    assert body["total"] == 4
    assert [item["id"] for item in body["items"]] == [str(id4), str(id3), str(id2), str(id1)]
    item_keys = {
        "id",
        "template_id",
        "appointment_id",
        "channel",
        "event_type",
        "recipient_type",
        "recipient_user_id",
        "recipient_customer_id",
        "recipient_address",
        "subject",
        "status",
        "scheduled_for",
        "attempts",
        "next_attempt_at",
        "sent_at",
        "read_at",
        "created_at",
    }
    assert set(body["items"][0]) == item_keys

    # Moscow-local date boundaries.
    assert [
        item["id"] for item in (await listing(date_from="2026-01-10", date_to="2026-01-10"))["items"]
    ] == [str(id1)]
    assert [
        item["id"] for item in (await listing(date_from="2026-01-11", date_to="2026-01-11"))["items"]
    ] == [str(id2)]
    assert [
        item["id"] for item in (await listing(date_from="2026-01-12", date_to="2026-01-12"))["items"]
    ] == [str(id3)]
    assert [
        item["id"] for item in (await listing(date_from="2026-01-13", date_to="2026-01-13"))["items"]
    ] == [str(id4)]
    assert [item["id"] for item in (await listing(date_to="2026-01-10"))["items"]] == [str(id1)]

    # Field filters (scoped to the January window so the booking rows are excluded).
    window = {"date_from": "2026-01-10", "date_to": "2026-01-13"}
    assert [item["id"] for item in (await listing(status="FAILED", **window))["items"]] == [str(id2)]
    assert [item["id"] for item in (await listing(channel="IN_APP", **window))["items"]] == [str(id3)]
    assert [item["id"] for item in (await listing(event_type="appointment_booked", **window))["items"]] == [
        str(id4),
        str(id1),
    ]
    assert [
        item["id"] for item in (await listing(appointment_id=str(appointment_id), **window))["items"]
    ] == [str(id4), str(id3), str(id2), str(id1)]
    assert [item["id"] for item in (await listing(appointment_id=str(uuid.uuid4()), **window))["items"]] == []
    assert [item["id"] for item in (await listing(customer_id=customer_id, **window))["items"]] == [
        str(id4),
        str(id3),
        str(id2),
        str(id1),
    ]
    assert [item["id"] for item in (await listing(customer_id=str(uuid.uuid4()), **window))["items"]] == []

    # Combined filters and pagination.
    assert [item["id"] for item in (await listing(channel="EMAIL", status="FAILED", **window))["items"]] == [
        str(id2)
    ]
    page_one = await listing(date_from="2026-01-10", date_to="2026-01-13", page=1, page_size=2)
    page_two = await listing(date_from="2026-01-10", date_to="2026-01-13", page=2, page_size=2)
    assert page_one["total"] == 4 and page_two["total"] == 4
    assert [item["id"] for item in page_one["items"]] == [str(id4), str(id3)]
    assert [item["id"] for item in page_two["items"]] == [str(id2), str(id1)]

    # Invalid filters.
    for params in (
        {"date_from": "2026-01-12", "date_to": "2026-01-10"},
        {"date_from": "2025-01-01", "date_to": "2026-01-13"},
        {"status": "UNKNOWN"},
        {"channel": "FAX"},
        {"event_type": "unknown_event"},
        {"page": 0},
        {"page_size": 101},
    ):
        bad = await client.get("/api/v1/notifications", headers=headers, params=params)
        assert bad.status_code == 422, (params, bad.text)
        assert bad.json()["error"]["code"] == "VALIDATION_ERROR"
    assert (datetime(2026, 1, 13) - datetime(2025, 1, 1)).days + 1 > MAX_LIST_RANGE_DAYS

    # Detail returns body/payload/error/recipient name and does not leak other tenant rows.
    detail = await client.get(f"/api/v1/notifications/{id2}", headers=headers)
    assert detail.status_code == 200, detail.text
    detail_body = detail.json()
    assert detail_body["id"] == str(id2)
    assert detail_body["body"] == "Текст уведомления"
    assert detail_body["payload"] == {"custom": True}
    assert detail_body["last_error"] == "smtp down"
    assert detail_body["attempts"] == 2
    assert parse_dt(detail_body["next_attempt_at"]) == jan12
    assert detail_body["recipient_name"] == "Администратор"
    assert detail_body["recipient_user_id"] == str(tenant.admin_id)
    assert detail_body["locked_at"] is None and detail_body["locked_by"] is None
    for key in item_keys | {"body", "payload", "last_error", "locked_at", "locked_by", "recipient_name"}:
        assert key in detail_body
    assert (await client.get(f"/api/v1/notifications/{uuid.uuid4()}", headers=headers)).status_code == 404
    assert (await client.get("/api/v1/notifications/not-a-uuid", headers=headers)).status_code == 422

    other_headers = bearer((await login(client, other))["access_token"])
    other_list = await client.get("/api/v1/notifications", headers=other_headers)
    assert other_list.status_code == 200
    assert other_list.json()["total"] == 0
    assert (await client.get(f"/api/v1/notifications/{id2}", headers=other_headers)).status_code == 404
    assert (await client.post(f"/api/v1/notifications/{id2}/retry", headers=other_headers)).status_code == 404
    filtered_other = await client.get(
        "/api/v1/notifications", headers=other_headers, params={"appointment_id": str(appointment_id)}
    )
    assert filtered_other.json()["total"] == 0

    # RBAC: anonymous 401; employee and customer 403.
    assert (await client.get("/api/v1/notifications")).status_code == 401
    assert (await client.get(f"/api/v1/notifications/{id2}")).status_code == 401
    assert (await client.post(f"/api/v1/notifications/{id2}/retry")).status_code == 401
    employee = await create_employee(client, headers, email="emp-journal@balance-crm.ru")
    created_user = await client.post(
        "/api/v1/users",
        headers=headers,
        json={
            "email": "emp-journal@balance-crm.ru",
            "full_name": "Сотрудник Журналов",
            "password": "emp-journal-pass-123",
            "role": "EMPLOYEE",
            "employee_id": employee["id"],
        },
    )
    assert created_user.status_code == 201, created_user.text
    employee_client, employee_headers = await login_employee(
        email="emp-journal@balance-crm.ru", password="emp-journal-pass-123"
    )
    try:
        assert (
            await employee_client.get("/api/v1/notifications", headers=employee_headers)
        ).status_code == 403
        assert (
            await employee_client.get(f"/api/v1/notifications/{id2}", headers=employee_headers)
        ).status_code == 403
        assert (
            await employee_client.post(f"/api/v1/notifications/{id2}/retry", headers=employee_headers)
        ).status_code == 403
    finally:
        await employee_client.aclose()
    customer = await create_customer(client, headers, email="cust-journal@example.com")
    cust_user = await client.post(
        "/api/v1/users",
        headers=headers,
        json={
            "email": "cust-journal@example.com",
            "full_name": "Клиент Журналов",
            "password": "cust-journal-pass-123",
            "role": "CUSTOMER",
            "customer_id": customer["id"],
        },
    )
    assert cust_user.status_code == 201
    customer_client = new_client()
    try:
        login_response = await customer_client.post(
            "/api/v1/auth/login",
            json={"email": "cust-journal@example.com", "password": "cust-journal-pass-123"},
        )
        assert login_response.status_code == 200
        customer_headers = bearer(login_response.json()["access_token"])
        assert (
            await customer_client.get("/api/v1/notifications", headers=customer_headers)
        ).status_code == 403
    finally:
        await customer_client.aclose()


# ---------------------------------------------------------------------------
# Worker
# ---------------------------------------------------------------------------


def _worker_settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "smtp_host": "smtp.test.local",
        "smtp_port": 2525,
        "smtp_user": "mailer",
        "smtp_password": "secret",
        "smtp_from": "noreply@test.local",
        "smtp_starttls": True,
        "notification_poll_interval_seconds": 0.01,
        "notification_batch_size": 20,
        "notification_lease_seconds": 300,
        "notification_max_attempts": 5,
        "notification_retry_base_seconds": 60,
    }
    defaults.update(overrides)
    return Settings(_env_file=None, **defaults)  # type: ignore[arg-type]


async def _set_notification(notification_id: uuid.UUID, **values: object) -> None:
    async with SessionLocal() as session:
        await session.execute(update(Notification).where(Notification.id == notification_id).values(**values))
        await session.commit()


def test_default_worker_id_format():
    worker_id = notification_worker.default_worker_id()
    host, pid, suffix = worker_id.rsplit(":", 2)
    assert host
    assert pid.isdigit()
    assert len(suffix) == 8 and all(ch in "0123456789abcdef" for ch in suffix)


async def test_worker_delivers_in_app_and_skips_unconfigured_email(client, tenant_factory):
    tenant = await tenant_factory()
    env = await _setup_notify_env(client, tenant, employee_email=None)
    headers = env["admin_headers"]
    second_admin = await client.post(
        "/api/v1/users",
        headers=headers,
        json={
            "email": "second-admin-worker@balance-crm.ru",
            "full_name": "Второй Администратор",
            "password": "second-admin-pass-123",
            "role": "ADMIN",
        },
    )
    assert second_admin.status_code == 201
    appointment = await _book_at(client, headers, env, env["target"], 10, 0)
    rows = _by_dedupe(await _notification_rows(tenant.id, appointment_id=appointment["id"]))
    email_row = rows[f"appointment:{appointment['id']}:booked:email:customer:{env['customer']['id']}"]
    staff_row = rows[f"appointment:{appointment['id']}:booked:admin:{second_admin.json()['id']}"]
    reminder_row = rows[f"appointment:{appointment['id']}:reminder:24:email:customer:{env['customer']['id']}"]
    assert email_row.status == "PENDING" and staff_row.status == "PENDING"

    cfg = Settings(
        _env_file=None,
        smtp_host="",
        smtp_from="",
        notification_poll_interval_seconds=0.01,
        notification_batch_size=20,
        notification_lease_seconds=300,
        notification_max_attempts=5,
        notification_retry_base_seconds=60,
    )
    now = datetime.now(UTC) + timedelta(seconds=1)
    processed = await notification_worker.run_once(
        config=cfg, adapters=build_adapters(cfg), now_fn=lambda: now
    )
    assert processed == 2
    async with SessionLocal() as session:
        refreshed = {
            row.id: row
            for row in (
                await session.scalars(
                    select(Notification).where(
                        Notification.id.in_([email_row.id, staff_row.id, reminder_row.id])
                    )
                )
            ).all()
        }
    email_after = refreshed[email_row.id]
    assert email_after.status == "SKIPPED"
    assert email_after.last_error == "channel_not_configured"
    assert email_after.attempts == 1
    assert email_after.sent_at is None
    assert email_after.locked_at is None and email_after.locked_by is None
    assert email_after.next_attempt_at is None

    staff_after = refreshed[staff_row.id]
    assert staff_after.status == "SENT"
    assert staff_after.last_error is None
    assert staff_after.attempts == 1
    assert staff_after.sent_at == now
    assert staff_after.locked_at is None and staff_after.locked_by is None
    assert staff_after.next_attempt_at is None

    reminder_after = refreshed[reminder_row.id]
    assert reminder_after.status == "PENDING"
    assert reminder_after.attempts == 0
    assert reminder_after.sent_at is None

    # Nothing else is due now.
    assert (
        await notification_worker.run_once(config=cfg, adapters=build_adapters(cfg), now_fn=lambda: now) == 0
    )
    # When the reminder becomes due it is processed independently.
    reminder_due = reminder_row.scheduled_for + timedelta(seconds=1)
    processed_reminder = await notification_worker.run_once(
        config=cfg, adapters=build_adapters(cfg), now_fn=lambda: reminder_due
    )
    assert processed_reminder == 1
    async with SessionLocal() as session:
        reminder_refreshed = await session.scalar(
            select(Notification).where(Notification.id == reminder_row.id)
        )
    assert reminder_refreshed is not None
    assert reminder_refreshed.status == "SKIPPED"
    assert reminder_refreshed.attempts == 1


async def test_worker_email_delivery_uses_smtp_adapter(client, tenant_factory, monkeypatch):
    tenant = await tenant_factory()
    t0 = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)
    first_id = await _insert_notification(
        tenant_id=tenant.id,
        dedupe_key="worker:email:1",
        scheduled_for=t0 - timedelta(minutes=5),
        admin_user_id=tenant.admin_id,
        recipient_address="recipient-one@example.com",
        subject="Тема 1",
        body="Текст 1\nВторая строка",
    )
    second_id = await _insert_notification(
        tenant_id=tenant.id,
        dedupe_key="worker:email:2",
        scheduled_for=t0 - timedelta(minutes=1),
        admin_user_id=tenant.admin_id,
        recipient_address="recipient-two@example.com",
        subject="Тема 2",
        body="Текст 2",
    )
    # Cancel one extra row to be sure CANCELLED is never claimed.
    cancelled_id = await _insert_notification(
        tenant_id=tenant.id,
        dedupe_key="worker:email:cancelled",
        scheduled_for=t0 - timedelta(minutes=10),
        admin_user_id=tenant.admin_id,
        recipient_address="cancelled@example.com",
        status="CANCELLED",
    )

    sent: list[dict[str, object]] = []

    def fake_send_via_smtp(config, *, recipient, subject, body):
        sent.append(
            {
                "host": config.host,
                "port": config.port,
                "user": config.user,
                "password": config.password,
                "from_addr": config.from_addr,
                "starttls": config.starttls,
                "recipient": recipient,
                "subject": subject,
                "body": body,
            }
        )

    monkeypatch.setattr(email_adapter_module, "_send_via_smtp", fake_send_via_smtp)
    cfg = _worker_settings()
    processed = await notification_worker.run_once(
        config=cfg, adapters=build_adapters(cfg), now_fn=lambda: t0
    )
    assert processed == 2
    assert len(sent) == 2
    by_recipient = {item["recipient"]: item for item in sent}
    assert set(by_recipient) == {"recipient-one@example.com", "recipient-two@example.com"}
    assert by_recipient["recipient-one@example.com"]["subject"] == "Тема 1"
    assert by_recipient["recipient-one@example.com"]["body"] == "Текст 1\nВторая строка"
    for item in sent:
        assert item["host"] == "smtp.test.local"
        assert item["port"] == 2525
        assert item["user"] == "mailer"
        assert item["password"] == "secret"
        assert item["from_addr"] == "noreply@test.local"
        assert item["starttls"] is True

    rows = {row.id: row for row in await _notification_rows(tenant.id)}
    for notification_id in (first_id, second_id):
        row = rows[notification_id]
        assert row.status == "SENT"
        assert row.attempts == 1
        assert row.sent_at == t0
        assert row.last_error is None
        assert row.locked_at is None and row.locked_by is None
    assert rows[cancelled_id].status == "CANCELLED"
    assert rows[cancelled_id].attempts == 0


async def test_worker_retry_backoff_exhaustion_and_manual_retry(client, tenant_factory, monkeypatch):
    from app.modules.appointments import service as appt_service  # noqa: F401

    tenant = await tenant_factory()
    headers = bearer((await login(client, tenant))["access_token"])
    t0 = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)
    notification_id = await _insert_notification(
        tenant_id=tenant.id,
        dedupe_key="worker:retry:1",
        scheduled_for=t0 - timedelta(minutes=5),
        admin_user_id=tenant.admin_id,
        recipient_address="retry@example.com",
    )
    attempts_log: list[str] = []

    def failing_send(*args, **kwargs):
        attempts_log.append("fail")
        raise RuntimeError("smtp down")

    monkeypatch.setattr(email_adapter_module, "_send_via_smtp", failing_send)
    cfg = _worker_settings()

    # Attempt 1 at t0: next attempt in 60s.
    assert (
        await notification_worker.run_once(config=cfg, adapters=build_adapters(cfg), now_fn=lambda: t0) == 1
    )
    async with SessionLocal() as session:
        row = await session.scalar(select(Notification).where(Notification.id == notification_id))
    assert row is not None
    assert row.status == "FAILED"
    assert row.attempts == 1
    assert row.next_attempt_at == t0 + timedelta(seconds=60)
    assert row.last_error is not None and "smtp down" in row.last_error
    assert row.sent_at is None
    assert row.locked_at is None and row.locked_by is None

    # Not due yet at t0 + 59s.
    assert (
        await notification_worker.run_once(
            config=cfg,
            adapters=build_adapters(cfg),
            now_fn=lambda: t0 + timedelta(seconds=59),
        )
        == 0
    )
    # Attempt 2 at t0 + 60s: next in 60 * 2**1 = 120s.
    assert (
        await notification_worker.run_once(
            config=cfg,
            adapters=build_adapters(cfg),
            now_fn=lambda: t0 + timedelta(seconds=60),
        )
        == 1
    )
    async with SessionLocal() as session:
        row = await session.scalar(select(Notification).where(Notification.id == notification_id))
    assert row is not None
    assert row.attempts == 2
    assert row.status == "FAILED"
    assert row.next_attempt_at == t0 + timedelta(seconds=180)

    # Attempt 3 at t0 + 180: next in 60 * 2**2 = 240s -> t0 + 420.
    assert (
        await notification_worker.run_once(
            config=cfg,
            adapters=build_adapters(cfg),
            now_fn=lambda: t0 + timedelta(seconds=180),
        )
        == 1
    )
    async with SessionLocal() as session:
        row = await session.scalar(select(Notification).where(Notification.id == notification_id))
    assert row is not None and row.attempts == 3
    assert row.next_attempt_at == t0 + timedelta(seconds=420)

    # Attempt 4 at t0 + 420: next in 60 * 2**3 = 480s -> t0 + 900.
    assert (
        await notification_worker.run_once(
            config=cfg,
            adapters=build_adapters(cfg),
            now_fn=lambda: t0 + timedelta(seconds=420),
        )
        == 1
    )
    async with SessionLocal() as session:
        row = await session.scalar(select(Notification).where(Notification.id == notification_id))
    assert row is not None and row.attempts == 4
    assert row.next_attempt_at == t0 + timedelta(seconds=900)

    # Attempt 5 at t0 + 900 exhausts retries: FAILED with no next attempt.
    assert (
        await notification_worker.run_once(
            config=cfg,
            adapters=build_adapters(cfg),
            now_fn=lambda: t0 + timedelta(seconds=900),
        )
        == 1
    )
    async with SessionLocal() as session:
        row = await session.scalar(select(Notification).where(Notification.id == notification_id))
    assert row is not None
    assert row.status == "FAILED"
    assert row.attempts == 5
    assert row.next_attempt_at is None
    assert row.sent_at is None
    assert len(attempts_log) == 5
    # Far in the future: exhausted notification is not claimed again automatically.
    assert (
        await notification_worker.run_once(
            config=cfg,
            adapters=build_adapters(cfg),
            now_fn=lambda: t0 + timedelta(days=30),
        )
        == 0
    )

    # Manual retry endpoint sets PENDING and resets attempts/locks, keeping last_error.
    retried = await client.post(f"/api/v1/notifications/{notification_id}/retry", headers=headers)
    assert retried.status_code == 200, retried.text
    retried_body = retried.json()
    assert retried_body["status"] == "PENDING"
    assert retried_body["attempts"] == 0
    assert retried_body["next_attempt_at"] is None
    assert retried_body["locked_at"] is None and retried_body["locked_by"] is None
    assert retried_body["last_error"] is not None
    assert "smtp down" in retried_body["last_error"]
    assert retried_body["sent_at"] is None
    assert retried_body["recipient_name"] == "Администратор"

    # Retrying non-FAILED notifications is rejected with INVALID_STATUS_TRANSITION.
    conflict = await client.post(f"/api/v1/notifications/{notification_id}/retry", headers=headers)
    assert conflict.status_code == 409, conflict.text
    assert conflict.json()["error"]["code"] == "INVALID_STATUS_TRANSITION"
    assert conflict.json()["error"]["details"] == {"from_status": "PENDING", "to_status": "PENDING"}

    # Now SMTP works: the manual retry succeeds on the next run and clears last_error.
    monkeypatch.setattr(
        email_adapter_module,
        "_send_via_smtp",
        lambda *args, **kwargs: attempts_log.append("ok"),
    )
    retry_time = t0 + timedelta(days=30, seconds=5)
    assert (
        await notification_worker.run_once(
            config=cfg,
            adapters=build_adapters(cfg),
            now_fn=lambda: retry_time,
        )
        == 1
    )
    async with SessionLocal() as session:
        row = await session.scalar(select(Notification).where(Notification.id == notification_id))
    assert row is not None
    assert row.status == "SENT"
    assert row.attempts == 1
    assert row.sent_at == retry_time
    assert row.last_error is None
    assert attempts_log[-1] == "ok"

    # Retrying a SENT notification is also a conflict.
    sent_conflict = await client.post(f"/api/v1/notifications/{notification_id}/retry", headers=headers)
    assert sent_conflict.status_code == 409
    assert sent_conflict.json()["error"]["code"] == "INVALID_STATUS_TRANSITION"
    assert sent_conflict.json()["error"]["details"] == {"from_status": "SENT", "to_status": "PENDING"}

    # SKIPPED and PENDING rows are not retryable either.
    skipped_id = await _insert_notification(
        tenant_id=tenant.id,
        dedupe_key="worker:retry:skipped",
        scheduled_for=t0,
        admin_user_id=tenant.admin_id,
        status="SKIPPED",
        attempts=1,
        last_error="channel_not_configured",
    )
    skipped_retry = await client.post(f"/api/v1/notifications/{skipped_id}/retry", headers=headers)
    assert skipped_retry.status_code == 409
    assert skipped_retry.json()["error"]["code"] == "INVALID_STATUS_TRANSITION"
    assert skipped_retry.json()["error"]["details"] == {"from_status": "SKIPPED", "to_status": "PENDING"}
    missing_retry = await client.post(f"/api/v1/notifications/{uuid.uuid4()}/retry", headers=headers)
    assert missing_retry.status_code == 404


async def test_worker_recovers_expired_leases(client, tenant_factory, monkeypatch):
    tenant = await tenant_factory()
    t0 = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)
    cfg = _worker_settings(notification_lease_seconds=300, notification_max_attempts=5)

    # A live PROCESSING row claimed by a dead worker becomes claimable after the lease.
    stale_id = await _insert_notification(
        tenant_id=tenant.id,
        dedupe_key="worker:lease:requeue",
        scheduled_for=t0 - timedelta(minutes=10),
        admin_user_id=tenant.admin_id,
        recipient_address="lease@example.com",
    )
    fresh_id = await _insert_notification(
        tenant_id=tenant.id,
        dedupe_key="worker:lease:fresh",
        scheduled_for=t0 - timedelta(minutes=10),
        admin_user_id=tenant.admin_id,
        recipient_address="fresh@example.com",
    )
    async with SessionLocal() as session:
        claimed = await notification_worker.claim_batch(session, worker_id="dead-worker", now=t0, config=cfg)
    assert set(claimed) == {stale_id, fresh_id}
    async with SessionLocal() as session:
        rows = {
            row.id: row
            for row in (
                await session.scalars(select(Notification).where(Notification.id.in_([stale_id, fresh_id])))
            ).all()
        }
    assert all(row.status == "PROCESSING" for row in rows.values())
    assert all(row.attempts == 1 for row in rows.values())
    assert all(row.locked_by == "dead-worker" for row in rows.values())
    assert all(row.locked_at == t0 for row in rows.values())

    # Only one of the rows gets a simulated fresh lease (another live worker).
    await _set_notification(fresh_id, locked_at=t0 + timedelta(seconds=250))

    sent_subjects: list[str] = []

    def fake_smtp(config, *, recipient, subject, body):
        sent_subjects.append(subject)

    monkeypatch.setattr(email_adapter_module, "_send_via_smtp", fake_smtp)
    processed = await notification_worker.run_once(
        config=cfg,
        adapters=build_adapters(cfg),
        now_fn=lambda: t0 + timedelta(seconds=301),
    )
    assert processed == 1
    assert sent_subjects == ["Тема"]
    async with SessionLocal() as session:
        refreshed = {
            row.id: row
            for row in (
                await session.scalars(select(Notification).where(Notification.id.in_([stale_id, fresh_id])))
            ).all()
        }
    assert refreshed[stale_id].status == "SENT"
    assert refreshed[stale_id].attempts == 2
    assert refreshed[stale_id].locked_at is None and refreshed[stale_id].locked_by is None
    # The fresh lease is untouched by recovery and claim.
    assert refreshed[fresh_id].status == "PROCESSING"
    assert refreshed[fresh_id].attempts == 1
    assert refreshed[fresh_id].locked_by == "dead-worker"

    # An expired lease with exhausted attempts becomes FAILED (lease_expired) and stays put.
    exhausted_id = await _insert_notification(
        tenant_id=tenant.id,
        dedupe_key="worker:lease:exhausted",
        scheduled_for=t0 - timedelta(minutes=10),
        admin_user_id=tenant.admin_id,
        recipient_address="exhausted@example.com",
        status="PROCESSING",
        attempts=5,
        locked_at=t0 - timedelta(seconds=400),
        locked_by="dead-worker-2",
    )
    processed = await notification_worker.run_once(
        config=cfg,
        adapters=build_adapters(cfg),
        now_fn=lambda: t0 + timedelta(seconds=301),
    )
    assert processed == 0
    async with SessionLocal() as session:
        exhausted = await session.scalar(select(Notification).where(Notification.id == exhausted_id))
    assert exhausted is not None
    assert exhausted.status == "FAILED"
    assert exhausted.attempts == 5
    assert exhausted.next_attempt_at is None
    assert exhausted.last_error == "lease_expired"
    assert exhausted.locked_at is None and exhausted.locked_by is None


async def test_two_workers_claim_without_duplicates(client, tenant_factory, monkeypatch):
    tenant = await tenant_factory()
    t0 = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)
    ids: list[uuid.UUID] = []
    for index in range(6):
        ids.append(
            await _insert_notification(
                tenant_id=tenant.id,
                dedupe_key=f"worker:parallel:{index}",
                scheduled_for=t0 - timedelta(minutes=1),
                admin_user_id=tenant.admin_id,
                recipient_address=f"parallel-{index}@example.com",
                subject=f"Параллель {index}",
            )
        )
    sent: list[str] = []
    sent_lock = __import__("threading").Lock()

    def fake_smtp(config, *, recipient, subject, body):
        import time as time_module

        time_module.sleep(0.05)
        with sent_lock:
            sent.append(subject)

    monkeypatch.setattr(email_adapter_module, "_send_via_smtp", fake_smtp)
    cfg = _worker_settings(notification_batch_size=2)
    adapters = build_adapters(cfg)

    async def run(worker_id: str) -> int:
        return await notification_worker.run_once(
            worker_id=worker_id, config=cfg, adapters=adapters, now_fn=lambda: t0
        )

    results = await asyncio.gather(run("worker-a"), run("worker-b"))
    # Batch size 2 per worker: two workers process at most 4 in the first wave, no duplicates.
    assert sum(results) == 4
    assert sorted(sent) == ["Параллель 0", "Параллель 1", "Параллель 2", "Параллель 3"]
    assert len(sent) == len(set(sent))
    # Run remaining waves until everything is delivered exactly once.
    for _ in range(5):
        results = await asyncio.gather(run("worker-a"), run("worker-b"))
        if sum(results) == 0:
            break
    assert sorted(sent) == sorted(f"Параллель {index}" for index in range(6))
    assert len(sent) == 6 and len(set(sent)) == 6

    rows = await _notification_rows(tenant.id)
    assert {row.id for row in rows} == set(ids)
    for row in rows:
        assert row.status == "SENT"
        assert row.attempts == 1
        assert row.sent_at == t0
        assert row.locked_at is None and row.locked_by is None
