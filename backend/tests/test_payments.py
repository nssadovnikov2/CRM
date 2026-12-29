import uuid
from datetime import UTC, datetime, time, timedelta

from sqlalchemy import select

from app.core.db import SessionLocal
from app.modules.appointments import service as appointment_service
from app.modules.audit.models import AuditLog
from app.modules.payments.models import Payment
from tests.appointment_helpers import (
    bind_services as _bind,
)
from tests.appointment_helpers import (
    book as _book,
)
from tests.appointment_helpers import (
    create_customer as _create_customer,
)
from tests.appointment_helpers import (
    create_service as _create_service,
)
from tests.appointment_helpers import (
    local_msk,
    moscow_today,
    parse_dt,
)
from tests.appointment_helpers import (
    setup_base as _setup_base,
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


async def _pay(client, headers, appointment_id, amount_minor, **extra):
    payload: dict = {"amount_minor": amount_minor, "method": "CARD"}
    payload.update(extra)
    return await client.post(f"/api/v1/appointments/{appointment_id}/payments", headers=headers, json=payload)


async def _refund(client, headers, payment_id, amount_minor, **extra):
    payload: dict = {"amount_minor": amount_minor}
    payload.update(extra)
    return await client.post(f"/api/v1/payments/{payment_id}/refund", headers=headers, json=payload)


async def _payments_rows() -> list[Payment]:
    async with SessionLocal() as session:
        return list((await session.scalars(select(Payment).order_by(Payment.created_at, Payment.id))).all())


async def test_record_payment_summary_events_and_audit(client, tenant_factory):
    tenant = await tenant_factory()
    headers, employee, service, customer, target = await _setup_base(client, tenant)
    created = (
        await _book(
            client,
            headers,
            customer_id=customer["id"],
            service_id=service["id"],
            employee_id=employee["id"],
            starts_at=local_msk(target, 10, 0),
        )
    ).json()
    appointment_id = created["id"]
    assert created["payment_summary"] == {
        "total_due_minor": 350000,
        "paid_minor": 0,
        "refunded_minor": 0,
        "balance_minor": 350000,
        "payment_status": "UNPAID",
    }

    before = datetime.now(UTC)
    first = await _pay(client, headers, appointment_id, 100000, method="CARD", note="  Предоплата  ")
    assert first.status_code == 201, first.text
    first_body = first.json()
    assert set(first_body) == {"payment", "payment_summary"}
    payment = first_body["payment"]
    assert payment["appointment_id"] == appointment_id
    assert payment["kind"] == "RECEIVED"
    assert payment["amount_minor"] == 100000
    assert payment["method"] == "CARD"
    assert payment["note"] == "Предоплата"
    assert payment["created_by_user_id"] == str(tenant.admin_id)
    paid_at = parse_dt(payment["paid_at"])
    assert paid_at.tzinfo is not None
    assert before - timedelta(seconds=5) <= paid_at <= datetime.now(UTC) + timedelta(seconds=5)
    parse_dt(payment["created_at"])
    assert first_body["payment_summary"] == {
        "total_due_minor": 350000,
        "paid_minor": 100000,
        "refunded_minor": 0,
        "balance_minor": 250000,
        "payment_status": "PARTIALLY_PAID",
    }

    detail = (await client.get(f"/api/v1/appointments/{appointment_id}", headers=headers)).json()
    assert detail["payment_summary"] == first_body["payment_summary"]
    listed = (await client.get("/api/v1/appointments", headers=headers)).json()
    assert listed["items"][0]["payment_summary"] == first_body["payment_summary"]

    # Explicit paid_at with an offset is stored in UTC.
    second = await _pay(
        client,
        headers,
        appointment_id,
        250000,
        method="CASH",
        paid_at="2026-12-20T10:00:00+03:00",
        note="Остаток",
    )
    assert second.status_code == 201, second.text
    second_body = second.json()
    assert parse_dt(second_body["payment"]["paid_at"]) == datetime(2026, 12, 20, 7, 0, tzinfo=UTC)
    assert second_body["payment"]["note"] == "Остаток"
    assert second_body["payment_summary"] == {
        "total_due_minor": 350000,
        "paid_minor": 350000,
        "refunded_minor": 0,
        "balance_minor": 0,
        "payment_status": "PAID",
    }

    # No remaining balance: any further payment is rejected.
    overpay = await _pay(client, headers, appointment_id, 1, method="CASH")
    assert overpay.status_code == 409, overpay.text
    error = overpay.json()["error"]
    assert error["code"] == "PAYMENT_EXCEEDS_BALANCE"
    assert error["details"] == {"balance_minor": 0, "amount_minor": 1}

    events = (await client.get(f"/api/v1/appointments/{appointment_id}/events", headers=headers)).json()
    assert [event["type"] for event in events] == ["CREATED", "PAYMENT_RECORDED", "PAYMENT_RECORDED"]
    first_event, second_event = events[1], events[2]
    assert first_event["comment"] == "Предоплата"
    assert first_event["from_status"] is None and first_event["to_status"] is None
    assert first_event["changes"]["payment_id"] == payment["id"]
    assert first_event["changes"]["kind"] == "RECEIVED"
    assert first_event["changes"]["amount_minor"] == 100000
    assert first_event["changes"]["payment_summary"]["payment_status"] == "PARTIALLY_PAID"
    assert second_event["changes"]["payment_summary"]["payment_status"] == "PAID"
    assert second_event["changes"]["currency"] == "RUB"

    entries = await audit_entries(tenant.id)
    payment_audits = [(action, entity_id) for action, entity_id in entries if action == "PAYMENT_RECORDED"]
    assert payment_audits == [
        ("PAYMENT_RECORDED", uuid.UUID(payment["id"])),
        ("PAYMENT_RECORDED", uuid.UUID(second_body["payment"]["id"])),
    ]
    async with SessionLocal() as session:
        logs = list(
            (
                await session.scalars(
                    select(AuditLog).where(
                        AuditLog.tenant_id == tenant.id, AuditLog.action == "PAYMENT_RECORDED"
                    )
                )
            ).all()
        )
    assert all(log.entity_type == "payment" for log in logs)
    assert all(log.changes is not None and log.changes["kind"] == "RECEIVED" for log in logs)

    rows = await _payments_rows()
    assert len(rows) == 2
    assert [row.kind for row in rows] == ["RECEIVED", "RECEIVED"]

    # Journal of payments for admin, sorted by paid_at desc (today's payment precedes December's one).
    journal = (await client.get("/api/v1/payments", headers=headers)).json()
    assert journal["total"] == 2
    assert journal["page"] == 1 and journal["page_size"] == 20
    assert [item["id"] for item in journal["items"]] == [
        payment["id"],
        second_body["payment"]["id"],
    ]


async def test_payment_validation_and_zero_total_appointment(client, tenant_factory):
    tenant = await tenant_factory()
    headers, employee, service, customer, target = await _setup_base(client, tenant)
    created = (
        await _book(
            client,
            headers,
            customer_id=customer["id"],
            service_id=service["id"],
            employee_id=employee["id"],
            starts_at=local_msk(target, 10, 0),
        )
    ).json()
    appointment_id = created["id"]
    url = f"/api/v1/appointments/{appointment_id}/payments"

    bad_payloads = [
        {"amount_minor": 0, "method": "CASH"},
        {"amount_minor": -100, "method": "CASH"},
        {"amount_minor": 10**16, "method": "CASH"},
        {"amount_minor": 1000, "method": "CRYPTO"},
        {"amount_minor": 1000, "method": "CASH", "tenant_id": str(tenant.id)},
        {"amount_minor": 1000, "method": "CASH", "kind": "REFUND"},
        {"amount_minor": 1000, "method": "CASH", "paid_at": "2026-12-20T10:00:00"},
        {"amount_minor": 1000, "method": "CASH", "note": "x" * 501},
        {"method": "CASH"},
        {"amount_minor": 1000},
    ]
    for payload in bad_payloads:
        response = await client.post(url, headers=headers, json=payload)
        assert response.status_code == 422, (payload, response.text)
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"

    # Missing appointment / unknown method values.
    missing = await _pay(client, headers, str(uuid.uuid4()), 1000)
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "NOT_FOUND"

    # Blank note is normalised to null; offset datetime kept as UTC.
    ok = await _pay(
        client,
        headers,
        appointment_id,
        1000,
        paid_at="2026-12-20T23:30:00+03:00",
        note="   ",
    )
    assert ok.status_code == 201, ok.text
    assert ok.json()["payment"]["note"] is None
    assert parse_dt(ok.json()["payment"]["paid_at"]) == datetime(2026, 12, 20, 20, 30, tzinfo=UTC)

    # Exceeding the remaining balance after the 10.00 payment.
    too_much = await _pay(client, headers, appointment_id, 349001, method="CASH")
    assert too_much.status_code == 409, too_much.text
    assert too_much.json()["error"]["code"] == "PAYMENT_EXCEEDS_BALANCE"
    assert too_much.json()["error"]["details"] == {"balance_minor": 349000, "amount_minor": 349001}

    # A fully discounted appointment requires no payment and rejects any.
    free = await _book(
        client,
        headers,
        customer_id=customer["id"],
        service_id=service["id"],
        employee_id=employee["id"],
        starts_at=local_msk(target, 12, 0),
        discount={"type": "PERCENT", "value": 100},
    )
    assert free.status_code == 201, free.text
    free_body = free.json()
    assert free_body["total_due_minor"] == 0
    assert free_body["payment_summary"]["payment_status"] == "NOT_REQUIRED"
    rejected = await _pay(client, headers, free_body["id"], 100, method="CASH")
    assert rejected.status_code == 409, rejected.text
    assert rejected.json()["error"]["code"] == "PAYMENT_EXCEEDS_BALANCE"
    assert rejected.json()["error"]["details"] == {"balance_minor": 0, "amount_minor": 100}

    rows = await _payments_rows()
    assert len(rows) == 1
    assert rows[0].amount_minor == 1000
    events = (await client.get(f"/api/v1/appointments/{appointment_id}/events", headers=headers)).json()
    assert [event["type"] for event in events] == ["CREATED", "PAYMENT_RECORDED"]
    free_events = (await client.get(f"/api/v1/appointments/{free_body['id']}/events", headers=headers)).json()
    assert [event["type"] for event in free_events] == ["CREATED"]
    actions = await audit_actions(tenant.id)
    assert actions.count("PAYMENT_RECORDED") == 1


async def test_refunds_partial_full_limits_and_refund_of_refund(client, tenant_factory):
    tenant = await tenant_factory()
    headers, employee, service, customer, target = await _setup_base(client, tenant)
    created = (
        await _book(
            client,
            headers,
            customer_id=customer["id"],
            service_id=service["id"],
            employee_id=employee["id"],
            starts_at=local_msk(target, 10, 0),
        )
    ).json()
    appointment_id = created["id"]
    payment = (await _pay(client, headers, appointment_id, 350000, method="CASH")).json()["payment"]
    assert payment["kind"] == "RECEIVED"

    # Partial refund inherits original method when not specified.
    partial = await _refund(client, headers, payment["id"], 100000, note="Частичный возврат")
    assert partial.status_code == 201, partial.text
    partial_body = partial.json()
    refund = partial_body["payment"]
    assert refund["kind"] == "REFUND"
    assert refund["appointment_id"] == appointment_id
    assert refund["amount_minor"] == 100000
    assert refund["method"] == "CASH"
    assert refund["note"] == "Частичный возврат"
    assert refund["created_by_user_id"] == str(tenant.admin_id)
    assert partial_body["payment_summary"] == {
        "total_due_minor": 350000,
        "paid_minor": 350000,
        "refunded_minor": 100000,
        "balance_minor": 100000,
        "payment_status": "PARTIALLY_PAID",
    }

    events = (await client.get(f"/api/v1/appointments/{appointment_id}/events", headers=headers)).json()
    assert [event["type"] for event in events] == ["CREATED", "PAYMENT_RECORDED", "REFUND_RECORDED"]
    assert events[-1]["changes"]["payment_id"] == refund["id"]
    assert events[-1]["changes"]["original_payment_id"] == payment["id"]
    assert events[-1]["changes"]["payment_summary"]["refunded_minor"] == 100000
    async with SessionLocal() as session:
        log = await session.scalar(
            select(AuditLog).where(AuditLog.tenant_id == tenant.id, AuditLog.action == "REFUND_RECORDED")
        )
    assert log is not None
    assert log.entity_id == uuid.UUID(refund["id"])
    assert log.changes is not None
    assert log.changes["original_payment_id"] == payment["id"]

    # Remaining refund with an explicit method completes the full refund.
    full = await _refund(client, headers, payment["id"], 250000, method="CARD")
    assert full.status_code == 201, full.text
    full_body = full.json()
    assert full_body["payment"]["method"] == "CARD"
    assert full_body["payment_summary"] == {
        "total_due_minor": 350000,
        "paid_minor": 350000,
        "refunded_minor": 350000,
        "balance_minor": 350000,
        "payment_status": "REFUNDED",
    }

    # Refund cannot exceed net paid (now 0).
    too_much = await _refund(client, headers, payment["id"], 1, method="CASH")
    assert too_much.status_code == 409, too_much.text
    error = too_much.json()["error"]
    assert error["code"] == "REFUND_EXCEEDS_PAID"
    assert error["details"] == {"net_paid_minor": 0, "amount_minor": 1}

    # Refunding a refund entry is not allowed.
    refund_of_refund = await _refund(client, headers, refund["id"], 1000)
    assert refund_of_refund.status_code == 409, refund_of_refund.text
    assert refund_of_refund.json()["error"]["code"] == "PAYMENT_NOT_REFUNDABLE"
    assert refund_of_refund.json()["error"]["details"] == {
        "payment_id": refund["id"],
        "kind": "REFUND",
    }

    # Unknown payment id.
    unknown = await _refund(client, headers, str(uuid.uuid4()), 1000)
    assert unknown.status_code == 404, unknown.text
    assert unknown.json()["error"]["code"] == "NOT_FOUND"

    # Validation on refund body.
    for payload in (
        {"amount_minor": 0},
        {"amount_minor": -5},
        {"amount_minor": 100, "method": "CRYPTO"},
        {"amount_minor": 100, "tenant_id": str(tenant.id)},
        {"amount_minor": 100, "note": "x" * 501},
    ):
        response = await client.post(
            f"/api/v1/payments/{payment['id']}/refund", headers=headers, json=payload
        )
        assert response.status_code == 422, (payload, response.text)

    # After a full refund the appointment can be paid again (new net paid 50000).
    again = await _pay(client, headers, appointment_id, 50000, method="TRANSFER")
    assert again.status_code == 201, again.text
    assert again.json()["payment_summary"] == {
        "total_due_minor": 350000,
        "paid_minor": 400000,
        "refunded_minor": 350000,
        "balance_minor": 300000,
        "payment_status": "PARTIALLY_PAID",
    }
    rows = await _payments_rows()
    assert [(row.kind, row.amount_minor) for row in rows] == [
        ("RECEIVED", 350000),
        ("REFUND", 100000),
        ("REFUND", 250000),
        ("RECEIVED", 50000),
    ]


async def test_payment_cancelled_and_terminal_statuses(client, tenant_factory, monkeypatch):
    tenant = await tenant_factory()
    headers, employee, service, customer, target = await _setup_base(client, tenant)
    first = (
        await _book(
            client,
            headers,
            customer_id=customer["id"],
            service_id=service["id"],
            employee_id=employee["id"],
            starts_at=local_msk(target, 10, 0),
        )
    ).json()
    payment = (await _pay(client, headers, first["id"], 50000, method="CARD")).json()["payment"]

    cancelled = await client.post(f"/api/v1/appointments/{first['id']}/cancel", headers=headers, json={})
    assert cancelled.status_code == 200, cancelled.text
    rejected = await _pay(client, headers, first["id"], 1000, method="CASH")
    assert rejected.status_code == 409, rejected.text
    error = rejected.json()["error"]
    assert error["code"] == "PAYMENT_NOT_ALLOWED"
    assert error["details"] == {"status": "CANCELLED"}

    # Refunds remain allowed for a cancelled appointment.
    refund = await _refund(client, headers, payment["id"], 20000)
    assert refund.status_code == 201, refund.text
    assert refund.json()["payment_summary"] == {
        "total_due_minor": 350000,
        "paid_minor": 50000,
        "refunded_minor": 20000,
        "balance_minor": 320000,
        "payment_status": "PARTIALLY_PAID",
    }

    # Payments are allowed for other terminal statuses (e.g. COMPLETED).
    second = (
        await _book(
            client,
            headers,
            customer_id=customer["id"],
            service_id=service["id"],
            employee_id=employee["id"],
            starts_at=local_msk(target, 12, 0),
        )
    ).json()
    after_start = datetime.combine(target, time(9, 30), tzinfo=UTC)  # 12:30 Moscow
    monkeypatch.setattr(appointment_service, "_now", lambda: after_start)
    completed = await client.post(f"/api/v1/appointments/{second['id']}/complete", headers=headers)
    assert completed.status_code == 200, completed.text
    assert completed.json()["status"] == "COMPLETED"
    paid = await _pay(client, headers, second["id"], 350000, method="CASH")
    assert paid.status_code == 201, paid.text
    assert paid.json()["payment_summary"]["payment_status"] == "PAID"

    rows = await _payments_rows()
    assert [row.kind for row in rows] == ["RECEIVED", "REFUND", "RECEIVED"]


async def test_payments_rbac_and_tenant_isolation(client, tenant_factory, other_tenant_factory):
    tenant = await tenant_factory()
    other = await other_tenant_factory()
    admin_headers = bearer((await login(client, tenant))["access_token"])
    employee_one, employee_one_user = await create_employee_user(
        client, admin_headers, email="emp1@balance-crm.ru"
    )
    employee_two, employee_two_user = await create_employee_user(
        client,
        admin_headers,
        email="emp2@balance-crm.ru",
        first_name="Мария",
        last_name="Петрова",
    )
    service = await _create_service(client, admin_headers)
    await _bind(client, admin_headers, employee_one["id"], [service["id"]])
    await _bind(client, admin_headers, employee_two["id"], [service["id"]])
    customer = await _create_customer(client, admin_headers)
    # `setup_base` already created another employee with the same default email; use our own schedule.
    from tests.appointment_helpers import put_weekly, rule

    for employee in (employee_one, employee_two):
        await put_weekly(client, admin_headers, employee["id"], [rule(w, "09:00", "18:00") for w in range(7)])
    target = moscow_today() + timedelta(days=10)

    appointment_one = (
        await _book(
            client,
            admin_headers,
            customer_id=customer["id"],
            service_id=service["id"],
            employee_id=employee_one["id"],
            starts_at=local_msk(target, 10, 0),
        )
    ).json()
    appointment_two = (
        await _book(
            client,
            admin_headers,
            customer_id=customer["id"],
            service_id=service["id"],
            employee_id=employee_two["id"],
            starts_at=local_msk(target, 10, 0),
        )
    ).json()

    emp1_client, emp1_headers = await login_employee(email="emp1@balance-crm.ru", password="employee12345")
    try:
        own_payment = await _pay(emp1_client, emp1_headers, appointment_one["id"], 100000, method="CASH")
        assert own_payment.status_code == 201, own_payment.text
        own_payment_id = own_payment.json()["payment"]["id"]

        # Employee cannot pay for another employee's appointment.
        forbidden = await _pay(emp1_client, emp1_headers, appointment_two["id"], 100000, method="CASH")
        assert forbidden.status_code == 403, forbidden.text
        assert forbidden.json()["error"]["code"] == "FORBIDDEN"

        # Employee list is limited to own appointments.
        listing = (await emp1_client.get("/api/v1/payments", headers=emp1_headers)).json()
        assert listing["total"] == 1
        assert [item["id"] for item in listing["items"]] == [own_payment_id]
        other_scope = (
            await emp1_client.get(
                "/api/v1/payments",
                headers=emp1_headers,
                params={"appointment_id": appointment_two["id"]},
            )
        ).json()
        assert other_scope["total"] == 0 and other_scope["items"] == []

        # Refunds are admin-only.
        refund_forbidden = await _refund(emp1_client, emp1_headers, own_payment_id, 1000)
        assert refund_forbidden.status_code == 403, refund_forbidden.text
        assert refund_forbidden.json()["error"]["code"] == "FORBIDDEN"

        # Unknown appointment for employee is 404.
        missing = await _pay(emp1_client, emp1_headers, str(uuid.uuid4()), 1000, method="CASH")
        assert missing.status_code == 404
    finally:
        await emp1_client.aclose()

    # Admin sees payments of both employees and pays for employee two.
    admin_list = (await client.get("/api/v1/payments", headers=admin_headers)).json()
    assert admin_list["total"] == 1
    second_payment = await _pay(client, admin_headers, appointment_two["id"], 50000, method="CARD")
    assert second_payment.status_code == 201, second_payment.text
    second_payment_id = second_payment.json()["payment"]["id"]
    admin_list = (await client.get("/api/v1/payments", headers=admin_headers)).json()
    assert admin_list["total"] == 2
    assert {item["id"] for item in admin_list["items"]} == {own_payment_id, second_payment_id}
    by_appointment = (
        await client.get(
            "/api/v1/payments",
            headers=admin_headers,
            params={"appointment_id": appointment_one["id"]},
        )
    ).json()
    assert [item["id"] for item in by_appointment["items"]] == [own_payment_id]

    # Employee two sees only its own payment.
    emp2_client, emp2_headers = await login_employee(email="emp2@balance-crm.ru", password="employee12345")
    try:
        emp2_list = (await emp2_client.get("/api/v1/payments", headers=emp2_headers)).json()
        assert [item["id"] for item in emp2_list["items"]] == [second_payment_id]
    finally:
        await emp2_client.aclose()

    # Customer role has no access to payments endpoints.
    customer_user_response = await client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={
            "email": "client-user@balance-crm.ru",
            "full_name": "Клиентов Иван Петрович",
            "password": "client-user-pass-123",
            "role": "CUSTOMER",
            "customer_id": customer["id"],
        },
    )
    assert customer_user_response.status_code == 201, customer_user_response.text
    customer_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "client-user@balance-crm.ru", "password": "client-user-pass-123"},
    )
    assert customer_login.status_code == 200, customer_login.text
    customer_headers = bearer(customer_login.json()["access_token"])
    assert (await client.get("/api/v1/payments", headers=customer_headers)).status_code == 403
    assert (
        await _pay(client, customer_headers, appointment_one["id"], 1000, method="CASH")
    ).status_code == 403
    assert (await _refund(client, customer_headers, own_payment_id, 1000)).status_code == 403

    # Tenant B sees nothing and cannot touch tenant A appointments or payments.
    other_admin_headers = bearer((await login(client, other))["access_token"])
    other_client = new_client()
    try:
        assert (await other_client.get("/api/v1/payments", headers=other_admin_headers)).json()["total"] == 0
        filtered = (
            await other_client.get(
                "/api/v1/payments",
                headers=other_admin_headers,
                params={"appointment_id": appointment_one["id"]},
            )
        ).json()
        assert filtered["total"] == 0 and filtered["items"] == []
        foreign_pay = await _pay(
            other_client, other_admin_headers, appointment_one["id"], 1000, method="CASH"
        )
        assert foreign_pay.status_code == 404, foreign_pay.text
        foreign_refund = await _refund(other_client, other_admin_headers, own_payment_id, 1000)
        assert foreign_refund.status_code == 404, foreign_refund.text
    finally:
        await other_client.aclose()

    # Employee of tenant A cannot pay for tenant B appointment (404 before 403).
    other_employee = await create_employee(client, other_admin_headers)
    other_service = await _create_service(client, other_admin_headers)
    await _bind(client, other_admin_headers, other_employee["id"], [other_service["id"]])
    other_customer = await _create_customer(
        client, other_admin_headers, email="client-b@example.com", phone="+7 903 000-00-02"
    )
    from tests.appointment_helpers import put_weekly as _put_weekly
    from tests.appointment_helpers import rule as _rule

    await _put_weekly(
        client,
        other_admin_headers,
        other_employee["id"],
        [_rule(w, "09:00", "18:00") for w in range(7)],
    )
    other_appointment = (
        await _book(
            client,
            other_admin_headers,
            customer_id=other_customer["id"],
            service_id=other_service["id"],
            employee_id=other_employee["id"],
            starts_at=local_msk(target, 10, 0),
        )
    ).json()
    emp1_cross_client, emp1_cross_headers = await login_employee(
        email="emp1@balance-crm.ru", password="employee12345"
    )
    try:
        cross = await _pay(
            emp1_cross_client, emp1_cross_headers, other_appointment["id"], 1000, method="CASH"
        )
        assert cross.status_code == 404, cross.text
    finally:
        await emp1_cross_client.aclose()

    row = (
        await client.get(
            "/api/v1/payments",
            headers=other_admin_headers,
            params={"customer_id": other_customer["id"]},
        )
    ).json()
    assert row["total"] == 0


async def test_payments_list_filters_pagination_and_timezone(client, tenant_factory):
    tenant = await tenant_factory()
    headers, employee, service, customer_one, target = await _setup_base(client, tenant)
    customer_two = await _create_customer(
        client,
        headers,
        last_name="Второй",
        first_name="Пётр",
        email="second@example.com",
        phone="+7 903 000-00-02",
    )
    appointment_one = (
        await _book(
            client,
            headers,
            customer_id=customer_one["id"],
            service_id=service["id"],
            employee_id=employee["id"],
            starts_at=local_msk(target, 10, 0),
        )
    ).json()
    appointment_two = (
        await _book(
            client,
            headers,
            customer_id=customer_two["id"],
            service_id=service["id"],
            employee_id=employee["id"],
            starts_at=local_msk(target, 12, 0),
        )
    ).json()

    # Local Moscow dates: p1 Jan 10 23:30, p2 Jan 11 00:30, p3 Jan 12 15:00.
    p1 = (
        await _pay(
            client,
            headers,
            appointment_one["id"],
            100000,
            method="CASH",
            paid_at="2026-01-10T23:30:00+03:00",
        )
    ).json()["payment"]
    p2 = (
        await _pay(
            client,
            headers,
            appointment_one["id"],
            50000,
            method="CARD",
            paid_at="2026-01-10T21:30:00Z",
        )
    ).json()["payment"]
    p3 = (
        await _pay(
            client,
            headers,
            appointment_two["id"],
            200000,
            method="TRANSFER",
            paid_at="2026-01-12T12:00:00Z",
        )
    ).json()["payment"]
    refund = (await _refund(client, headers, p3["id"], 50000, method="CARD")).json()["payment"]

    async def ids(**params) -> list[str]:
        response = await client.get("/api/v1/payments", headers=headers, params=params)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["total"] == len(body["items"])
        return [item["id"] for item in body["items"]]

    assert await ids(date_from="2026-01-10", date_to="2026-01-10") == [p1["id"]]
    assert await ids(date_from="2026-01-11", date_to="2026-01-11") == [p2["id"]]
    assert await ids(date_from="2026-01-10", date_to="2026-01-12") == [p3["id"], p2["id"], p1["id"]]
    assert set(await ids(customer_id=customer_two["id"])) == {refund["id"], p3["id"]}
    assert await ids(customer_id=customer_two["id"], kind="REFUND") == [refund["id"]]
    assert await ids(kind="RECEIVED", method="CARD") == [p2["id"]]
    assert await ids(kind=["RECEIVED", "REFUND"], method=["CASH", "CARD"]) == [
        refund["id"],
        p2["id"],
        p1["id"],
    ]
    assert await ids(appointment_id=appointment_one["id"]) == [p2["id"], p1["id"]]

    page_one = await client.get("/api/v1/payments", headers=headers, params={"page": 1, "page_size": 2})
    page_two = await client.get("/api/v1/payments", headers=headers, params={"page": 2, "page_size": 2})
    assert page_one.json()["total"] == 4 and page_two.json()["total"] == 4
    assert len(page_one.json()["items"]) == 2 and len(page_two.json()["items"]) == 2
    assert [item["id"] for item in page_one.json()["items"]] == [refund["id"], p3["id"]]
    assert [item["id"] for item in page_two.json()["items"]] == [p2["id"], p1["id"]]

    # Refund belongs to today's local date.
    today = moscow_today().isoformat()
    assert await ids(date_from=today, date_to=today) == [refund["id"]]

    for params in (
        {"date_from": "2026-01-12", "date_to": "2026-01-10"},
        {"date_from": "2025-01-01", "date_to": "2026-01-12"},
        {"kind": "UNKNOWN"},
        {"method": "CRYPTO"},
        {"page": 0},
        {"page_size": 101},
    ):
        response = await client.get("/api/v1/payments", headers=headers, params=params)
        assert response.status_code == 422, (params, response.text)
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_update_appointment_guard_uses_real_payments(client, tenant_factory):
    tenant = await tenant_factory()
    headers, employee, service, customer, target = await _setup_base(client, tenant)
    service_two = await _create_service(
        client,
        headers,
        name="Короткий массаж",
        price_minor=250000,
        duration_minutes=30,
        buffer_before_minutes=0,
        buffer_after_minutes=0,
    )
    await _bind(client, headers, employee["id"], [service["id"], service_two["id"]])
    created = (
        await _book(
            client,
            headers,
            customer_id=customer["id"],
            service_id=service["id"],
            employee_id=employee["id"],
            starts_at=local_msk(target, 10, 0),
        )
    ).json()
    appointment_id = created["id"]
    url = f"/api/v1/appointments/{appointment_id}"

    paid = await _pay(client, headers, appointment_id, 300000, method="CARD")
    assert paid.status_code == 201, paid.text
    assert paid.json()["payment_summary"]["payment_status"] == "PARTIALLY_PAID"

    # New total 150000 is below net paid 300000 -> conflict.
    blocked = await client.patch(url, headers=headers, json={"discount": {"type": "FIXED", "value": 200000}})
    assert blocked.status_code == 409, blocked.text
    error = blocked.json()["error"]
    assert error["code"] == "APPOINTMENT_HAS_PAYMENTS"
    assert error["details"] == {"net_paid_minor": 300000, "total_due_minor": 150000}
    unchanged = (await client.get(url, headers=headers)).json()
    assert unchanged["total_due_minor"] == 350000
    assert unchanged["payment_summary"]["payment_status"] == "PARTIALLY_PAID"
    assert [event["type"] for event in (await client.get(f"{url}/events", headers=headers)).json()] == [
        "CREATED",
        "PAYMENT_RECORDED",
    ]

    # New total equal to net paid is allowed and derived status becomes PAID.
    boundary = await client.patch(url, headers=headers, json={"discount": {"type": "FIXED", "value": 50000}})
    assert boundary.status_code == 200, boundary.text
    boundary_body = boundary.json()
    assert boundary_body["total_due_minor"] == 300000
    assert boundary_body["payment_summary"] == {
        "total_due_minor": 300000,
        "paid_minor": 300000,
        "refunded_minor": 0,
        "balance_minor": 0,
        "payment_status": "PAID",
    }

    # After a partial refund net paid is 200000: total 100000 is rejected, 250000 allowed.
    refund = await _refund(client, headers, paid.json()["payment"]["id"], 100000)
    assert refund.status_code == 201, refund.text
    assert refund.json()["payment_summary"] == {
        "total_due_minor": 300000,
        "paid_minor": 300000,
        "refunded_minor": 100000,
        "balance_minor": 100000,
        "payment_status": "PARTIALLY_PAID",
    }
    rejected = await client.patch(url, headers=headers, json={"discount": {"type": "FIXED", "value": 250000}})
    assert rejected.status_code == 409, rejected.text
    assert rejected.json()["error"]["details"] == {"net_paid_minor": 200000, "total_due_minor": 100000}
    switched = await client.patch(
        url, headers=headers, json={"discount": None, "service_id": service_two["id"]}
    )
    assert switched.status_code == 200, switched.text
    switched_body = switched.json()
    assert switched_body["service_name"] == "Короткий массаж"
    assert switched_body["total_due_minor"] == 250000
    assert switched_body["payment_summary"] == {
        "total_due_minor": 250000,
        "paid_minor": 300000,
        "refunded_minor": 100000,
        "balance_minor": 50000,
        "payment_status": "PARTIALLY_PAID",
    }
    assert parse_dt(switched_body["ends_at"]) == local_msk(target, 10, 30)

    # Payment can now fill the remaining 50000, and the status is derived from real rows.
    rest = await _pay(client, headers, appointment_id, 50000, method="CASH")
    assert rest.status_code == 201, rest.text
    assert rest.json()["payment_summary"]["payment_status"] == "PAID"
    assert rest.json()["payment_summary"]["balance_minor"] == 0

    # Unrelated note-only update keeps the same summary.
    note = await client.patch(url, headers=headers, json={"internal_note": "Заметка"})
    assert note.status_code == 200
    assert note.json()["payment_summary"] == rest.json()["payment_summary"]


async def test_payments_require_authentication_and_employee_own_schedule(client, tenant_factory):
    tenant = await tenant_factory()
    anonymous = await client.get("/api/v1/payments")
    assert anonymous.status_code == 401
    appointment_id = str(uuid.uuid4())
    anonymous_pay = await client.post(
        f"/api/v1/appointments/{appointment_id}/payments",
        json={"amount_minor": 1000, "method": "CASH"},
    )
    assert anonymous_pay.status_code == 401
    anonymous_refund = await client.post(
        f"/api/v1/payments/{uuid.uuid4()}/refund", json={"amount_minor": 1000}
    )
    assert anonymous_refund.status_code == 401

    headers, employee, service, customer, target = await _setup_base(client, tenant)
    created = (
        await _book(
            client,
            headers,
            customer_id=customer["id"],
            service_id=service["id"],
            employee_id=employee["id"],
            starts_at=local_msk(target, 10, 0),
        )
    ).json()
    # Invalid UUID in path -> 422 from FastAPI validation.
    bad = await client.post(
        "/api/v1/appointments/not-a-uuid/payments",
        headers=headers,
        json={"amount_minor": 1000, "method": "CASH"},
    )
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "VALIDATION_ERROR"
    # Valid booking still visible with empty summary (sanity check after failed calls).
    detail = (await client.get(f"/api/v1/appointments/{created['id']}", headers=headers)).json()
    assert detail["payment_summary"]["payment_status"] == "UNPAID"
