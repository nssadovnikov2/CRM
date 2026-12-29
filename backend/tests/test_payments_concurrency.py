import asyncio

from sqlalchemy import func, select

from app.core.db import SessionLocal
from app.modules.audit.models import AuditLog
from app.modules.payments.models import Payment
from tests.appointment_helpers import book, local_msk, setup_base
from tests.helpers import audit_actions, new_client

RequestSpec = tuple[str, str, dict, dict]


async def _send_concurrently(specs: list[RequestSpec]):
    async def send(spec: RequestSpec):
        method, path, headers, payload = spec
        concurrent_client = new_client()
        try:
            return await concurrent_client.request(method, path, headers=headers, json=payload)
        finally:
            await concurrent_client.aclose()

    return await asyncio.gather(*(send(spec) for spec in specs))


async def _book_partially_discounted(client, headers, *, employee, service, customer, target) -> dict:
    response = await book(
        client,
        headers,
        customer_id=customer["id"],
        service_id=service["id"],
        employee_id=employee["id"],
        starts_at=local_msk(target, 10, 0),
        discount={"type": "FIXED", "value": 250000},
    )
    assert response.status_code == 201, response.text
    created = response.json()
    assert created["total_due_minor"] == 100000
    return created


async def _payment_row_count() -> int:
    async with SessionLocal() as session:
        return int(await session.scalar(select(func.count()).select_from(Payment)) or 0)


async def test_concurrent_payments_never_exceed_balance(client, tenant_factory):
    tenant = await tenant_factory()
    headers, employee, service, customer, target = await setup_base(client, tenant)
    appointment = await _book_partially_discounted(
        client, headers, employee=employee, service=service, customer=customer, target=target
    )
    appointment_id = appointment["id"]
    payload = {"amount_minor": 50000, "method": "CARD"}
    specs: list[RequestSpec] = [
        ("POST", f"/api/v1/appointments/{appointment_id}/payments", headers, payload)
    ] * 4

    responses = await _send_concurrently(specs)
    statuses = sorted(response.status_code for response in responses)
    assert statuses == [201, 201, 409, 409], [response.text for response in responses]

    successes = [response for response in responses if response.status_code == 201]
    conflicts = [response for response in responses if response.status_code == 409]
    for conflict in conflicts:
        error = conflict.json()["error"]
        assert error["code"] == "PAYMENT_EXCEEDS_BALANCE"
        assert error["details"]["amount_minor"] == 50000
        assert error["details"]["balance_minor"] in (0, 50000)

    assert await _payment_row_count() == 2
    detail = (await client.get(f"/api/v1/appointments/{appointment_id}", headers=headers)).json()
    assert detail["payment_summary"] == {
        "total_due_minor": 100000,
        "paid_minor": 100000,
        "refunded_minor": 0,
        "balance_minor": 0,
        "payment_status": "PAID",
    }
    assert {success.json()["payment"]["id"] for success in successes} == {
        item["id"] for item in (await client.get("/api/v1/payments", headers=headers)).json()["items"]
    }
    events = (await client.get(f"/api/v1/appointments/{appointment_id}/events", headers=headers)).json()
    assert [event["type"] for event in events] == ["CREATED", "PAYMENT_RECORDED", "PAYMENT_RECORDED"]
    assert sorted(event["changes"]["amount_minor"] for event in events[1:]) == [50000, 50000]
    assert (await audit_actions(tenant.id)).count("PAYMENT_RECORDED") == 2
    async with SessionLocal() as session:
        audits = int(
            await session.scalar(
                select(func.count())
                .select_from(AuditLog)
                .where(AuditLog.tenant_id == tenant.id, AuditLog.action == "PAYMENT_RECORDED")
            )
            or 0
        )
    assert audits == 2


async def test_concurrent_refunds_respect_net_paid(client, tenant_factory):
    tenant = await tenant_factory()
    headers, employee, service, customer, target = await setup_base(client, tenant)
    appointment = await _book_partially_discounted(
        client, headers, employee=employee, service=service, customer=customer, target=target
    )
    appointment_id = appointment["id"]
    paid = await client.post(
        f"/api/v1/appointments/{appointment_id}/payments",
        headers=headers,
        json={"amount_minor": 100000, "method": "CASH"},
    )
    assert paid.status_code == 201, paid.text
    payment_id = paid.json()["payment"]["id"]

    # 3 x 40000 against net paid 100000: only two refunds fit (net paid 20000 left).
    refund_payload = {"amount_minor": 40000}
    specs: list[RequestSpec] = [
        ("POST", f"/api/v1/payments/{payment_id}/refund", headers, refund_payload)
    ] * 3
    responses = await _send_concurrently(specs)
    statuses = sorted(response.status_code for response in responses)
    assert statuses == [201, 201, 409], [response.text for response in responses]
    conflict = next(response for response in responses if response.status_code == 409)
    error = conflict.json()["error"]
    assert error["code"] == "REFUND_EXCEEDS_PAID"
    assert error["details"] == {"net_paid_minor": 20000, "amount_minor": 40000}

    detail = (await client.get(f"/api/v1/appointments/{appointment_id}", headers=headers)).json()
    assert detail["payment_summary"] == {
        "total_due_minor": 100000,
        "paid_minor": 100000,
        "refunded_minor": 80000,
        "balance_minor": 80000,
        "payment_status": "PARTIALLY_PAID",
    }
    assert await _payment_row_count() == 3
    events = (await client.get(f"/api/v1/appointments/{appointment_id}/events", headers=headers)).json()
    assert [event["type"] for event in events] == [
        "CREATED",
        "PAYMENT_RECORDED",
        "REFUND_RECORDED",
        "REFUND_RECORDED",
    ]
    assert (await audit_actions(tenant.id)).count("REFUND_RECORDED") == 2


async def test_concurrent_refunds_single_winner_when_amounts_do_not_fit(client, tenant_factory):
    tenant = await tenant_factory()
    headers, employee, service, customer, target = await setup_base(client, tenant)
    appointment = await _book_partially_discounted(
        client, headers, employee=employee, service=service, customer=customer, target=target
    )
    appointment_id = appointment["id"]
    paid = await client.post(
        f"/api/v1/appointments/{appointment_id}/payments",
        headers=headers,
        json={"amount_minor": 100000, "method": "CARD"},
    )
    assert paid.status_code == 201, paid.text
    payment_id = paid.json()["payment"]["id"]

    # 3 x 60000 against net paid 100000: only one refund fits, the other two see 40000 left.
    refund_payload = {"amount_minor": 60000}
    specs: list[RequestSpec] = [
        ("POST", f"/api/v1/payments/{payment_id}/refund", headers, refund_payload)
    ] * 3
    responses = await _send_concurrently(specs)
    statuses = sorted(response.status_code for response in responses)
    assert statuses == [201, 409, 409], [response.text for response in responses]
    conflicts = [response for response in responses if response.status_code == 409]
    for conflict in conflicts:
        error = conflict.json()["error"]
        assert error["code"] == "REFUND_EXCEEDS_PAID"
        assert error["details"] == {"net_paid_minor": 40000, "amount_minor": 60000}

    detail = (await client.get(f"/api/v1/appointments/{appointment_id}", headers=headers)).json()
    assert detail["payment_summary"] == {
        "total_due_minor": 100000,
        "paid_minor": 100000,
        "refunded_minor": 60000,
        "balance_minor": 60000,
        "payment_status": "PARTIALLY_PAID",
    }
    assert await _payment_row_count() == 2
    events = (await client.get(f"/api/v1/appointments/{appointment_id}/events", headers=headers)).json()
    assert [event["type"] for event in events] == ["CREATED", "PAYMENT_RECORDED", "REFUND_RECORDED"]
    assert (await audit_actions(tenant.id)).count("REFUND_RECORDED") == 1
