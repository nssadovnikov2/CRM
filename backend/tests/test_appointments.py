import uuid
from datetime import UTC, date, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.db import SessionLocal
from app.modules.appointments import service as appointment_service
from app.modules.appointments.models import Appointment, AppointmentEvent
from app.modules.appointments.payments_port import PaymentTotals, load_payment_totals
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
    iso_local,
    iso_z,
    local_msk,
    moscow_today,
    parse_dt,
)
from tests.appointment_helpers import (
    put_weekly as _put_weekly,
)
from tests.appointment_helpers import (
    rule as _rule,
)
from tests.appointment_helpers import (
    setup_base as _setup_base,
)
from tests.appointment_helpers import (
    slot_starts as _slot_starts,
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


async def test_create_appointment_snapshot_pricing_events_and_list(client, tenant_factory):
    tenant = await tenant_factory()
    headers, employee, service, customer, target = await _setup_base(client, tenant)
    starts = local_msk(target, 10, 0)

    response = await _book(
        client,
        headers,
        customer_id=customer["id"],
        service_id=service["id"],
        employee_id=employee["id"],
        starts_at=starts,
        discount={"type": "PERCENT", "value": 10},
        client_comment="  Просьба о тишине  ",
        internal_note="  Новый клиент  ",
    )
    assert response.status_code == 201, response.text
    body = response.json()
    appointment_id = body["id"]

    assert body["status"] == "BOOKED"
    assert parse_dt(body["starts_at"]) == starts
    assert parse_dt(body["ends_at"]) == starts + timedelta(minutes=60)
    assert parse_dt(body["blocked_start_at"]) == starts - timedelta(minutes=10)
    assert parse_dt(body["blocked_end_at"]) == starts + timedelta(minutes=75)
    assert body["service_name"] == "Лечебный массаж"
    assert body["duration_minutes"] == 60
    assert body["buffer_before_minutes"] == 10
    assert body["buffer_after_minutes"] == 15
    assert body["base_price_minor"] == 350000
    assert body["currency"] == "RUB"
    assert body["discount_type"] == "PERCENT"
    assert body["discount_value"] == 10
    assert body["discount_amount_minor"] == 35000
    assert body["total_due_minor"] == 315000
    assert body["client_comment"] == "Просьба о тишине"
    assert body["internal_note"] == "Новый клиент"
    assert body["cancellation_reason"] is None
    assert body["cancelled_at"] is None
    assert body["cancelled_by_user_id"] is None
    assert body["created_by_user_id"] == str(tenant.admin_id)
    assert body["updated_by_user_id"] == str(tenant.admin_id)
    assert body["customer_id"] == customer["id"]
    assert body["employee_id"] == employee["id"]
    assert body["service_id"] == service["id"]
    assert body["customer"] == {
        "id": customer["id"],
        "last_name": customer["last_name"],
        "first_name": customer["first_name"],
        "middle_name": customer["middle_name"],
        "phone": customer["phone"],
        "email": customer["email"],
    }
    assert body["employee"] == {
        "id": employee["id"],
        "last_name": employee["last_name"],
        "first_name": employee["first_name"],
        "middle_name": employee["middle_name"],
        "color": employee["color"],
    }
    assert body["payment_summary"] == {
        "total_due_minor": 315000,
        "paid_minor": 0,
        "refunded_minor": 0,
        "balance_minor": 315000,
        "payment_status": "UNPAID",
    }
    assert body["allowed_actions"] == ["CONFIRM", "CANCEL", "EDIT"]
    assert parse_dt(body["created_at"]) is not None
    assert parse_dt(body["updated_at"]) is not None

    # Event history: a single CREATED event written in the same transaction.
    events_response = await client.get(f"/api/v1/appointments/{appointment_id}/events", headers=headers)
    assert events_response.status_code == 200, events_response.text
    events = events_response.json()
    assert len(events) == 1
    created_event = events[0]
    assert created_event["appointment_id"] == appointment_id
    assert created_event["type"] == "CREATED"
    assert created_event["from_status"] is None
    assert created_event["to_status"] == "BOOKED"
    assert created_event["actor_user_id"] == str(tenant.admin_id)
    assert created_event["actor_full_name"] == "Администратор"
    assert created_event["comment"] is None
    changes = created_event["changes"]
    assert changes["status"] == "BOOKED"
    assert changes["customer_id"] == customer["id"]
    assert changes["employee_id"] == employee["id"]
    assert changes["service_id"] == service["id"]
    assert changes["service_name"] == "Лечебный массаж"
    assert parse_dt(changes["starts_at"]) == starts
    assert parse_dt(changes["ends_at"]) == starts + timedelta(minutes=60)
    assert changes["base_price_minor"] == 350000
    assert changes["discount_type"] == "PERCENT"
    assert changes["discount_value"] == 10
    assert changes["discount_amount_minor"] == 35000
    assert changes["total_due_minor"] == 315000

    entries = await audit_entries(tenant.id)
    created_audits = [(action, entity_id) for action, entity_id in entries if action == "APPOINTMENT_CREATED"]
    assert created_audits == [("APPOINTMENT_CREATED", uuid.UUID(appointment_id))]

    async with SessionLocal() as session:
        stored = await session.scalar(select(Appointment).where(Appointment.id == uuid.UUID(appointment_id)))
        assert stored is not None
        assert stored.status == "BOOKED"
        assert stored.starts_at == starts
        stored_events = (
            (
                await session.execute(
                    select(AppointmentEvent).where(AppointmentEvent.appointment_id == stored.id)
                )
            )
            .scalars()
            .all()
        )
        assert [event.type for event in stored_events] == ["CREATED"]

    detail = await client.get(f"/api/v1/appointments/{appointment_id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json() == body

    # The booked slot and its buffers disappear from availability.
    slot_starts = await _slot_starts(
        client, headers, service_id=service["id"], employee_id=employee["id"], day=target
    )
    assert slot_starts == [local_msk(target, 11, 30) + timedelta(minutes=15 * i) for i in range(22)]

    # More appointments: different days, UTC input offset, different customers.
    day2 = target + timedelta(days=1)
    day3 = target + timedelta(days=2)
    day4 = target + timedelta(days=3)
    second_start = local_msk(day2, 11, 0)
    # Same instant expressed in UTC must be normalized.
    second = await _book(
        client,
        headers,
        customer_id=customer["id"],
        service_id=service["id"],
        employee_id=employee["id"],
        starts_at=second_start.astimezone(UTC).isoformat(),
    )
    assert second.status_code == 201, second.text
    second_body = second.json()
    assert parse_dt(second_body["starts_at"]) == second_start
    assert second_body["discount_type"] == "NONE"
    assert second_body["discount_value"] == 0
    assert second_body["discount_amount_minor"] == 0
    assert second_body["total_due_minor"] == 350000
    assert second_body["payment_summary"]["payment_status"] == "UNPAID"
    assert second_body["payment_summary"]["balance_minor"] == 350000

    third = await _book(
        client,
        headers,
        customer_id=customer["id"],
        service_id=service["id"],
        employee_id=employee["id"],
        starts_at=local_msk(day3, 12, 0),
        discount={"type": "FIXED", "value": 50000},
    )
    assert third.status_code == 201, third.text
    third_body = third.json()
    assert third_body["discount_type"] == "FIXED"
    assert third_body["discount_value"] == 50000
    assert third_body["discount_amount_minor"] == 50000
    assert third_body["total_due_minor"] == 300000

    other_customer = await _create_customer(
        client,
        headers,
        last_name="Петров",
        first_name="Пётр",
        middle_name=None,
        phone="+7 916 111-22-33",
        email="petrov@example.com",
    )
    fourth = await _book(
        client,
        headers,
        customer_id=other_customer["id"],
        service_id=service["id"],
        employee_id=employee["id"],
        starts_at=local_msk(day4, 14, 0),
    )
    assert fourth.status_code == 201, fourth.text

    async def list_appointments(**params):
        response = await client.get("/api/v1/appointments", headers=headers, params=params)
        return response

    listed = await list_appointments()
    assert listed.status_code == 200, listed.text
    listed_body = listed.json()
    assert listed_body["total"] == 4
    assert listed_body["page"] == 1
    assert listed_body["page_size"] == 20
    assert [item["id"] for item in listed_body["items"]] == [
        appointment_id,
        second_body["id"],
        third_body["id"],
        fourth.json()["id"],
    ]
    assert all("payment_summary" in item for item in listed_body["items"])
    assert listed_body["items"][1]["payment_summary"] == {
        "total_due_minor": 350000,
        "paid_minor": 0,
        "refunded_minor": 0,
        "balance_minor": 350000,
        "payment_status": "UNPAID",
    }

    descending = await list_appointments(sort="-starts_at")
    assert [item["id"] for item in descending.json()["items"]] == [
        fourth.json()["id"],
        third_body["id"],
        second_body["id"],
        appointment_id,
    ]

    page_one = await list_appointments(page_size=2, page=1)
    assert page_one.json()["total"] == 4
    assert [item["id"] for item in page_one.json()["items"]] == [appointment_id, second_body["id"]]
    page_two = await list_appointments(page_size=2, page=2)
    assert [item["id"] for item in page_two.json()["items"]] == [third_body["id"], fourth.json()["id"]]
    page_three = await list_appointments(page_size=2, page=3)
    assert page_three.json()["items"] == []
    assert page_three.json()["total"] == 4

    # Local date filters: date_from/date_to are inclusive local dates in tenant tz.
    assert (await list_appointments(date_from=target.isoformat(), date_to=target.isoformat())).json()[
        "total"
    ] == 1
    day2_to_day3 = await list_appointments(date_from=day2.isoformat(), date_to=day3.isoformat())
    assert [item["id"] for item in day2_to_day3.json()["items"]] == [second_body["id"], third_body["id"]]
    assert (await list_appointments(date_from=day4.isoformat())).json()["total"] == 1
    assert (await list_appointments(date_to=target.isoformat())).json()["total"] == 1

    assert (await list_appointments(employee_id=employee["id"])).json()["total"] == 4
    assert (await list_appointments(employee_id=str(uuid.uuid4()))).json()["total"] == 0
    assert (await list_appointments(customer_id=customer["id"])).json()["total"] == 3
    assert (await list_appointments(customer_id=other_customer["id"])).json()["total"] == 1
    assert (await list_appointments(customer_id=str(uuid.uuid4()))).json()["total"] == 0
    assert (await list_appointments(service_id=service["id"])).json()["total"] == 4
    assert (await list_appointments(service_id=str(uuid.uuid4()))).json()["total"] == 0

    assert (await list_appointments(status="BOOKED")).json()["total"] == 4
    assert (await list_appointments(status="CONFIRMED")).json()["total"] == 0
    multi_status = await client.get(
        "/api/v1/appointments", headers=headers, params=[("status", "BOOKED"), ("status", "CONFIRMED")]
    )
    assert multi_status.json()["total"] == 4

    assert (await list_appointments(q="Клиентов")).json()["total"] == 3
    assert (await list_appointments(q="петрович")).json()["total"] == 3
    assert (await list_appointments(q="903")).json()["total"] == 3
    assert (await list_appointments(q="Петров")).json()["total"] == 4
    assert (await list_appointments(q="Пётр")).json()["total"] == 1
    assert (await list_appointments(q="916")).json()["total"] == 1
    assert (await list_appointments(q="нет-такого")).json()["total"] == 0
    assert (await list_appointments(q="   ")).json()["total"] == 4

    for params in (
        {"status": "UNKNOWN"},
        {"sort": "created_at"},
        {"page": 0},
        {"page_size": 101},
        {"date_from": "not-a-date"},
    ):
        bad = await list_appointments(**params)
        assert bad.status_code == 422, params
        assert bad.json()["error"]["code"] == "VALIDATION_ERROR"

    reversed_range = await list_appointments(date_from=day3.isoformat(), date_to=day2.isoformat())
    assert reversed_range.status_code == 422
    assert reversed_range.json()["error"]["details"]["fields"][0]["path"] == "date_from"
    too_long = await list_appointments(
        date_from=moscow_today().isoformat(), date_to=(moscow_today() + timedelta(days=366)).isoformat()
    )
    assert too_long.status_code == 422
    assert too_long.json()["error"]["details"]["fields"][0]["path"] == "date_to"


async def test_create_appointment_validation_and_pricing_errors(client, tenant_factory):
    tenant = await tenant_factory()
    headers, employee, service, customer, target = await _setup_base(client, tenant)
    starts = local_msk(target, 10, 0)

    async def book(**overrides):
        payload: dict = {
            "customer_id": customer["id"],
            "service_id": service["id"],
            "employee_id": employee["id"],
            "starts_at": iso_local(starts),
        }
        payload.update(overrides)
        return await client.post("/api/v1/appointments", headers=headers, json=payload)

    # Mass assignment and extra fields are rejected by the DTO.
    for key, value in (
        ("tenant_id", str(uuid.uuid4())),
        ("total_due_minor", 0),
        ("base_price_minor", 1),
        ("discount_amount_minor", 0),
        ("status", "CONFIRMED"),
        ("ends_at", iso_local(starts + timedelta(minutes=30))),
        ("blocked_start_at", iso_local(starts)),
        ("created_by_user_id", str(uuid.uuid4())),
    ):
        response = await book(**{key: value})
        assert response.status_code == 422, key
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"

    # Missing fields and wrong payloads.
    for payload in (
        {},
        {"customer_id": customer["id"], "service_id": service["id"], "employee_id": employee["id"]},
    ):
        direct = await client.post("/api/v1/appointments", headers=headers, json=payload)
        assert direct.status_code == 422, payload
        assert direct.json()["error"]["code"] == "VALIDATION_ERROR"

    # Naive datetimes and wrong types.
    for payload in (
        {"starts_at": starts.replace(tzinfo=None).isoformat()},
        {"starts_at": "2026-13-40T10:00:00+03:00"},
        {"starts_at": 12345},
        {"client_comment": "x" * 2001},
        {"internal_note": "x" * 5001},
    ):
        response = await book(**payload)
        assert response.status_code == 422, payload

    # Unknown entities -> 404.
    for key in ("customer_id", "service_id", "employee_id"):
        response = await book(**{key: str(uuid.uuid4())})
        assert response.status_code == 404, key
        assert response.json()["error"]["code"] == "NOT_FOUND"

    # Not a bookable slot: outside the step grid, outside the working interval, buffers do not fit.
    for invalid_start in (
        local_msk(target, 10, 5),
        local_msk(target, 9, 0),
        local_msk(target, 8, 45),
        local_msk(target, 17, 0),
        local_msk(target, 17, 45),
        local_msk(target, 23, 0),
    ):
        response = await book(starts_at=iso_local(invalid_start))
        assert response.status_code == 422, invalid_start
        error = response.json()["error"]
        assert error["code"] == "VALIDATION_ERROR"
        assert error["details"]["fields"][0]["path"] == "starts_at"

    # A day off override closes the day.
    override_url = f"/api/v1/employees/{employee['id']}/schedule/overrides/{target.isoformat()}"
    day_off = await client.put(override_url, headers=headers, json={"kind": "DAY_OFF"})
    assert day_off.status_code == 200, day_off.text
    on_day_off = await book()
    assert on_day_off.status_code == 422
    assert on_day_off.json()["error"]["details"]["fields"][0]["path"] == "starts_at"
    assert (await client.delete(override_url, headers=headers)).status_code == 204
    assert (await book()).status_code == 201
    rebooked = (await client.get("/api/v1/appointments", headers=headers)).json()["items"][0]
    canceled = await client.post(f"/api/v1/appointments/{rebooked['id']}/cancel", headers=headers)
    assert canceled.status_code == 200, canceled.text

    # Out of the advance booking window.
    limit = await client.patch("/api/v1/tenant", headers=headers, json={"max_advance_days": 5})
    assert limit.status_code == 200, limit.text
    beyond = await book()
    assert beyond.status_code == 422
    assert beyond.json()["error"]["details"]["fields"][0]["path"] == "starts_at"

    # Lead time.
    lead = await client.patch("/api/v1/tenant", headers=headers, json={"min_lead_minutes": 10080})
    assert lead.status_code == 200, lead.text
    near = await book(starts_at=iso_local(local_msk(moscow_today() + timedelta(days=3), 10, 0)))
    assert near.status_code == 422
    assert near.json()["error"]["details"]["fields"][0]["path"] == "starts_at"
    reset = await client.patch(
        "/api/v1/tenant", headers=headers, json={"max_advance_days": 90, "min_lead_minutes": 0}
    )
    assert reset.status_code == 200, reset.text

    # Inactive employee / inactive service / unbound service.
    await client.patch(f"/api/v1/employees/{employee['id']}", headers=headers, json={"status": "INACTIVE"})
    inactive_employee = await book()
    assert inactive_employee.status_code == 422
    assert inactive_employee.json()["error"]["code"] == "SERVICE_NOT_AVAILABLE_FOR_EMPLOYEE"
    assert inactive_employee.json()["error"]["details"] == {
        "service_id": service["id"],
        "employee_id": employee["id"],
    }
    await client.patch(f"/api/v1/employees/{employee['id']}", headers=headers, json={"status": "ACTIVE"})

    await client.patch(f"/api/v1/services/{service['id']}", headers=headers, json={"is_active": False})
    inactive_service = await book()
    assert inactive_service.status_code == 422
    assert inactive_service.json()["error"]["code"] == "SERVICE_NOT_AVAILABLE_FOR_EMPLOYEE"
    await client.patch(f"/api/v1/services/{service['id']}", headers=headers, json={"is_active": True})

    unbound_service = await _create_service(client, headers, name="Спортивный массаж", price_minor=400000)
    unbound = await book(service_id=unbound_service["id"])
    assert unbound.status_code == 422
    assert unbound.json()["error"]["code"] == "SERVICE_NOT_AVAILABLE_FOR_EMPLOYEE"
    assert unbound.json()["error"]["details"] == {
        "service_id": unbound_service["id"],
        "employee_id": employee["id"],
    }

    # Discount payload validation.
    for discount in (
        {"type": "NONE", "value": 10},
        {"type": "PERCENT", "value": 101},
        {"type": "PERCENT", "value": -1},
        {"type": "FIXED", "value": -5},
        {"type": "FIXED", "value": 350001},
        {"type": "BOGUS", "value": 0},
        {"type": "PERCENT", "value": 10, "amount_minor": 1},
        {"type": "PERCENT", "value": "ten"},
    ):
        response = await book(discount=discount)
        assert response.status_code == 422, discount
        error = response.json()["error"]
        assert error["code"] == "VALIDATION_ERROR"
    fixed_too_big = await book(discount={"type": "FIXED", "value": 350001})
    assert fixed_too_big.json()["error"]["details"]["fields"][0]["path"] == "discount.value"

    # None of the failed requests created an appointment or audit record.
    assert (await client.get("/api/v1/appointments", headers=headers)).json()["total"] == 1
    assert (await audit_actions(tenant.id)).count("APPOINTMENT_CREATED") == 1

    # FIXED equal to the price yields a free appointment.
    free = await book(discount={"type": "FIXED", "value": 350000})
    assert free.status_code == 201, free.text
    assert free.json()["total_due_minor"] == 0
    assert free.json()["discount_amount_minor"] == 350000
    assert free.json()["payment_summary"] == {
        "total_due_minor": 0,
        "paid_minor": 0,
        "refunded_minor": 0,
        "balance_minor": 0,
        "payment_status": "NOT_REQUIRED",
    }

    # Rounding down for PERCENT and 100% discount on another service.
    odd_service = await _create_service(
        client,
        headers,
        name="Точечный массаж",
        price_minor=333333,
        duration_minutes=30,
        buffer_before_minutes=0,
        buffer_after_minutes=0,
    )
    await _bind(client, headers, employee["id"], [service["id"], odd_service["id"]])
    day2 = target + timedelta(days=1)
    day3 = target + timedelta(days=2)
    rounded = await _book(
        client,
        headers,
        customer_id=customer["id"],
        service_id=odd_service["id"],
        employee_id=employee["id"],
        starts_at=local_msk(day2, 10, 0),
        discount={"type": "PERCENT", "value": 7},
    )
    assert rounded.status_code == 201, rounded.text
    assert rounded.json()["discount_amount_minor"] == 23333
    assert rounded.json()["total_due_minor"] == 310000
    assert rounded.json()["payment_summary"]["payment_status"] == "UNPAID"

    full = await _book(
        client,
        headers,
        customer_id=customer["id"],
        service_id=odd_service["id"],
        employee_id=employee["id"],
        starts_at=local_msk(day3, 10, 0),
        discount={"type": "PERCENT", "value": 100},
    )
    assert full.status_code == 201, full.text
    assert full.json()["discount_amount_minor"] == 333333
    assert full.json()["total_due_minor"] == 0
    assert full.json()["payment_summary"]["payment_status"] == "NOT_REQUIRED"

    explicit_none = await _book(
        client,
        headers,
        customer_id=customer["id"],
        service_id=odd_service["id"],
        employee_id=employee["id"],
        starts_at=local_msk(day3, 11, 0),
        discount={"type": "NONE"},
    )
    assert explicit_none.status_code == 201, explicit_none.text
    assert explicit_none.json()["discount_type"] == "NONE"
    assert explicit_none.json()["discount_value"] == 0
    assert explicit_none.json()["total_due_minor"] == 333333

    assert (await audit_actions(tenant.id)).count("APPOINTMENT_CREATED") == 5


async def test_slot_conflicts_buffers_and_adjacent_bookings(client, tenant_factory):
    tenant = await tenant_factory()
    headers, employee, service, customer, target = await _setup_base(client, tenant)

    async def book_at(day: date, hour: int, minute: int = 0, **overrides):
        payload: dict = {
            "customer_id": customer["id"],
            "service_id": service["id"],
            "employee_id": employee["id"],
            "starts_at": iso_local(local_msk(day, hour, minute)),
        }
        payload.update(overrides)
        return await _book(client, headers, **payload)

    first = await book_at(target, 10, 0)
    assert first.status_code == 201, first.text

    async def assert_conflict(response, *, start_hour: int, start_minute: int = 0):
        assert response.status_code == 409, response.text
        error = response.json()["error"]
        assert error["code"] == "APPOINTMENT_SLOT_CONFLICT"
        assert error["details"]["employee_id"] == employee["id"]
        assert parse_dt(error["details"]["starts_at"]) == local_msk(target, start_hour, start_minute)
        expected_end = local_msk(target, start_hour, start_minute) + timedelta(minutes=60)
        assert parse_dt(error["details"]["ends_at"]) == expected_end

    # Same time.
    await assert_conflict(await book_at(target, 10, 0), start_hour=10)
    # Overlaps accounted for buffers: blocked window of the first visit is [09:50, 11:15).
    for hour, minute in ((9, 15), (9, 30), (9, 45), (10, 15), (10, 30), (10, 45), (11, 0), (11, 15)):
        await assert_conflict(await book_at(target, hour, minute), start_hour=hour, start_minute=minute)

    # 11:30 is the first free slot for the same service: its buffer starts at 11:20 >= 11:15.
    later = await book_at(target, 11, 30)
    assert later.status_code == 201, later.text

    # Availability matches: after [09:50, 11:15) and [11:20, 12:45) only 13:00..16:45 remain.
    slots = await _slot_starts(
        client, headers, service_id=service["id"], employee_id=employee["id"], day=target
    )
    assert slots == [local_msk(target, 13, 0) + timedelta(minutes=15 * i) for i in range(16)]

    # Another employee is unaffected at the same time.
    second_employee = await create_employee(client, headers, email="second@balance-crm.ru")
    await _bind(client, headers, second_employee["id"], [service["id"]])
    await _put_weekly(client, headers, second_employee["id"], [_rule(w, "09:00", "18:00") for w in range(7)])
    other_employee = await book_at(target, 10, 0, employee_id=second_employee["id"])
    assert other_employee.status_code == 201, other_employee.text

    # A service without buffers: adjacent slots [10:00, 11:00) and [11:00, 12:00) are both allowed.
    zero_service = await _create_service(
        client,
        headers,
        name="Экспресс-массаж",
        price_minor=150000,
        duration_minutes=60,
        buffer_before_minutes=0,
        buffer_after_minutes=0,
    )
    third_employee = await create_employee(client, headers, email="third@balance-crm.ru")
    await _bind(client, headers, third_employee["id"], [zero_service["id"]])
    await _put_weekly(client, headers, third_employee["id"], [_rule(w, "09:00", "18:00") for w in range(7)])

    async def book_zero(hour: int, minute: int = 0):
        return await _book(
            client,
            headers,
            customer_id=customer["id"],
            service_id=zero_service["id"],
            employee_id=third_employee["id"],
            starts_at=local_msk(target, hour, minute),
        )

    assert (await book_zero(10, 0)).status_code == 201
    assert (await book_zero(11, 0)).status_code == 201
    assert (await book_zero(9, 0)).status_code == 201
    assert (await book_zero(12, 0)).status_code == 201
    for hour, minute in ((9, 45), (10, 30), (10, 45), (11, 30), (12, 30)):
        overlap = await book_zero(hour, minute)
        assert overlap.status_code == 409, (hour, minute)
        assert overlap.json()["error"]["code"] == "APPOINTMENT_SLOT_CONFLICT"

    # Cancelling frees the slot.
    canceled = await client.post(
        f"/api/v1/appointments/{first.json()['id']}/cancel", headers=headers, json={"reason": "Перенос"}
    )
    assert canceled.status_code == 200, canceled.text
    rebooked = await book_at(target, 10, 0)
    assert rebooked.status_code == 201, rebooked.text
    assert rebooked.json()["id"] != first.json()["id"]
    await assert_conflict(await book_at(target, 9, 15), start_hour=9, start_minute=15)

    listed = await client.get("/api/v1/appointments", headers=headers)
    statuses = [item["status"] for item in listed.json()["items"]]
    assert listed.json()["total"] == 8
    assert statuses.count("CANCELLED") == 1
    assert statuses.count("BOOKED") == 7


async def test_lifecycle_confirm_cancel_complete_no_show(client, tenant_factory, monkeypatch):
    tenant = await tenant_factory()
    headers, employee, service, customer, target = await _setup_base(client, tenant)

    async def book_at(hour: int) -> dict:
        response = await _book(
            client,
            headers,
            customer_id=customer["id"],
            service_id=service["id"],
            employee_id=employee["id"],
            starts_at=local_msk(target, hour, 0),
            discount={"type": "PERCENT", "value": 10},
        )
        assert response.status_code == 201, response.text
        return response.json()

    first = await book_at(10)
    second = await book_at(12)
    third = await book_at(14)
    fourth = await book_at(16)
    first_url = f"/api/v1/appointments/{first['id']}"
    second_url = f"/api/v1/appointments/{second['id']}"
    third_url = f"/api/v1/appointments/{third['id']}"
    fourth_url = f"/api/v1/appointments/{fourth['id']}"

    # Complete / no-show before the visit starts are rejected.
    for action, target_status in (("complete", "COMPLETED"), ("no-show", "NO_SHOW")):
        early = await client.post(f"{first_url}/{action}", headers=headers)
        assert early.status_code == 409, early.text
        error = early.json()["error"]
        assert error["code"] == "INVALID_STATUS_TRANSITION"
        assert error["details"] == {
            "from_status": "BOOKED",
            "to_status": target_status,
            "reason": "APPOINTMENT_NOT_STARTED",
        }
    unchanged = (await client.get(first_url, headers=headers)).json()
    assert unchanged["status"] == "BOOKED"
    assert unchanged["allowed_actions"] == ["CONFIRM", "CANCEL", "EDIT"]
    assert [e["type"] for e in (await client.get(f"{first_url}/events", headers=headers)).json()] == [
        "CREATED"
    ]

    # BOOKED -> CONFIRMED.
    confirmed = await client.post(f"{first_url}/confirm", headers=headers)
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["status"] == "CONFIRMED"
    assert confirmed.json()["allowed_actions"] == ["CANCEL", "EDIT"]

    repeated = await client.post(f"{first_url}/confirm", headers=headers)
    assert repeated.status_code == 409
    assert repeated.json()["error"]["details"] == {"from_status": "CONFIRMED", "to_status": "CONFIRMED"}

    early_no_show = await client.post(f"{first_url}/no-show", headers=headers, json={})
    assert early_no_show.status_code == 409
    assert early_no_show.json()["error"]["details"]["reason"] == "APPOINTMENT_NOT_STARTED"

    # Cancel with reason; body is validated against extra fields.
    bad_reason = await client.post(f"{first_url}/cancel", headers=headers, json={"reason": "x" * 501})
    assert bad_reason.status_code == 422
    extra_reason = await client.post(
        f"{first_url}/cancel", headers=headers, json={"reason": "ok", "status": "COMPLETED"}
    )
    assert extra_reason.status_code == 422

    canceled = await client.post(
        f"{first_url}/cancel", headers=headers, json={"reason": "  Клиент заболел  "}
    )
    assert canceled.status_code == 200, canceled.text
    body = canceled.json()
    assert body["status"] == "CANCELLED"
    assert body["cancellation_reason"] == "Клиент заболел"
    assert parse_dt(body["cancelled_at"]) is not None
    assert body["cancelled_by_user_id"] == str(tenant.admin_id)
    assert body["allowed_actions"] == ["EDIT_COMMENTS"]

    for action in ("confirm", "cancel", "complete", "no-show"):
        again = await client.post(f"{first_url}/{action}", headers=headers)
        assert again.status_code == 409, action
        assert again.json()["error"]["code"] == "INVALID_STATUS_TRANSITION"

    events = (await client.get(f"{first_url}/events", headers=headers)).json()
    assert [event["type"] for event in events] == ["CREATED", "CONFIRMED", "CANCELLED"]
    assert events[1]["from_status"] == "BOOKED"
    assert events[1]["to_status"] == "CONFIRMED"
    canceled_event = events[2]
    assert canceled_event["from_status"] == "CONFIRMED"
    assert canceled_event["to_status"] == "CANCELLED"
    assert canceled_event["comment"] == "Клиент заболел"
    assert canceled_event["changes"]["status"] == {"from": "CONFIRMED", "to": "CANCELLED"}
    assert canceled_event["changes"]["cancellation_reason"] == {"from": None, "to": "Клиент заболел"}
    assert parse_dt(canceled_event["changes"]["cancelled_at"]["to"]) is not None

    # Terminal statuses allow editing comments only.
    for payload in (
        {"starts_at": iso_local(local_msk(target, 11, 0))},
        {"service_id": service["id"]},
        {"employee_id": employee["id"]},
        {"discount": {"type": "PERCENT", "value": 5}},
    ):
        forbidden = await client.patch(first_url, headers=headers, json=payload)
        assert forbidden.status_code == 409, payload
        assert forbidden.json()["error"]["code"] == "INVALID_STATUS_TRANSITION"
        assert forbidden.json()["error"]["details"] == {"from_status": "CANCELLED"}

    comment_only = await client.patch(first_url, headers=headers, json={"internal_note": "  Постфактум  "})
    assert comment_only.status_code == 200, comment_only.text
    assert comment_only.json()["internal_note"] == "Постфактум"
    assert comment_only.json()["status"] == "CANCELLED"
    events = (await client.get(f"{first_url}/events", headers=headers)).json()
    assert [event["type"] for event in events] == ["CREATED", "CONFIRMED", "CANCELLED", "UPDATED"]
    assert events[-1]["changes"] == {"internal_note": {"from": None, "to": "Постфактум"}}
    assert events[-1]["from_status"] == "CANCELLED"
    assert events[-1]["to_status"] == "CANCELLED"
    same_note = await client.patch(first_url, headers=headers, json={"internal_note": "Постфактум"})
    assert same_note.status_code == 200
    assert len((await client.get(f"{first_url}/events", headers=headers)).json()) == 4

    # Time-travel after the visit has started: complete a BOOKED appointment directly.
    second_start = local_msk(target, 12, 0)
    monkeypatch.setattr(appointment_service, "_now", lambda: second_start + timedelta(minutes=5))
    started_view = (await client.get(second_url, headers=headers)).json()
    assert started_view["allowed_actions"] == ["CONFIRM", "COMPLETE", "NO_SHOW", "CANCEL", "EDIT"]
    completed = await client.post(f"{second_url}/complete", headers=headers)
    assert completed.status_code == 200, completed.text
    completed_body = completed.json()
    assert completed_body["status"] == "COMPLETED"
    assert completed_body["allowed_actions"] == ["EDIT_COMMENTS"]
    assert completed_body["payment_summary"]["payment_status"] == "UNPAID"

    for action in ("complete", "confirm", "cancel", "no-show"):
        again = await client.post(f"{second_url}/{action}", headers=headers)
        assert again.status_code == 409, action
        assert again.json()["error"]["code"] == "INVALID_STATUS_TRANSITION"

    second_terminal_patch = await client.patch(
        second_url, headers=headers, json={"starts_at": iso_local(local_msk(target, 15, 0))}
    )
    assert second_terminal_patch.status_code == 409
    second_comment = await client.patch(
        second_url, headers=headers, json={"client_comment": "Всё прошло хорошо"}
    )
    assert second_comment.status_code == 200
    assert [e["type"] for e in (await client.get(f"{second_url}/events", headers=headers)).json()] == [
        "CREATED",
        "COMPLETED",
        "UPDATED",
    ]

    # now == starts_at is enough to mark a confirmed appointment as a no-show.
    third_start = local_msk(target, 14, 0)
    monkeypatch.setattr(appointment_service, "_now", lambda: third_start)
    assert (await client.post(f"{third_url}/confirm", headers=headers)).status_code == 200
    no_show = await client.post(
        f"{third_url}/no-show", headers=headers, json={"comment": "  Клиент не пришёл  "}
    )
    assert no_show.status_code == 200, no_show.text
    assert no_show.json()["status"] == "NO_SHOW"
    assert no_show.json()["allowed_actions"] == ["EDIT_COMMENTS"]
    third_events = (await client.get(f"{third_url}/events", headers=headers)).json()
    assert [event["type"] for event in third_events] == ["CREATED", "CONFIRMED", "NO_SHOW"]
    assert third_events[-1]["comment"] == "Клиент не пришёл"
    assert third_events[-1]["from_status"] == "CONFIRMED"
    assert third_events[-1]["to_status"] == "NO_SHOW"
    assert (await client.post(f"{third_url}/no-show", headers=headers)).status_code == 409

    # Cancel without a body (payload is optional).
    fourth_start = local_msk(target, 16, 0)
    monkeypatch.setattr(appointment_service, "_now", lambda: fourth_start + timedelta(minutes=1))
    cancel_empty = await client.post(f"{fourth_url}/cancel", headers=headers)
    assert cancel_empty.status_code == 200, cancel_empty.text
    assert cancel_empty.json()["status"] == "CANCELLED"
    assert cancel_empty.json()["cancellation_reason"] is None
    fourth_events = (await client.get(f"{fourth_url}/events", headers=headers)).json()
    assert fourth_events[-1]["comment"] is None
    assert "cancellation_reason" not in fourth_events[-1]["changes"]

    actions = await audit_actions(tenant.id)
    assert actions.count("APPOINTMENT_CREATED") == 4
    assert actions.count("APPOINTMENT_CONFIRMED") == 2
    assert actions.count("APPOINTMENT_CANCELLED") == 2
    assert actions.count("APPOINTMENT_COMPLETED") == 1
    assert actions.count("APPOINTMENT_NO_SHOW") == 1
    assert actions.count("APPOINTMENT_UPDATED") == 2
    assert "APPOINTMENT_RESCHEDULED" not in actions


async def test_update_comments_reschedule_and_service_snapshot(client, tenant_factory):
    tenant = await tenant_factory()
    headers, employee, service, customer, target = await _setup_base(client, tenant)

    service2 = await _create_service(
        client,
        headers,
        name="Спортивный массаж",
        price_minor=500000,
        duration_minutes=90,
        buffer_before_minutes=0,
        buffer_after_minutes=5,
    )
    await _bind(client, headers, employee["id"], [service["id"], service2["id"]])

    employee2 = await create_employee(client, headers, email="second@balance-crm.ru")
    await _bind(client, headers, employee2["id"], [service["id"]])
    await _put_weekly(client, headers, employee2["id"], [_rule(w, "09:00", "18:00") for w in range(7)])

    created = (
        await _book(
            client,
            headers,
            customer_id=customer["id"],
            service_id=service["id"],
            employee_id=employee["id"],
            starts_at=local_msk(target, 10, 0),
            discount={"type": "PERCENT", "value": 10},
            client_comment="Исходный комментарий",
            internal_note="Заметка",
        )
    ).json()
    appointment_id = created["id"]
    url = f"/api/v1/appointments/{appointment_id}"

    # 1. Comments only: UPDATED event, snapshot untouched.
    edited = await client.patch(
        url, headers=headers, json={"client_comment": "  Обновлённый  ", "internal_note": ""}
    )
    assert edited.status_code == 200, edited.text
    body = edited.json()
    assert body["client_comment"] == "Обновлённый"
    assert body["internal_note"] is None
    assert (body["base_price_minor"], body["discount_amount_minor"], body["total_due_minor"]) == (
        350000,
        35000,
        315000,
    )
    assert parse_dt(body["starts_at"]) == local_msk(target, 10, 0)
    events = (await client.get(f"{url}/events", headers=headers)).json()
    assert [event["type"] for event in events] == ["CREATED", "UPDATED"]
    assert events[-1]["from_status"] == "BOOKED"
    assert events[-1]["to_status"] == "BOOKED"
    assert events[-1]["changes"] == {
        "client_comment": {"from": "Исходный комментарий", "to": "Обновлённый"},
        "internal_note": {"from": "Заметка", "to": None},
    }

    # No-op edits produce neither events nor audit entries.
    for payload in ({}, {"client_comment": "Обновлённый"}, {"internal_note": None}):
        noop = await client.patch(url, headers=headers, json=payload)
        assert noop.status_code == 200, payload
    assert len((await client.get(f"{url}/events", headers=headers)).json()) == 2
    actions = await audit_actions(tenant.id)
    assert actions.count("APPOINTMENT_UPDATED") == 1
    assert actions.count("APPOINTMENT_RESCHEDULED") == 0

    # 2. Catalog price change does not touch the snapshot; reschedule keeps the old price.
    price_change = await client.patch(
        f"/api/v1/services/{service['id']}", headers=headers, json={"price_minor": 400000}
    )
    assert price_change.status_code == 200, price_change.text
    rescheduled = await client.patch(
        url, headers=headers, json={"starts_at": iso_local(local_msk(target, 12, 0))}
    )
    assert rescheduled.status_code == 200, rescheduled.text
    body = rescheduled.json()
    assert parse_dt(body["starts_at"]) == local_msk(target, 12, 0)
    assert parse_dt(body["ends_at"]) == local_msk(target, 13, 0)
    assert parse_dt(body["blocked_start_at"]) == local_msk(target, 11, 50)
    assert parse_dt(body["blocked_end_at"]) == local_msk(target, 13, 15)
    assert (body["base_price_minor"], body["discount_amount_minor"], body["total_due_minor"]) == (
        350000,
        35000,
        315000,
    )
    events = (await client.get(f"{url}/events", headers=headers)).json()
    assert [event["type"] for event in events] == ["CREATED", "UPDATED", "RESCHEDULED"]
    assert set(events[-1]["changes"]) == {"starts_at", "ends_at", "blocked_start_at", "blocked_end_at"}
    assert parse_dt(events[-1]["changes"]["starts_at"]["from"]) == local_msk(target, 10, 0)
    assert parse_dt(events[-1]["changes"]["starts_at"]["to"]) == local_msk(target, 12, 0)
    assert parse_dt(events[-1]["changes"]["ends_at"]["to"]) == local_msk(target, 13, 0)
    actions = await audit_actions(tenant.id)
    assert actions.count("APPOINTMENT_RESCHEDULED") == 1
    assert actions.count("APPOINTMENT_UPDATED") == 1

    # Availability follows the move: old slot is free, new slot and buffers are blocked.
    slots = await _slot_starts(
        client, headers, service_id=service["id"], employee_id=employee["id"], day=target
    )
    assert local_msk(target, 10, 0) in slots
    assert local_msk(target, 12, 0) not in slots
    assert slots == [
        *(local_msk(target, 9, 15) + timedelta(minutes=15 * i) for i in range(6)),
        *(local_msk(target, 13, 30) + timedelta(minutes=15 * i) for i in range(14)),
    ]

    # 3. Explicit service change re-snapshots the service at its current price.
    changed_service = await client.patch(url, headers=headers, json={"service_id": service2["id"]})
    assert changed_service.status_code == 200, changed_service.text
    body = changed_service.json()
    assert body["service_id"] == service2["id"]
    assert body["service_name"] == "Спортивный массаж"
    assert body["duration_minutes"] == 90
    assert body["buffer_before_minutes"] == 0
    assert body["buffer_after_minutes"] == 5
    assert body["base_price_minor"] == 500000
    assert body["currency"] == "RUB"
    assert (body["discount_type"], body["discount_value"]) == ("PERCENT", 10)
    assert body["discount_amount_minor"] == 50000
    assert body["total_due_minor"] == 450000
    assert parse_dt(body["ends_at"]) == local_msk(target, 13, 30)
    assert parse_dt(body["blocked_start_at"]) == local_msk(target, 12, 0)
    assert parse_dt(body["blocked_end_at"]) == local_msk(target, 13, 35)
    events = (await client.get(f"{url}/events", headers=headers)).json()
    assert [event["type"] for event in events] == ["CREATED", "UPDATED", "RESCHEDULED", "UPDATED"]
    last_changes = events[-1]["changes"]
    assert last_changes["service_id"] == {"from": service["id"], "to": service2["id"]}
    assert last_changes["service_name"] == {"from": "Лечебный массаж", "to": "Спортивный массаж"}
    assert last_changes["duration_minutes"] == {"from": 60, "to": 90}
    assert last_changes["base_price_minor"] == {"from": 350000, "to": 500000}
    assert last_changes["total_due_minor"] == {"from": 315000, "to": 450000}
    assert "starts_at" not in last_changes
    assert (await audit_actions(tenant.id)).count("APPOINTMENT_UPDATED") == 2

    # 4. Discount changes: FIXED, reset via null, explicit zero percent.
    fixed = await client.patch(url, headers=headers, json={"discount": {"type": "FIXED", "value": 100000}})
    assert fixed.status_code == 200, fixed.text
    body = fixed.json()
    assert (
        body["discount_type"],
        body["discount_value"],
        body["discount_amount_minor"],
        body["total_due_minor"],
    ) == ("FIXED", 100000, 100000, 400000)
    assert [event["type"] for event in (await client.get(f"{url}/events", headers=headers)).json()][
        -1
    ] == "UPDATED"

    reset = await client.patch(url, headers=headers, json={"discount": None})
    assert reset.status_code == 200, reset.text
    body = reset.json()
    assert (
        body["discount_type"],
        body["discount_value"],
        body["discount_amount_minor"],
        body["total_due_minor"],
    ) == ("NONE", 0, 0, 500000)

    zero_percent = await client.patch(
        url, headers=headers, json={"discount": {"type": "PERCENT", "value": 0}}
    )
    assert zero_percent.status_code == 200
    assert zero_percent.json()["discount_type"] == "PERCENT"
    assert zero_percent.json()["total_due_minor"] == 500000

    too_big = await client.patch(url, headers=headers, json={"discount": {"type": "FIXED", "value": 600000}})
    assert too_big.status_code == 422
    assert too_big.json()["error"]["details"]["fields"][0]["path"] == "discount.value"
    unchanged = (await client.get(url, headers=headers)).json()
    assert unchanged["discount_type"] == "PERCENT"
    assert unchanged["discount_value"] == 0
    assert unchanged["total_due_minor"] == 500000

    # 5. Back to the first service: snapshot uses its current catalog price (400000).
    back = await client.patch(url, headers=headers, json={"service_id": service["id"]})
    assert back.status_code == 200, back.text
    body = back.json()
    assert body["service_name"] == "Лечебный массаж"
    assert body["duration_minutes"] == 60
    assert body["buffer_before_minutes"] == 10
    assert body["buffer_after_minutes"] == 15
    assert body["base_price_minor"] == 400000
    assert body["total_due_minor"] == 400000
    assert parse_dt(body["blocked_end_at"]) == local_msk(target, 13, 15)

    percent = await client.patch(url, headers=headers, json={"discount": {"type": "PERCENT", "value": 25}})
    assert percent.status_code == 200, percent.text
    assert percent.json()["discount_amount_minor"] == 100000
    assert percent.json()["total_due_minor"] == 300000

    # 6. Changing the employee keeps the price snapshot even though the catalog price moved again.
    await client.patch(f"/api/v1/services/{service['id']}", headers=headers, json={"price_minor": 450000})

    # Employee 2 is busy at the target time -> conflict, appointment stays untouched.
    busy = await _book(
        client,
        headers,
        customer_id=customer["id"],
        service_id=service["id"],
        employee_id=employee2["id"],
        starts_at=local_msk(target, 12, 0),
    )
    assert busy.status_code == 201, busy.text
    events_before = (await client.get(f"{url}/events", headers=headers)).json()
    actions_before = await audit_actions(tenant.id)
    clash = await client.patch(url, headers=headers, json={"employee_id": employee2["id"]})
    assert clash.status_code == 409, clash.text
    error = clash.json()["error"]
    assert error["code"] == "APPOINTMENT_SLOT_CONFLICT"
    assert error["details"]["employee_id"] == employee2["id"]
    unchanged = (await client.get(url, headers=headers)).json()
    assert unchanged["employee_id"] == employee["id"]
    assert unchanged["base_price_minor"] == 400000
    assert unchanged["total_due_minor"] == 300000
    assert (await client.get(f"{url}/events", headers=headers)).json() == events_before
    assert (await audit_actions(tenant.id)) == actions_before

    await client.post(f"/api/v1/appointments/{busy.json()['id']}/cancel", headers=headers)
    moved_employee = await client.patch(url, headers=headers, json={"employee_id": employee2["id"]})
    assert moved_employee.status_code == 200, moved_employee.text
    body = moved_employee.json()
    assert body["employee_id"] == employee2["id"]
    assert body["employee"]["id"] == employee2["id"]
    assert body["base_price_minor"] == 400000
    assert body["discount_type"] == "PERCENT"
    assert body["discount_value"] == 25
    assert body["discount_amount_minor"] == 100000
    assert body["total_due_minor"] == 300000
    events = (await client.get(f"{url}/events", headers=headers)).json()
    assert [event["type"] for event in events] == [
        "CREATED",
        "UPDATED",
        "RESCHEDULED",
        "UPDATED",
        "UPDATED",
        "UPDATED",
        "UPDATED",
        "UPDATED",
        "UPDATED",
        "RESCHEDULED",
    ]
    assert set(events[-1]["changes"]) == {"employee_id"}
    assert events[-1]["changes"]["employee_id"] == {"from": employee["id"], "to": employee2["id"]}

    actions = await audit_actions(tenant.id)
    assert actions.count("APPOINTMENT_RESCHEDULED") == 2
    assert actions.count("APPOINTMENT_UPDATED") == 7
    assert actions.count("APPOINTMENT_CANCELLED") == 1

    # 7. Validation failures leave the appointment untouched.
    events_before = (await client.get(f"{url}/events", headers=headers)).json()
    actions_before = await audit_actions(tenant.id)
    invalid_requests: list[tuple[dict, int, str]] = [
        ({"starts_at": iso_local(local_msk(target, 12, 5))}, 422, "VALIDATION_ERROR"),
        ({"starts_at": iso_local(local_msk(target, 23, 0))}, 422, "VALIDATION_ERROR"),
        (
            {"starts_at": parse_dt("2020-01-01T10:00:00+03:00").replace(tzinfo=None).isoformat()},
            422,
            "VALIDATION_ERROR",
        ),
        ({"service_id": service2["id"]}, 422, "SERVICE_NOT_AVAILABLE_FOR_EMPLOYEE"),
        ({"service_id": None}, 422, "VALIDATION_ERROR"),
        ({"employee_id": None}, 422, "VALIDATION_ERROR"),
        ({"starts_at": None}, 422, "VALIDATION_ERROR"),
        ({"service_id": str(uuid.uuid4())}, 404, "NOT_FOUND"),
        ({"employee_id": str(uuid.uuid4())}, 404, "NOT_FOUND"),
        ({"total_due_minor": 1}, 422, "VALIDATION_ERROR"),
        ({"status": "COMPLETED"}, 422, "VALIDATION_ERROR"),
        ({"customer_id": customer["id"]}, 422, "VALIDATION_ERROR"),
        ({"tenant_id": str(tenant.id)}, 422, "VALIDATION_ERROR"),
    ]
    for payload, expected_status, expected_code in invalid_requests:
        response = await client.patch(url, headers=headers, json=payload)
        assert response.status_code == expected_status, (payload, response.text)
        assert response.json()["error"]["code"] == expected_code, payload
    still = (await client.get(url, headers=headers)).json()
    assert still["employee_id"] == employee2["id"]
    assert parse_dt(still["starts_at"]) == local_msk(target, 12, 0)
    assert still["base_price_minor"] == 400000
    assert still["total_due_minor"] == 300000
    assert (await client.get(f"{url}/events", headers=headers)).json() == events_before
    assert (await audit_actions(tenant.id)) == actions_before


async def test_update_terminal_status_and_payment_guard(client, tenant_factory, monkeypatch):
    tenant = await tenant_factory()
    headers, employee, service, customer, target = await _setup_base(client, tenant)

    service2 = await _create_service(
        client,
        headers,
        name="Короткий массаж",
        price_minor=250000,
        duration_minutes=30,
        buffer_before_minutes=0,
        buffer_after_minutes=0,
    )
    await _bind(client, headers, employee["id"], [service["id"], service2["id"]])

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
    assert created["total_due_minor"] == 350000
    assert created["payment_summary"]["payment_status"] == "UNPAID"

    refunded = 0
    paid = 300000

    async def fake_totals(session, *, tenant_id, appointment_ids):
        return {item: PaymentTotals(paid_minor=paid, refunded_minor=refunded) for item in appointment_ids}

    monkeypatch.setattr(appointment_service, "load_payment_totals", fake_totals)

    detail = (await client.get(url, headers=headers)).json()
    assert detail["payment_summary"] == {
        "total_due_minor": 350000,
        "paid_minor": 300000,
        "refunded_minor": 0,
        "balance_minor": 50000,
        "payment_status": "PARTIALLY_PAID",
    }
    listed = (await client.get("/api/v1/appointments", headers=headers)).json()
    assert listed["items"][0]["payment_summary"] == detail["payment_summary"]

    # New total below net paid (200000) is rejected.
    refunded = 100000
    blocked = await client.patch(url, headers=headers, json={"discount": {"type": "FIXED", "value": 200000}})
    assert blocked.status_code == 409, blocked.text
    error = blocked.json()["error"]
    assert error["code"] == "APPOINTMENT_HAS_PAYMENTS"
    assert error["details"] == {"net_paid_minor": 200000, "total_due_minor": 150000}
    unchanged = (await client.get(url, headers=headers)).json()
    assert unchanged["discount_type"] == "NONE"
    assert unchanged["total_due_minor"] == 350000
    assert unchanged["payment_summary"]["balance_minor"] == 150000
    assert unchanged["payment_summary"]["payment_status"] == "PARTIALLY_PAID"
    assert [event["type"] for event in (await client.get(f"{url}/events", headers=headers)).json()] == [
        "CREATED"
    ]
    assert (await audit_actions(tenant.id)).count("APPOINTMENT_UPDATED") == 0

    # Total equal to net paid is allowed.
    boundary = await client.patch(url, headers=headers, json={"discount": {"type": "FIXED", "value": 150000}})
    assert boundary.status_code == 200, boundary.text
    body = boundary.json()
    assert body["total_due_minor"] == 200000
    assert body["payment_summary"]["balance_minor"] == 0
    assert body["payment_summary"]["payment_status"] == "PAID"

    # Switching to a cheaper service together with resetting the discount: 250000 >= 200000.
    switched = await client.patch(url, headers=headers, json={"discount": None, "service_id": service2["id"]})
    assert switched.status_code == 200, switched.text
    body = switched.json()
    assert body["service_name"] == "Короткий массаж"
    assert body["base_price_minor"] == 250000
    assert body["total_due_minor"] == 250000
    assert parse_dt(body["ends_at"]) == local_msk(target, 10, 30)
    assert parse_dt(body["blocked_start_at"]) == local_msk(target, 10, 0)
    assert parse_dt(body["blocked_end_at"]) == local_msk(target, 10, 30)
    assert body["payment_summary"] == {
        "total_due_minor": 250000,
        "paid_minor": 300000,
        "refunded_minor": 100000,
        "balance_minor": 50000,
        "payment_status": "PARTIALLY_PAID",
    }

    # Restore real (empty) payment totals.
    monkeypatch.setattr(appointment_service, "load_payment_totals", load_payment_totals)

    canceled = await client.post(f"{url}/cancel", headers=headers, json={})
    assert canceled.status_code == 200, canceled.text
    assert canceled.json()["cancellation_reason"] is None

    events_before = (await client.get(f"{url}/events", headers=headers)).json()
    actions_before = await audit_actions(tenant.id)
    for payload in (
        {"starts_at": iso_local(local_msk(target, 12, 0))},
        {"service_id": service["id"]},
        {"discount": {"type": "PERCENT", "value": 5}},
        {"employee_id": employee["id"]},
    ):
        forbidden = await client.patch(url, headers=headers, json=payload)
        assert forbidden.status_code == 409, payload
        assert forbidden.json()["error"]["code"] == "INVALID_STATUS_TRANSITION"
        assert forbidden.json()["error"]["details"] == {"from_status": "CANCELLED"}
    assert (await client.get(f"{url}/events", headers=headers)).json() == events_before
    assert (await audit_actions(tenant.id)) == actions_before

    note = await client.patch(url, headers=headers, json={"internal_note": "После отмены"})
    assert note.status_code == 200, note.text
    assert note.json()["status"] == "CANCELLED"
    assert note.json()["internal_note"] == "После отмены"
    assert note.json()["allowed_actions"] == ["EDIT_COMMENTS"]
    events = (await client.get(f"{url}/events", headers=headers)).json()
    assert [event["type"] for event in events] == ["CREATED", "UPDATED", "UPDATED", "CANCELLED", "UPDATED"]
    assert events[3]["comment"] is None
    assert "cancellation_reason" not in events[3]["changes"]


async def test_appointments_rbac_for_employee_and_customer(client, tenant_factory):
    tenant = await tenant_factory()
    admin_headers = bearer((await login(client, tenant))["access_token"])
    employee_one, employee_user = await create_employee_user(client, admin_headers)
    employee_two = await create_employee(
        client, admin_headers, first_name="Второй", last_name="Мастеров", email="second@balance-crm.ru"
    )
    service = await _create_service(client, admin_headers)
    await _bind(client, admin_headers, employee_one["id"], [service["id"]])
    await _bind(client, admin_headers, employee_two["id"], [service["id"]])
    for emp in (employee_one, employee_two):
        await _put_weekly(client, admin_headers, emp["id"], [_rule(w, "09:00", "18:00") for w in range(7)])
    customer = await _create_customer(client, admin_headers)
    target = moscow_today() + timedelta(days=10)

    employee_client, employee_headers = await login_employee()

    async def employee_book(**overrides):
        payload: dict = {
            "customer_id": customer["id"],
            "service_id": service["id"],
            "employee_id": employee_one["id"],
            "starts_at": iso_local(local_msk(target, 10, 0)),
        }
        payload.update(overrides)
        return await employee_client.post("/api/v1/appointments", headers=employee_headers, json=payload)

    # EMPLOYEE can only book themselves and cannot apply discounts.
    assert (await employee_book(employee_id=employee_two["id"])).status_code == 403
    for discount in ({"type": "PERCENT", "value": 5}, {"type": "FIXED", "value": 100}):
        denied = await employee_book(discount=discount)
        assert denied.status_code == 403, discount
        assert denied.json()["error"]["code"] == "FORBIDDEN"

    own_response = await employee_book(discount={"type": "NONE", "value": 0}, client_comment="Своя запись")
    assert own_response.status_code == 201, own_response.text
    own = own_response.json()
    own_url = f"/api/v1/appointments/{own['id']}"
    assert own["created_by_user_id"] == employee_user["id"]
    assert own["updated_by_user_id"] == employee_user["id"]
    assert own["employee_id"] == employee_one["id"]
    assert own["discount_type"] == "NONE"
    assert own["total_due_minor"] == 350000

    other_response = await _book(
        client,
        admin_headers,
        customer_id=customer["id"],
        service_id=service["id"],
        employee_id=employee_two["id"],
        starts_at=local_msk(target, 10, 0),
    )
    assert other_response.status_code == 201, other_response.text
    other_url = f"/api/v1/appointments/{other_response.json()['id']}"

    # The list is forcibly scoped to the employee's own appointments.
    listing = await employee_client.get("/api/v1/appointments", headers=employee_headers)
    assert listing.status_code == 200, listing.text
    assert listing.json()["total"] == 1
    assert [item["id"] for item in listing.json()["items"]] == [own["id"]]
    for params in (
        {"employee_id": employee_two["id"]},
        {"customer_id": customer["id"], "status": "CONFIRMED"},
    ):
        scoped = await employee_client.get("/api/v1/appointments", headers=employee_headers, params=params)
        assert scoped.status_code == 200
        assert scoped.json()["total"] == 0
    own_only = await employee_client.get(
        "/api/v1/appointments", headers=employee_headers, params={"employee_id": employee_one["id"]}
    )
    assert [item["id"] for item in own_only.json()["items"]] == [own["id"]]

    # Someone else's appointment is forbidden for an EMPLOYEE.
    forbidden_calls = [
        await employee_client.get(other_url, headers=employee_headers),
        await employee_client.patch(other_url, headers=employee_headers, json={"internal_note": "x"}),
        await employee_client.post(f"{other_url}/confirm", headers=employee_headers),
        await employee_client.post(f"{other_url}/cancel", headers=employee_headers),
        await employee_client.post(f"{other_url}/complete", headers=employee_headers),
        await employee_client.post(f"{other_url}/no-show", headers=employee_headers),
        await employee_client.get(f"{other_url}/events", headers=employee_headers),
    ]
    assert [response.status_code for response in forbidden_calls] == [403] * len(forbidden_calls)
    assert all(response.json()["error"]["code"] == "FORBIDDEN" for response in forbidden_calls)
    missing_url = f"/api/v1/appointments/{uuid.uuid4()}"
    assert (await employee_client.get(missing_url, headers=employee_headers)).status_code == 404

    # EMPLOYEE cannot change the discount or assign another employee.
    for payload in (
        {"discount": {"type": "PERCENT", "value": 5}},
        {"discount": None},
        {"employee_id": employee_two["id"]},
    ):
        denied = await employee_client.patch(own_url, headers=employee_headers, json=payload)
        assert denied.status_code == 403, payload
        assert denied.json()["error"]["code"] == "FORBIDDEN"
    events_after_denials = (await employee_client.get(f"{own_url}/events", headers=employee_headers)).json()
    assert [event["type"] for event in events_after_denials] == ["CREATED"]

    # EMPLOYEE can edit comments, service and time of their own appointment.
    rescheduled = await employee_client.patch(
        own_url,
        headers=employee_headers,
        json={
            "starts_at": iso_local(local_msk(target, 12, 0)),
            "client_comment": "Перенесено сотрудником",
            "employee_id": employee_one["id"],
        },
    )
    assert rescheduled.status_code == 200, rescheduled.text
    body = rescheduled.json()
    assert parse_dt(body["starts_at"]) == local_msk(target, 12, 0)
    assert body["client_comment"] == "Перенесено сотрудником"
    assert body["updated_by_user_id"] == employee_user["id"]

    # Lifecycle on own appointment.
    assert (await employee_client.post(f"{own_url}/complete", headers=employee_headers)).status_code == 409
    confirmed = await employee_client.post(f"{own_url}/confirm", headers=employee_headers)
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["status"] == "CONFIRMED"
    assert confirmed.json()["allowed_actions"] == ["CANCEL", "EDIT"]
    canceled = await employee_client.post(f"{own_url}/cancel", headers=employee_headers)
    assert canceled.status_code == 200, canceled.text
    assert canceled.json()["status"] == "CANCELLED"
    assert canceled.json()["cancelled_by_user_id"] == employee_user["id"]
    assert (await employee_client.post(f"{own_url}/complete", headers=employee_headers)).status_code == 409

    own_events = (await employee_client.get(f"{own_url}/events", headers=employee_headers)).json()
    assert [event["type"] for event in own_events] == ["CREATED", "RESCHEDULED", "CONFIRMED", "CANCELLED"]
    assert all(event["actor_user_id"] == employee_user["id"] for event in own_events)
    assert all(event["actor_full_name"] == "Сотрудникова Ольга" for event in own_events)

    entries = await audit_entries(tenant.id)
    assert ("APPOINTMENT_CANCELLED", uuid.UUID(own["id"])) in entries
    assert ("APPOINTMENT_CREATED", uuid.UUID(other_response.json()["id"])) in entries
    # The employee's scope restriction is not making them see the other employee's events.
    assert (await employee_client.get(f"{other_url}/events", headers=employee_headers)).status_code == 403

    # CUSTOMER role has no access to appointments endpoints at all.
    customer_user = await client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={
            "email": "customer@balance-crm.ru",
            "full_name": "Клиентов Иван",
            "password": "customer12345",
            "role": "CUSTOMER",
            "customer_id": customer["id"],
        },
    )
    assert customer_user.status_code == 201, customer_user.text
    customer_client = new_client()
    login_response = await customer_client.post(
        "/api/v1/auth/login", json={"email": "customer@balance-crm.ru", "password": "customer12345"}
    )
    assert login_response.status_code == 200, login_response.text
    customer_headers = bearer(login_response.json()["access_token"])
    customer_calls = [
        await customer_client.get("/api/v1/appointments", headers=customer_headers),
        await customer_client.get(own_url, headers=customer_headers),
        await customer_client.post(
            "/api/v1/appointments",
            headers=customer_headers,
            json={
                "customer_id": customer["id"],
                "service_id": service["id"],
                "employee_id": employee_one["id"],
                "starts_at": iso_local(local_msk(target, 14, 0)),
            },
        ),
        await customer_client.post(f"{own_url}/confirm", headers=customer_headers),
        await customer_client.get(f"{own_url}/events", headers=customer_headers),
    ]
    assert [response.status_code for response in customer_calls] == [403] * len(customer_calls)
    await customer_client.aclose()
    await employee_client.aclose()

    # Unauthenticated requests are rejected with 401.
    anonymous = new_client()
    assert (await anonymous.get("/api/v1/appointments")).status_code == 401
    assert (await anonymous.get(f"/api/v1/appointments/{own['id']}")).status_code == 401
    await anonymous.aclose()


async def test_appointments_tenant_isolation(client, tenant_factory, other_tenant_factory):
    tenant_a = await tenant_factory()
    headers_a, employee_a, service_a, customer_a, target = await _setup_base(client, tenant_a)
    appointment_a = (
        await _book(
            client,
            headers_a,
            customer_id=customer_a["id"],
            service_id=service_a["id"],
            employee_id=employee_a["id"],
            starts_at=local_msk(target, 10, 0),
        )
    ).json()
    url_a = f"/api/v1/appointments/{appointment_a['id']}"

    tenant_b = await other_tenant_factory()
    other_client = new_client()
    headers_b = bearer((await login(other_client, tenant_b))["access_token"])
    employee_b = await create_employee(other_client, headers_b, email="b@other-studio.ru")
    service_b = await _create_service(
        other_client,
        headers_b,
        name="Услуга B",
        price_minor=100000,
        duration_minutes=60,
        buffer_before_minutes=0,
        buffer_after_minutes=0,
    )
    await _bind(other_client, headers_b, employee_b["id"], [service_b["id"]])
    customer_b = await _create_customer(
        other_client,
        headers_b,
        last_name="Другой",
        first_name="Клиент",
        phone="+7 916 555-00-11",
        email="client-b@example.com",
    )
    await _put_weekly(
        other_client, headers_b, employee_b["id"], [_rule(w, "09:00", "18:00") for w in range(7)]
    )

    # Tenant B cannot see or touch tenant A's appointment.
    assert (await other_client.get("/api/v1/appointments", headers=headers_b)).json()["total"] == 0
    cross_tenant_calls = [
        await other_client.get(url_a, headers=headers_b),
        await other_client.patch(url_a, headers=headers_b, json={"internal_note": "взлом"}),
        await other_client.post(f"{url_a}/confirm", headers=headers_b),
        await other_client.post(f"{url_a}/cancel", headers=headers_b),
        await other_client.post(f"{url_a}/complete", headers=headers_b),
        await other_client.post(f"{url_a}/no-show", headers=headers_b),
        await other_client.get(f"{url_a}/events", headers=headers_b),
    ]
    assert [response.status_code for response in cross_tenant_calls] == [404] * len(cross_tenant_calls)

    for params in (
        {"employee_id": employee_a["id"]},
        {"customer_id": customer_a["id"]},
        {"service_id": service_a["id"]},
        {"q": "Клиентов"},
    ):
        filtered = await other_client.get("/api/v1/appointments", headers=headers_b, params=params)
        assert filtered.status_code == 200
        assert filtered.json()["total"] == 0

    # Tenant B cannot reference tenant A's customer, service or employee when booking.
    base = {
        "customer_id": customer_b["id"],
        "service_id": service_b["id"],
        "employee_id": employee_b["id"],
        "starts_at": iso_local(local_msk(target, 10, 0)),
    }
    foreign_customer = await _book(other_client, headers_b, **{**base, "customer_id": customer_a["id"]})
    foreign_service = await _book(other_client, headers_b, **{**base, "service_id": service_a["id"]})
    foreign_employee = await _book(other_client, headers_b, **{**base, "employee_id": employee_a["id"]})
    assert foreign_customer.status_code == 404
    assert foreign_service.status_code == 404
    assert foreign_employee.status_code == 404
    assert (await other_client.get("/api/v1/appointments", headers=headers_b)).json()["total"] == 0

    # The same time slot for tenant B's own employee is independent from tenant A.
    own_b = await _book(other_client, headers_b, **base)
    assert own_b.status_code == 201, own_b.text

    # Tenant A cannot see tenant B's appointment, and tenant A's data is unchanged.
    foreign_view = await client.get(f"/api/v1/appointments/{own_b.json()['id']}", headers=headers_a)
    assert foreign_view.status_code == 404
    after = (await client.get(url_a, headers=headers_a)).json()
    assert after["status"] == "BOOKED"
    assert after["internal_note"] is None
    assert (await audit_actions(tenant_a.id)).count("APPOINTMENT_CREATED") == 1
    assert (await audit_actions(tenant_b.id)).count("APPOINTMENT_CREATED") == 1
    entries_b = await audit_entries(tenant_b.id)
    assert ("APPOINTMENT_CREATED", uuid.UUID(own_b.json()["id"])) in entries_b
    await other_client.aclose()


async def test_schedule_changes_conflict_with_real_appointments(client, tenant_factory):
    tenant = await tenant_factory()
    headers, employee, service, customer, target = await _setup_base(client, tenant)
    base_schedule = [_rule(w, "09:00", "18:00") for w in range(7)]

    async def book_at(hour: int) -> dict:
        response = await _book(
            client,
            headers,
            customer_id=customer["id"],
            service_id=service["id"],
            employee_id=employee["id"],
            starts_at=local_msk(target, hour, 0),
        )
        assert response.status_code == 201, response.text
        return response.json()

    async def put_weekly_only(rules: list[dict]):
        return await client.put(
            f"/api/v1/employees/{employee['id']}/schedule/weekly", headers=headers, json={"rules": rules}
        )

    appointment = await book_at(10)
    expected_window = {
        "id": appointment["id"],
        "customer_id": customer["id"],
        "service_id": service["id"],
        "status": "BOOKED",
        "starts_at": iso_z(local_msk(target, 10, 0)),
        "ends_at": iso_z(local_msk(target, 11, 0)),
        "blocked_start_at": iso_z(local_msk(target, 9, 50)),
        "blocked_end_at": iso_z(local_msk(target, 11, 15)),
    }
    audit_count = (await audit_actions(tenant.id)).count("SCHEDULE_UPDATED")

    # New weekly rules that no longer cover the blocked window [09:50, 11:15).
    for rules in (
        [_rule(target.weekday(), "09:00", "10:30")],
        [_rule(target.weekday(), "11:00", "18:00")],
        [_rule(target.weekday(), "09:00", "11:15", "BREAK")],
    ):
        conflict = await put_weekly_only(rules)
        assert conflict.status_code == 409, rules
        error = conflict.json()["error"]
        assert error["code"] == "SCHEDULE_CONFLICTS_WITH_APPOINTMENTS"
        assert error["details"]["appointments"] == [expected_window]

    schedule = (await client.get(f"/api/v1/employees/{employee['id']}/schedule", headers=headers)).json()
    assert [(rule["weekday"], rule["start_time"], rule["end_time"]) for rule in schedule["weekly_rules"]] == [
        (w, "09:00", "18:00") for w in range(7)
    ]
    assert (await audit_actions(tenant.id)).count("SCHEDULE_UPDATED") == audit_count

    # Override that closes or shortens the day conflicts as well.
    override_url = f"/api/v1/employees/{employee['id']}/schedule/overrides/{target.isoformat()}"
    for payload in (
        {"kind": "DAY_OFF"},
        {"kind": "CUSTOM_HOURS", "intervals": [{"start_time": "09:00", "end_time": "10:30", "kind": "WORK"}]},
        {"kind": "CUSTOM_HOURS", "intervals": [{"start_time": "11:00", "end_time": "18:00", "kind": "WORK"}]},
    ):
        conflict = await client.put(override_url, headers=headers, json=payload)
        assert conflict.status_code == 409, payload
        assert conflict.json()["error"]["code"] == "SCHEDULE_CONFLICTS_WITH_APPOINTMENTS"
        assert conflict.json()["error"]["details"]["appointments"] == [expected_window]
    overrides = (await client.get(f"/api/v1/employees/{employee['id']}/schedule", headers=headers)).json()
    assert overrides["overrides"] == []

    # Time off covering the visit date conflicts too.
    time_off = await client.post(
        f"/api/v1/employees/{employee['id']}/time-off",
        headers=headers,
        json={"start_date": target.isoformat(), "end_date": target.isoformat(), "reason": "Отпуск"},
    )
    assert time_off.status_code == 409, time_off.text
    assert time_off.json()["error"]["code"] == "SCHEDULE_CONFLICTS_WITH_APPOINTMENTS"
    assert time_off.json()["error"]["details"]["appointments"] == [expected_window]
    assert (await client.get(f"/api/v1/employees/{employee['id']}/time-off", headers=headers)).json() == []

    # A window that exactly contains the blocked interval fits.
    fits = await put_weekly_only([_rule(target.weekday(), "09:00", "11:15")])
    assert fits.status_code == 200, fits.text
    # The appointment now does not fit the shortened day for a later reschedule.
    later = await client.patch(
        f"/api/v1/appointments/{appointment['id']}",
        headers=headers,
        json={"starts_at": iso_local(local_msk(target, 11, 30))},
    )
    assert later.status_code == 422
    assert later.json()["error"]["details"]["fields"][0]["path"] == "starts_at"
    assert (await put_weekly_only(base_schedule)).status_code == 200

    # A date override only affects its own date; the weekly change still conflicts on target.
    next_day_override = (
        f"/api/v1/employees/{employee['id']}/schedule/overrides/{(target + timedelta(days=1)).isoformat()}"
    )
    next_day = await client.put(next_day_override, headers=headers, json={"kind": "DAY_OFF"})
    assert next_day.status_code == 200, next_day.text
    after_override = await put_weekly_only([_rule(w, "09:00", "11:00") for w in range(7)])
    assert after_override.status_code == 409
    assert after_override.json()["error"]["details"]["appointments"] == [expected_window]
    await client.delete(next_day_override, headers=headers)
    assert (await put_weekly_only(base_schedule)).status_code == 200

    # A CONFIRMED visit still conflicts; a CANCELLED one no longer does.
    confirmed = await client.post(f"/api/v1/appointments/{appointment['id']}/confirm", headers=headers)
    assert confirmed.status_code == 200
    still_conflict = await client.put(override_url, headers=headers, json={"kind": "DAY_OFF"})
    assert still_conflict.status_code == 409
    assert still_conflict.json()["error"]["details"]["appointments"] == [
        {**expected_window, "status": "CONFIRMED"}
    ]
    await client.post(f"/api/v1/appointments/{appointment['id']}/cancel", headers=headers)
    day_off = await client.put(override_url, headers=headers, json={"kind": "DAY_OFF"})
    assert day_off.status_code == 200, day_off.text
    slots = await _slot_starts(
        client, headers, service_id=service["id"], employee_id=employee["id"], day=target
    )
    assert slots == []
    assert (await client.delete(override_url, headers=headers)).status_code == 204

    # After cancellation the shortened weekly schedule is allowed as well.
    shortened = await put_weekly_only([_rule(target.weekday(), "09:00", "10:30")])
    assert shortened.status_code == 200, shortened.text


async def test_database_exclusion_constraint_enforced(client, tenant_factory):
    tenant = await tenant_factory()
    headers, employee, service, customer, target = await _setup_base(client, tenant)
    first = await _book(
        client,
        headers,
        customer_id=customer["id"],
        service_id=service["id"],
        employee_id=employee["id"],
        starts_at=local_msk(target, 10, 0),
    )
    assert first.status_code == 201, first.text
    second_employee = await create_employee(client, headers, email="second@balance-crm.ru")

    def make_appointment(
        *,
        employee_id: str = employee["id"],
        status: str = "CONFIRMED",
        start_hour: int,
        start_minute: int = 0,
        end_hour: int,
        end_minute: int = 0,
        include_buffers: bool = False,
    ) -> Appointment:
        starts = local_msk(target, start_hour, start_minute)
        ends = local_msk(target, end_hour, end_minute)
        return Appointment(
            tenant_id=tenant.id,
            customer_id=uuid.UUID(customer["id"]),
            employee_id=uuid.UUID(employee_id),
            service_id=uuid.UUID(service["id"]),
            status=status,
            starts_at=starts,
            ends_at=ends,
            blocked_start_at=starts - timedelta(minutes=10) if include_buffers else starts,
            blocked_end_at=ends + timedelta(minutes=15) if include_buffers else ends,
            service_name="Лечебный массаж",
            duration_minutes=60,
            buffer_before_minutes=10 if include_buffers else 0,
            buffer_after_minutes=15 if include_buffers else 0,
            base_price_minor=350000,
            currency="RUB",
            total_due_minor=350000,
        )

    # Direct inserts bypass the service-level pre-check, so only the DB constraint protects the slot.
    # The first visit blocks [09:50, 11:15); a direct CONFIRMED row at [10:30, 11:30) overlaps.
    async with SessionLocal() as session:
        session.add(make_appointment(start_hour=10, start_minute=30, end_hour=11, end_minute=30))
        with pytest.raises(IntegrityError) as exc_info:
            await session.flush()
        message = str(exc_info.value)
        sqlstate = getattr(exc_info.value.orig, "sqlstate", None)
        assert sqlstate == "23P01" or "appointments_no_overlap" in message
        assert "appointments_no_overlap" in message
        await session.rollback()

    # A BOOKED row at [11:30, 12:30) with 10/15 buffers blocks [11:20, 12:45): allowed (11:20 >= 11:15).
    async with SessionLocal() as session:
        session.add(
            make_appointment(
                status="BOOKED",
                start_hour=11,
                start_minute=30,
                end_hour=12,
                end_minute=30,
                include_buffers=True,
            )
        )
        await session.flush()
        await session.commit()

    # A row touching the previous blocked interval at its end is allowed (half-open range).
    async with SessionLocal() as session:
        session.add(
            make_appointment(status="BOOKED", start_hour=12, start_minute=45, end_hour=13, end_minute=45)
        )
        await session.flush()
        await session.commit()

    # The same time for another employee and an overlapping CANCELLED visit are allowed.
    async with SessionLocal() as session:
        session.add(make_appointment(employee_id=second_employee["id"], start_hour=10, end_hour=11))
        await session.flush()
        await session.commit()
    async with SessionLocal() as session:
        session.add(make_appointment(status="CANCELLED", start_hour=10, end_hour=11))
        await session.flush()
        await session.commit()

    # Overlapping the first visit only by its after-buffer ([10:00, 11:00) intersects [09:50, 11:15)).
    async with SessionLocal() as session:
        session.add(make_appointment(status="BOOKED", start_hour=10, end_hour=11))
        with pytest.raises(IntegrityError):
            await session.flush()
        await session.rollback()

    # Updates are checked against the exclusion constraint as well: moving the first visit to
    # [12:30, 13:30) overlaps the booked [12:45, 13:45) row.
    async with SessionLocal() as session:
        stored = await session.scalar(
            select(Appointment).where(
                Appointment.tenant_id == tenant.id, Appointment.id == uuid.UUID(first.json()["id"])
            )
        )
        assert stored is not None
        stored.starts_at = local_msk(target, 12, 30)
        stored.ends_at = local_msk(target, 13, 30)
        stored.blocked_start_at = local_msk(target, 12, 30)
        stored.blocked_end_at = local_msk(target, 13, 30)
        with pytest.raises(IntegrityError):
            await session.flush()
        await session.rollback()

    async with SessionLocal() as session:
        rows = (
            (await session.execute(select(Appointment).where(Appointment.tenant_id == tenant.id)))
            .scalars()
            .all()
        )
        assert sorted(row.status for row in rows) == [
            "BOOKED",
            "BOOKED",
            "BOOKED",
            "CANCELLED",
            "CONFIRMED",
        ]
        stored_first = next(row for row in rows if str(row.id) == first.json()["id"])
        assert stored_first.starts_at == local_msk(target, 10, 0)
