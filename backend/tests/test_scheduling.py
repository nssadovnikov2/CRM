import uuid
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import event

from app.core.db import engine
from app.modules.scheduling import service as scheduling_service
from app.modules.scheduling.appointments_port import AppointmentWindow
from tests.helpers import (
    audit_actions,
    bearer,
    create_employee,
    create_employee_user,
    login,
    login_employee,
    new_client,
)

MOSCOW = ZoneInfo("Europe/Moscow")


def moscow_today() -> date:
    return datetime.now(UTC).astimezone(MOSCOW).date()


def local_msk(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=MOSCOW).astimezone(UTC)


def parse_dt(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def iso_z(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


async def _put_weekly(client, headers, employee_id: str, rules: list[dict]) -> dict:
    response = await client.put(
        f"/api/v1/employees/{employee_id}/schedule/weekly", headers=headers, json={"rules": rules}
    )
    assert response.status_code == 200, response.text
    return response.json()


def _rule(weekday: int, start: str, end: str, kind: str = "WORK") -> dict:
    return {"weekday": weekday, "start_time": start, "end_time": end, "kind": kind}


async def _setup_service_employee(
    client, headers, *, email: str = "olga@balance-crm.ru"
) -> tuple[dict, dict]:
    employee = await create_employee(client, headers, email=email)
    response = await client.post(
        "/api/v1/services",
        headers=headers,
        json={
            "name": "Лечебный массаж",
            "price_minor": 350000,
            "duration_minutes": 60,
            "buffer_before_minutes": 10,
            "buffer_after_minutes": 15,
        },
    )
    assert response.status_code == 201, response.text
    service = response.json()
    bind = await client.put(
        f"/api/v1/employees/{employee['id']}/services",
        headers=headers,
        json={"service_ids": [service["id"]]},
    )
    assert bind.status_code == 200, bind.text
    return employee, service


async def test_weekly_schedule_and_availability_slots(client, tenant_factory):
    tenant = await tenant_factory()
    headers = bearer((await login(client, tenant))["access_token"])
    employee, service = await _setup_service_employee(client, headers)

    target = moscow_today() + timedelta(days=10)
    weekday = target.weekday()
    other_weekday = (weekday + 1) % 7
    rules = [
        _rule(weekday, "09:00", "14:00"),
        _rule(weekday, "12:00", "13:00", "BREAK"),
        _rule(weekday, "15:00", "18:00"),
        _rule(other_weekday, "10:00", "13:00"),
    ]
    saved = await _put_weekly(client, headers, employee["id"], rules)
    assert len(saved) == 4
    assert all(item["start_time"].count(":") == 1 for item in saved)
    same_day = sorted(
        [item for item in saved if item["weekday"] == weekday], key=lambda item: item["start_time"]
    )
    assert [(item["start_time"], item["end_time"], item["kind"]) for item in same_day] == [
        ("09:00", "14:00", "WORK"),
        ("12:00", "13:00", "BREAK"),
        ("15:00", "18:00", "WORK"),
    ]

    schedule = await client.get(
        f"/api/v1/employees/{employee['id']}/schedule",
        headers=headers,
        params={"date_from": target.isoformat(), "date_to": target.isoformat()},
    )
    assert schedule.status_code == 200, schedule.text
    schedule_body = schedule.json()
    assert schedule_body["employee_id"] == employee["id"]
    assert len(schedule_body["weekly_rules"]) == 4
    assert schedule_body["overrides"] == []
    assert schedule_body["time_off"] == []
    assert schedule_body["weekly_rules"][0]["start_time"] == "09:00"

    availability = await client.get(
        "/api/v1/availability/slots",
        headers=headers,
        params={
            "service_id": service["id"],
            "employee_id": employee["id"],
            "date_from": target.isoformat(),
            "date_to": target.isoformat(),
        },
    )
    assert availability.status_code == 200, availability.text
    body = availability.json()
    assert body["timezone"] == "Europe/Moscow"
    assert body["service_id"] == service["id"]
    assert body["employee_id"] == employee["id"]
    assert [day["date"] for day in body["days"]] == [target.isoformat()]
    expected_minutes = [555, 570, 585, 600, 615, 630, 645, 915, 930, 945, 960, 975, 990, 1005]
    slots = body["days"][0]["slots"]
    assert len(slots) == len(expected_minutes)
    for slot, minutes in zip(slots, expected_minutes, strict=True):
        hours, mins = divmod(minutes, 60)
        expected_start = datetime.combine(target, time(hours, mins), tzinfo=MOSCOW).astimezone(UTC)
        assert parse_dt(slot["start_at"]) == expected_start
        assert parse_dt(slot["end_at"]) == expected_start + timedelta(minutes=60)
    assert parse_dt(slots[0]["start_at"]) == local_msk(target, 9, 15)
    assert parse_dt(slots[-1]["start_at"]) == local_msk(target, 16, 45)

    # Reordered and duplicated rules are a no-op: no new audit entry.
    noop = await _put_weekly(client, headers, employee["id"], list(reversed(rules)) + [rules[0]])
    assert len(noop) == 4
    actions = await audit_actions(tenant.id)
    assert actions.count("SCHEDULE_UPDATED") == 1

    invalid_rules = [
        [_rule(7, "09:00", "10:00")],
        [_rule(weekday, "10:00", "10:00")],
        [_rule(weekday, "11:00", "10:00")],
        [_rule(weekday, "09:00:30", "10:00")],
        [_rule(weekday, "09:00+03:00", "10:00")],
        [_rule(weekday, "09:00", "10:00", "OFF")],
        [{**_rule(weekday, "09:00", "10:00"), "employee_id": employee["id"]}],
    ]
    for invalid in invalid_rules:
        response = await client.put(
            f"/api/v1/employees/{employee['id']}/schedule/weekly",
            headers=headers,
            json={"rules": invalid},
        )
        assert response.status_code == 422, invalid
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"

    mass_assignment = await client.put(
        f"/api/v1/employees/{employee['id']}/schedule/weekly",
        headers=headers,
        json={"rules": [], "tenant_id": str(uuid.uuid4())},
    )
    assert mass_assignment.status_code == 422
    missing_rules = await client.put(
        f"/api/v1/employees/{employee['id']}/schedule/weekly", headers=headers, json={}
    )
    assert missing_rules.status_code == 422
    not_object = await client.put(
        f"/api/v1/employees/{employee['id']}/schedule/weekly", headers=headers, json=[]
    )
    assert not_object.status_code == 422

    # Invalid requests did not alter the saved schedule.
    unchanged = await client.get(f"/api/v1/employees/{employee['id']}/schedule", headers=headers)
    assert len(unchanged.json()["weekly_rules"]) == 4

    replacement = await _put_weekly(client, headers, employee["id"], [_rule(weekday, "10:00", "11:00")])
    assert len(replacement) == 1
    assert replacement[0]["start_time"] == "10:00"
    actions = await audit_actions(tenant.id)
    assert actions.count("SCHEDULE_UPDATED") == 2
    assert "EMPLOYEE_CREATED" in actions


async def test_schedule_overrides_time_off_and_priority(client, tenant_factory):
    tenant = await tenant_factory()
    headers = bearer((await login(client, tenant))["access_token"])
    employee, service = await _setup_service_employee(client, headers)

    target = moscow_today() + timedelta(days=11)
    weekly = await _put_weekly(client, headers, employee["id"], [_rule(target.weekday(), "09:00", "12:00")])
    assert len(weekly) == 1

    async def slots_for(day: date) -> list[dict]:
        response = await client.get(
            "/api/v1/availability/slots",
            headers=headers,
            params={
                "service_id": service["id"],
                "employee_id": employee["id"],
                "date_from": day.isoformat(),
                "date_to": day.isoformat(),
            },
        )
        assert response.status_code == 200, response.text
        return response.json()["days"][0]["slots"]

    weekly_slots = await slots_for(target)
    assert [parse_dt(item["start_at"]) for item in weekly_slots] == [
        local_msk(target, 9, 15),
        local_msk(target, 9, 30),
        local_msk(target, 9, 45),
        local_msk(target, 10, 0),
        local_msk(target, 10, 15),
        local_msk(target, 10, 30),
        local_msk(target, 10, 45),
    ]

    override_payload = {
        "kind": "CUSTOM_HOURS",
        "note": "  короткий день  ",
        "intervals": [
            {"start_time": "14:00", "end_time": "18:00", "kind": "WORK"},
            {"start_time": "15:00", "end_time": "16:00", "kind": "BREAK"},
        ],
    }
    override_url = f"/api/v1/employees/{employee['id']}/schedule/overrides/{target.isoformat()}"
    override = await client.put(override_url, headers=headers, json=override_payload)
    assert override.status_code == 200, override.text
    override_body = override.json()
    assert override_body["date"] == target.isoformat()
    assert override_body["kind"] == "CUSTOM_HOURS"
    assert override_body["note"] == "короткий день"
    assert override_body["intervals"] == [
        {"start_time": "14:00", "end_time": "18:00", "kind": "WORK"},
        {"start_time": "15:00", "end_time": "16:00", "kind": "BREAK"},
    ]

    custom_slots = await slots_for(target)
    assert [parse_dt(item["start_at"]) for item in custom_slots] == [
        local_msk(target, 16, 15),
        local_msk(target, 16, 30),
        local_msk(target, 16, 45),
    ]

    actions = await audit_actions(tenant.id)
    assert actions.count("SCHEDULE_UPDATED") == 2
    noop = await client.put(
        override_url,
        headers=headers,
        json={**override_payload, "intervals": list(reversed(override_payload["intervals"]))},
    )
    assert noop.status_code == 200
    assert (await audit_actions(tenant.id)).count("SCHEDULE_UPDATED") == 2

    # DAY_OFF wins over weekly rules and yields no slots.
    day_off = await client.put(
        override_url, headers=headers, json={"kind": "DAY_OFF", "note": "  Выходной  "}
    )
    assert day_off.status_code == 200, day_off.text
    assert day_off.json()["kind"] == "DAY_OFF"
    assert day_off.json()["note"] == "Выходной"
    assert day_off.json()["intervals"] == []
    assert await slots_for(target) == []
    assert (await audit_actions(tenant.id)).count("SCHEDULE_UPDATED") == 3

    next_day = target + timedelta(days=1)
    next_override = await client.put(
        f"/api/v1/employees/{employee['id']}/schedule/overrides/{next_day.isoformat()}",
        headers=headers,
        json={"kind": "DAY_OFF"},
    )
    assert next_override.status_code == 200
    assert next_override.json()["note"] is None

    filtered = await client.get(
        f"/api/v1/employees/{employee['id']}/schedule",
        headers=headers,
        params={"date_from": target.isoformat(), "date_to": next_day.isoformat()},
    )
    assert [item["date"] for item in filtered.json()["overrides"]] == [
        target.isoformat(),
        next_day.isoformat(),
    ]
    only_next = await client.get(
        f"/api/v1/employees/{employee['id']}/schedule",
        headers=headers,
        params={"date_from": next_day.isoformat()},
    )
    assert [item["date"] for item in only_next.json()["overrides"]] == [next_day.isoformat()]
    bad_range = await client.get(
        f"/api/v1/employees/{employee['id']}/schedule",
        headers=headers,
        params={"date_from": next_day.isoformat(), "date_to": target.isoformat()},
    )
    assert bad_range.status_code == 422
    assert bad_range.json()["error"]["details"]["fields"][0]["path"] == "date_from"

    invalid_overrides = [
        {"kind": "DAY_OFF", "intervals": [{"start_time": "09:00", "end_time": "10:00", "kind": "WORK"}]},
        {"kind": "CUSTOM_HOURS", "intervals": []},
        {
            "kind": "CUSTOM_HOURS",
            "intervals": [{"start_time": "09:00", "end_time": "10:00", "kind": "BREAK"}],
        },
        {"kind": "CUSTOM_HOURS", "intervals": [{"start_time": "10:00", "end_time": "09:00", "kind": "WORK"}]},
        {"kind": "DAY_OFF", "tenant_id": str(uuid.uuid4())},
        {"kind": "OFF"},
        {"kind": "DAY_OFF", "note": "x" * 501},
    ]
    for payload in invalid_overrides:
        response = await client.put(override_url, headers=headers, json=payload)
        assert response.status_code == 422, payload
    bad_date = await client.put(
        f"/api/v1/employees/{employee['id']}/schedule/overrides/not-a-date",
        headers=headers,
        json={"kind": "DAY_OFF"},
    )
    assert bad_date.status_code == 422

    # Time off overrides both the weekly schedule and a date override.
    time_off_response = await client.post(
        f"/api/v1/employees/{employee['id']}/time-off",
        headers=headers,
        json={
            "start_date": target.isoformat(),
            "end_date": (target + timedelta(days=2)).isoformat(),
            "reason": "  Отпуск  ",
        },
    )
    assert time_off_response.status_code == 201, time_off_response.text
    time_off = time_off_response.json()
    assert time_off["start_date"] == target.isoformat()
    assert time_off["end_date"] == (target + timedelta(days=2)).isoformat()
    assert time_off["reason"] == "Отпуск"
    assert time_off["created_at"]
    assert "TIME_OFF_CREATED" in await audit_actions(tenant.id)

    invalid_time_off = [
        {"start_date": (target + timedelta(days=1)).isoformat(), "end_date": target.isoformat()},
        {"start_date": target.isoformat(), "end_date": target.isoformat(), "employee_id": employee["id"]},
        {"start_date": target.isoformat(), "end_date": target.isoformat(), "reason": "x" * 501},
        {"start_date": "not-a-date", "end_date": target.isoformat()},
    ]
    for payload in invalid_time_off:
        response = await client.post(
            f"/api/v1/employees/{employee['id']}/time-off", headers=headers, json=payload
        )
        assert response.status_code == 422, payload

    assert await slots_for(target) == []
    assert await slots_for(next_day) == []

    time_off_list = await client.get(f"/api/v1/employees/{employee['id']}/time-off", headers=headers)
    assert [item["id"] for item in time_off_list.json()] == [time_off["id"]]
    overlap_start = await client.get(
        f"/api/v1/employees/{employee['id']}/time-off",
        headers=headers,
        params={"date_from": (target + timedelta(days=2)).isoformat()},
    )
    assert len(overlap_start.json()) == 1
    outside = await client.get(
        f"/api/v1/employees/{employee['id']}/time-off",
        headers=headers,
        params={"date_from": (target + timedelta(days=3)).isoformat()},
    )
    assert outside.json() == []
    before = await client.get(
        f"/api/v1/employees/{employee['id']}/time-off",
        headers=headers,
        params={"date_to": (target - timedelta(days=1)).isoformat()},
    )
    assert before.json() == []
    invalid_filter = await client.get(
        f"/api/v1/employees/{employee['id']}/time-off",
        headers=headers,
        params={"date_from": next_day.isoformat(), "date_to": target.isoformat()},
    )
    assert invalid_filter.status_code == 422

    schedule_with_off = await client.get(f"/api/v1/employees/{employee['id']}/schedule", headers=headers)
    assert [item["id"] for item in schedule_with_off.json()["time_off"]] == [time_off["id"]]

    # Deleting the override while time off covers the date is allowed; availability stays closed.
    delete_override = await client.delete(override_url, headers=headers)
    assert delete_override.status_code == 204
    missing_override = await client.delete(override_url, headers=headers)
    assert missing_override.status_code == 404
    assert await slots_for(target) == []
    remaining_overrides = await client.get(f"/api/v1/employees/{employee['id']}/schedule", headers=headers)
    assert [item["date"] for item in remaining_overrides.json()["overrides"]] == [next_day.isoformat()]

    delete_time_off = await client.delete(
        f"/api/v1/employees/{employee['id']}/time-off/{time_off['id']}", headers=headers
    )
    assert delete_time_off.status_code == 204
    assert "TIME_OFF_DELETED" in await audit_actions(tenant.id)
    restored = await slots_for(target)
    assert len(restored) == 7
    assert await slots_for(next_day) == []
    assert (await client.get(f"/api/v1/employees/{employee['id']}/time-off", headers=headers)).json() == []

    cleanup_override = await client.delete(
        f"/api/v1/employees/{employee['id']}/schedule/overrides/{next_day.isoformat()}",
        headers=headers,
    )
    assert cleanup_override.status_code == 204

    missing_employee_cases = [
        await client.get(f"/api/v1/employees/{uuid.uuid4()}/schedule", headers=headers),
        await client.put(
            f"/api/v1/employees/{uuid.uuid4()}/schedule/weekly", headers=headers, json={"rules": []}
        ),
        await client.put(
            f"/api/v1/employees/{uuid.uuid4()}/schedule/overrides/{target.isoformat()}",
            headers=headers,
            json={"kind": "DAY_OFF"},
        ),
        await client.delete(
            f"/api/v1/employees/{uuid.uuid4()}/schedule/overrides/{target.isoformat()}",
            headers=headers,
        ),
        await client.get(f"/api/v1/employees/{uuid.uuid4()}/time-off", headers=headers),
        await client.post(
            f"/api/v1/employees/{uuid.uuid4()}/time-off",
            headers=headers,
            json={"start_date": target.isoformat(), "end_date": target.isoformat()},
        ),
        await client.delete(f"/api/v1/employees/{uuid.uuid4()}/time-off/{uuid.uuid4()}", headers=headers),
    ]
    assert all(response.status_code == 404 for response in missing_employee_cases)
    missing_time_off = await client.delete(
        f"/api/v1/employees/{employee['id']}/time-off/{uuid.uuid4()}", headers=headers
    )
    assert missing_time_off.status_code == 404


async def test_availability_limits_and_errors(client, tenant_factory):
    tenant = await tenant_factory()
    headers = bearer((await login(client, tenant))["access_token"])
    employee, service = await _setup_service_employee(client, headers)
    today = moscow_today()
    all_days = [_rule(weekday, "09:00", "18:00") for weekday in range(7)]
    await _put_weekly(client, headers, employee["id"], all_days)

    async def request_slots(**params: str):
        query = {"service_id": service["id"], "employee_id": employee["id"]}
        query.update(params)
        return await client.get("/api/v1/availability/slots", headers=headers, params=query)

    too_long = await request_slots(
        date_from=today.isoformat(), date_to=(today + timedelta(days=31)).isoformat()
    )
    assert too_long.status_code == 422
    assert too_long.json()["error"]["code"] == "VALIDATION_ERROR"
    assert too_long.json()["error"]["details"]["fields"][0]["path"] == "date_to"

    reversed_range = await request_slots(
        date_from=(today + timedelta(days=5)).isoformat(), date_to=(today + timedelta(days=1)).isoformat()
    )
    assert reversed_range.status_code == 422
    assert reversed_range.json()["error"]["details"]["fields"][0]["path"] == "date_from"

    invalid_date = await request_slots(date_from="2026-13-40", date_to=today.isoformat())
    assert invalid_date.status_code == 422
    missing = await client.get(
        "/api/v1/availability/slots",
        headers=headers,
        params={"service_id": service["id"], "date_from": today.isoformat(), "date_to": today.isoformat()},
    )
    assert missing.status_code == 422

    update_limit = await client.patch(
        "/api/v1/tenant", headers=headers, json={"max_advance_days": 3, "min_lead_minutes": 0}
    )
    assert update_limit.status_code == 200, update_limit.text
    limited = await request_slots(
        date_from=(today - timedelta(days=1)).isoformat(),
        date_to=(today + timedelta(days=10)).isoformat(),
    )
    assert limited.status_code == 200, limited.text
    assert [day["date"] for day in limited.json()["days"]] == [
        (today + timedelta(days=offset)).isoformat() for offset in range(4)
    ]
    beyond = await request_slots(
        date_from=(today + timedelta(days=5)).isoformat(),
        date_to=(today + timedelta(days=6)).isoformat(),
    )
    assert beyond.status_code == 200
    assert beyond.json()["days"] == []

    unknown_service = await client.get(
        "/api/v1/availability/slots",
        headers=headers,
        params={
            "service_id": str(uuid.uuid4()),
            "employee_id": employee["id"],
            "date_from": today.isoformat(),
            "date_to": today.isoformat(),
        },
    )
    assert unknown_service.status_code == 404
    unknown_employee = await client.get(
        "/api/v1/availability/slots",
        headers=headers,
        params={
            "service_id": service["id"],
            "employee_id": str(uuid.uuid4()),
            "date_from": today.isoformat(),
            "date_to": today.isoformat(),
        },
    )
    assert unknown_employee.status_code == 404

    second_service = (
        await client.post(
            "/api/v1/services",
            headers=headers,
            json={"name": "Спортивный массаж", "price_minor": 400000, "duration_minutes": 60},
        )
    ).json()
    unbound = await client.get(
        "/api/v1/availability/slots",
        headers=headers,
        params={
            "service_id": second_service["id"],
            "employee_id": employee["id"],
            "date_from": today.isoformat(),
            "date_to": today.isoformat(),
        },
    )
    assert unbound.status_code == 422
    assert unbound.json()["error"]["code"] == "SERVICE_NOT_AVAILABLE_FOR_EMPLOYEE"

    second_employee = await create_employee(client, headers, email="second@balance-crm.ru")
    await client.put(
        f"/api/v1/employees/{second_employee['id']}/services",
        headers=headers,
        json={"service_ids": [service["id"]]},
    )
    deactivate_employee = await client.patch(
        f"/api/v1/employees/{second_employee['id']}", headers=headers, json={"status": "INACTIVE"}
    )
    assert deactivate_employee.status_code == 200
    inactive_employee = await request_slots(
        employee_id=second_employee["id"], date_from=today.isoformat(), date_to=today.isoformat()
    )
    assert inactive_employee.status_code == 422
    assert inactive_employee.json()["error"]["code"] == "SERVICE_NOT_AVAILABLE_FOR_EMPLOYEE"

    deactivate_service = await client.patch(
        f"/api/v1/services/{service['id']}", headers=headers, json={"is_active": False}
    )
    assert deactivate_service.status_code == 200
    inactive_service = await request_slots(date_from=today.isoformat(), date_to=today.isoformat())
    assert inactive_service.status_code == 422
    assert inactive_service.json()["error"]["code"] == "SERVICE_NOT_AVAILABLE_FOR_EMPLOYEE"
    await client.patch(f"/api/v1/services/{service['id']}", headers=headers, json={"is_active": True})
    active_again = await request_slots(date_from=today.isoformat(), date_to=today.isoformat())
    assert active_again.status_code == 200


async def test_availability_query_count_does_not_grow_with_range(client, tenant_factory):
    tenant = await tenant_factory()
    headers = bearer((await login(client, tenant))["access_token"])
    employee, service = await _setup_service_employee(client, headers)
    today = moscow_today()
    all_days = [_rule(weekday, "09:00", "18:00") for weekday in range(7)]
    await _put_weekly(client, headers, employee["id"], all_days)

    statements: list[str] = []

    def handler(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", handler)
    try:
        one_day = await client.get(
            "/api/v1/availability/slots",
            headers=headers,
            params={
                "service_id": service["id"],
                "employee_id": employee["id"],
                "date_from": today.isoformat(),
                "date_to": today.isoformat(),
            },
        )
        one_day_count = len(statements)
        assert one_day.status_code == 200

        statements.clear()
        month = await client.get(
            "/api/v1/availability/slots",
            headers=headers,
            params={
                "service_id": service["id"],
                "employee_id": employee["id"],
                "date_from": today.isoformat(),
                "date_to": (today + timedelta(days=30)).isoformat(),
            },
        )
        month_count = len(statements)
        assert month.status_code == 200
        assert len(month.json()["days"]) == 31
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", handler)

    # Query count is constant for 1 and 31 days: schedules, overrides and busy intervals are batched.
    assert one_day_count == month_count
    assert month_count <= 15


async def test_schedule_rbac_for_employee_and_customer(client, tenant_factory):
    tenant = await tenant_factory()
    admin_headers = bearer((await login(client, tenant))["access_token"])
    employee_one, _ = await create_employee_user(client, admin_headers)
    employee_two = await create_employee(
        client, admin_headers, first_name="Второй", last_name="Мастеров", email="second@balance-crm.ru"
    )
    service = (
        await client.post(
            "/api/v1/services",
            headers=admin_headers,
            json={"name": "Массаж", "price_minor": 300000, "duration_minutes": 60},
        )
    ).json()
    await client.put(
        f"/api/v1/employees/{employee_one['id']}/services",
        headers=admin_headers,
        json={"service_ids": [service["id"]]},
    )
    today = moscow_today()
    target = today + timedelta(days=5)
    await _put_weekly(client, admin_headers, employee_one["id"], [_rule(0, "09:00", "18:00")])
    await client.put(
        f"/api/v1/employees/{employee_one['id']}/schedule/overrides/{target.isoformat()}",
        headers=admin_headers,
        json={"kind": "DAY_OFF"},
    )
    time_off = (
        await client.post(
            f"/api/v1/employees/{employee_one['id']}/time-off",
            headers=admin_headers,
            json={
                "start_date": (target + timedelta(days=1)).isoformat(),
                "end_date": (target + timedelta(days=1)).isoformat(),
            },
        )
    ).json()

    employee_client, employee_headers = await login_employee()

    async def availability(employee_id: str):
        return await employee_client.get(
            "/api/v1/availability/slots",
            headers=employee_headers,
            params={
                "service_id": service["id"],
                "employee_id": employee_id,
                "date_from": target.isoformat(),
                "date_to": target.isoformat(),
            },
        )

    own_schedule = await employee_client.get(
        f"/api/v1/employees/{employee_one['id']}/schedule", headers=employee_headers
    )
    assert own_schedule.status_code == 200
    assert (
        await employee_client.get(
            f"/api/v1/employees/{employee_one['id']}/time-off", headers=employee_headers
        )
    ).status_code == 200
    assert (await availability(employee_one["id"])).status_code == 200
    assert (await availability(employee_two["id"])).status_code == 403

    forbidden_get = [
        await employee_client.get(
            f"/api/v1/employees/{employee_two['id']}/schedule", headers=employee_headers
        ),
        await employee_client.get(
            f"/api/v1/employees/{employee_two['id']}/time-off", headers=employee_headers
        ),
        await employee_client.get(f"/api/v1/employees/{uuid.uuid4()}/schedule", headers=employee_headers),
    ]
    assert all(response.status_code == 403 for response in forbidden_get)

    forbidden_mutations = [
        await employee_client.put(
            f"/api/v1/employees/{employee_one['id']}/schedule/weekly",
            headers=employee_headers,
            json={"rules": []},
        ),
        await employee_client.put(
            f"/api/v1/employees/{employee_one['id']}/schedule/overrides/{target.isoformat()}",
            headers=employee_headers,
            json={"kind": "DAY_OFF"},
        ),
        await employee_client.delete(
            f"/api/v1/employees/{employee_one['id']}/schedule/overrides/{target.isoformat()}",
            headers=employee_headers,
        ),
        await employee_client.post(
            f"/api/v1/employees/{employee_one['id']}/time-off",
            headers=employee_headers,
            json={
                "start_date": target.isoformat(),
                "end_date": target.isoformat(),
            },
        ),
        await employee_client.delete(
            f"/api/v1/employees/{employee_one['id']}/time-off/{time_off['id']}",
            headers=employee_headers,
        ),
    ]
    assert all(response.status_code == 403 for response in forbidden_mutations)
    await employee_client.aclose()

    customer = (
        await client.post(
            "/api/v1/customers",
            headers=admin_headers,
            json={"last_name": "Клиентов", "first_name": "Клиент", "phone": "+7 903 000-00-01"},
        )
    ).json()
    customer_user = await client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={
            "email": "customer@balance-crm.ru",
            "full_name": "Клиент Клиентов",
            "password": "customer12345",
            "role": "CUSTOMER",
            "customer_id": customer["id"],
        },
    )
    assert customer_user.status_code == 201, customer_user.text

    customer_client = new_client()
    login_response = await customer_client.post(
        "/api/v1/auth/login",
        json={"email": "customer@balance-crm.ru", "password": "customer12345"},
    )
    assert login_response.status_code == 200, login_response.text
    customer_headers = bearer(login_response.json()["access_token"])
    assert (
        await customer_client.get(
            f"/api/v1/employees/{employee_one['id']}/schedule", headers=customer_headers
        )
    ).status_code == 403
    assert (
        await customer_client.get(
            "/api/v1/availability/slots",
            headers=customer_headers,
            params={
                "service_id": service["id"],
                "employee_id": employee_one["id"],
                "date_from": target.isoformat(),
                "date_to": target.isoformat(),
            },
        )
    ).status_code == 403
    await customer_client.aclose()

    admin_other = await client.get(f"/api/v1/employees/{employee_two['id']}/schedule", headers=admin_headers)
    assert admin_other.status_code == 200


async def test_schedule_tenant_isolation(client, tenant_factory, other_tenant_factory):
    tenant_a = await tenant_factory()
    tenant_b = await other_tenant_factory()
    headers_a = bearer((await login(client, tenant_a))["access_token"])
    employee_a, service_a = await _setup_service_employee(client, headers_a)
    target = moscow_today() + timedelta(days=20)
    await _put_weekly(client, headers_a, employee_a["id"], [_rule(target.weekday(), "09:00", "18:00")])
    await client.put(
        f"/api/v1/employees/{employee_a['id']}/schedule/overrides/{target.isoformat()}",
        headers=headers_a,
        json={"kind": "DAY_OFF"},
    )
    time_off = (
        await client.post(
            f"/api/v1/employees/{employee_a['id']}/time-off",
            headers=headers_a,
            json={
                "start_date": (target + timedelta(days=1)).isoformat(),
                "end_date": (target + timedelta(days=1)).isoformat(),
            },
        )
    ).json()

    other_client = new_client()
    headers_b = bearer((await login(other_client, tenant_b))["access_token"])
    employee_b = await create_employee(other_client, headers_b, email="b@other-studio.ru")
    service_response = await other_client.post(
        "/api/v1/services",
        headers=headers_b,
        json={"name": "Услуга B", "price_minor": 100000, "duration_minutes": 60},
    )
    assert service_response.status_code == 201, service_response.text
    service_b = service_response.json()

    base = f"/api/v1/employees/{employee_a['id']}"
    forbidden = [
        await other_client.get(f"{base}/schedule", headers=headers_b),
        await other_client.put(f"{base}/schedule/weekly", headers=headers_b, json={"rules": []}),
        await other_client.put(
            f"{base}/schedule/overrides/{target.isoformat()}",
            headers=headers_b,
            json={"kind": "DAY_OFF"},
        ),
        await other_client.delete(f"{base}/schedule/overrides/{target.isoformat()}", headers=headers_b),
        await other_client.get(f"{base}/time-off", headers=headers_b),
        await other_client.post(
            f"{base}/time-off",
            headers=headers_b,
            json={
                "start_date": target.isoformat(),
                "end_date": target.isoformat(),
            },
        ),
        await other_client.delete(f"{base}/time-off/{time_off['id']}", headers=headers_b),
        await other_client.get(f"/api/v1/employees/{uuid.uuid4()}/schedule", headers=headers_b),
        await other_client.delete(
            f"/api/v1/employees/{employee_b['id']}/time-off/{time_off['id']}", headers=headers_b
        ),
    ]
    assert all(response.status_code == 404 for response in forbidden)

    def availability_params(service_id: str, employee_id: str) -> dict:
        return {
            "service_id": service_id,
            "employee_id": employee_id,
            "date_from": target.isoformat(),
            "date_to": target.isoformat(),
        }

    foreign_service = await other_client.get(
        "/api/v1/availability/slots",
        headers=headers_b,
        params=availability_params(service_a["id"], employee_b["id"]),
    )
    foreign_employee = await other_client.get(
        "/api/v1/availability/slots",
        headers=headers_b,
        params=availability_params(service_b["id"], employee_a["id"]),
    )
    foreign_both = await other_client.get(
        "/api/v1/availability/slots",
        headers=headers_b,
        params=availability_params(service_a["id"], employee_a["id"]),
    )
    assert foreign_service.status_code == 404
    assert foreign_employee.status_code == 404
    assert foreign_both.status_code == 404

    reverse = await client.get(
        "/api/v1/availability/slots",
        headers=headers_a,
        params=availability_params(service_b["id"], employee_a["id"]),
    )
    assert reverse.status_code == 404
    reverse_schedule = await client.get(f"/api/v1/employees/{employee_b['id']}/schedule", headers=headers_a)
    assert reverse_schedule.status_code == 404

    own = await client.get(f"{base}/schedule", headers=headers_a)
    assert own.status_code == 200
    assert len(own.json()["weekly_rules"]) == 1
    assert [item["date"] for item in own.json()["overrides"]] == [target.isoformat()]
    assert [item["id"] for item in own.json()["time_off"]] == [time_off["id"]]
    await other_client.aclose()


async def test_schedule_changes_conflict_with_active_appointments(client, tenant_factory, monkeypatch):
    tenant = await tenant_factory()
    headers = bearer((await login(client, tenant))["access_token"])
    employee = await create_employee(client, headers)

    today = moscow_today()
    days_ahead = (0 - today.weekday()) % 7 or 7
    monday = today + timedelta(days=days_ahead)
    assert monday.weekday() == 0

    await _put_weekly(client, headers, employee["id"], [_rule(0, "09:00", "18:00")])
    audit_before = await audit_actions(tenant.id)
    assert audit_before.count("SCHEDULE_UPDATED") == 1

    appointments: list[AppointmentWindow] = []
    calls: list[tuple[uuid.UUID, uuid.UUID, datetime]] = []

    async def fake_loader(session, *, tenant_id, employee_id, now):
        calls.append((tenant_id, employee_id, now))
        return list(appointments)

    monkeypatch.setattr(scheduling_service, "load_future_active_appointments", fake_loader)

    customer_id = uuid.uuid4()
    service_id = uuid.uuid4()
    appointment = AppointmentWindow(
        id=uuid.uuid4(),
        customer_id=customer_id,
        service_id=service_id,
        status="BOOKED",
        starts_at=local_msk(monday, 10, 0),
        ends_at=local_msk(monday, 11, 0),
        blocked_start_at=local_msk(monday, 10, 0),
        blocked_end_at=local_msk(monday, 11, 0),
    )
    appointments.append(appointment)

    async def put_weekly(rules: list[dict]):
        return await client.put(
            f"/api/v1/employees/{employee['id']}/schedule/weekly",
            headers=headers,
            json={"rules": rules},
        )

    conflict = await put_weekly([_rule(1, "09:00", "18:00")])
    assert conflict.status_code == 409, conflict.text
    error = conflict.json()["error"]
    assert error["code"] == "SCHEDULE_CONFLICTS_WITH_APPOINTMENTS"
    assert error["details"]["appointments"] == [
        {
            "id": str(appointment.id),
            "customer_id": str(customer_id),
            "service_id": str(service_id),
            "status": "BOOKED",
            "starts_at": iso_z(appointment.starts_at),
            "ends_at": iso_z(appointment.ends_at),
            "blocked_start_at": iso_z(appointment.blocked_start_at),
            "blocked_end_at": iso_z(appointment.blocked_end_at),
        }
    ]
    assert calls
    assert calls[-1][0] == tenant.id
    assert calls[-1][1] == uuid.UUID(employee["id"])
    assert calls[-1][2].tzinfo is not None

    unchanged = await client.get(f"/api/v1/employees/{employee['id']}/schedule", headers=headers)
    assert [rule["weekday"] for rule in unchanged.json()["weekly_rules"]] == [0]
    assert (await audit_actions(tenant.id)).count("SCHEDULE_UPDATED") == 1

    too_short = await put_weekly([_rule(0, "09:00", "10:30")])
    assert too_short.status_code == 409
    fits_exactly = await put_weekly([_rule(0, "09:00", "11:00")])
    assert fits_exactly.status_code == 200, fits_exactly.text
    assert (await audit_actions(tenant.id)).count("SCHEDULE_UPDATED") == 2
    await _put_weekly(client, headers, employee["id"], [_rule(0, "09:00", "18:00")])

    override_url = f"/api/v1/employees/{employee['id']}/schedule/overrides/{monday.isoformat()}"

    async def put_override(payload: dict):
        return await client.put(override_url, headers=headers, json=payload)

    override_conflicts = [
        await put_override({"kind": "DAY_OFF"}),
        await put_override(
            {
                "kind": "CUSTOM_HOURS",
                "intervals": [{"start_time": "09:00", "end_time": "10:30", "kind": "WORK"}],
            }
        ),
        await put_override(
            {
                "kind": "CUSTOM_HOURS",
                "intervals": [{"start_time": "11:00", "end_time": "18:00", "kind": "WORK"}],
            }
        ),
    ]
    assert all(response.status_code == 409 for response in override_conflicts)
    override_fits = await put_override(
        {
            "kind": "CUSTOM_HOURS",
            "intervals": [{"start_time": "09:00", "end_time": "11:00", "kind": "WORK"}],
        }
    )
    assert override_fits.status_code == 200, override_fits.text

    # Weekly change skips the date because an override takes precedence there.
    weekly_while_override = await put_weekly([_rule(1, "09:00", "18:00")])
    assert weekly_while_override.status_code == 200, weekly_while_override.text
    count_before = (await audit_actions(tenant.id)).count("SCHEDULE_UPDATED")

    # Removing the override falls back to weekly rules (Tuesday only) and now breaks Monday's visit.
    delete_blocked = await client.delete(override_url, headers=headers)
    assert delete_blocked.status_code == 409
    assert delete_blocked.json()["error"]["code"] == "SCHEDULE_CONFLICTS_WITH_APPOINTMENTS"
    assert (await audit_actions(tenant.id)).count("SCHEDULE_UPDATED") == count_before
    still_there = await client.get(f"/api/v1/employees/{employee['id']}/schedule", headers=headers)
    assert [item["date"] for item in still_there.json()["overrides"]] == [monday.isoformat()]

    # Restore Monday weekly hours, then deletion is safe.
    restored_weekly = await put_weekly([_rule(0, "09:00", "18:00")])
    assert restored_weekly.status_code == 200
    delete_ok = await client.delete(override_url, headers=headers)
    assert delete_ok.status_code == 204
    assert (await audit_actions(tenant.id)).count("SCHEDULE_UPDATED") == count_before + 2

    time_off_url = f"/api/v1/employees/{employee['id']}/time-off"
    blocked_time_off = await client.post(
        time_off_url,
        headers=headers,
        json={"start_date": monday.isoformat(), "end_date": monday.isoformat()},
    )
    assert blocked_time_off.status_code == 409
    assert blocked_time_off.json()["error"]["details"]["appointments"][0]["id"] == str(appointment.id)
    assert (await client.get(time_off_url, headers=headers)).json() == []

    free_time_off = await client.post(
        time_off_url,
        headers=headers,
        json={
            "start_date": (monday + timedelta(days=1)).isoformat(),
            "end_date": (monday + timedelta(days=2)).isoformat(),
        },
    )
    assert free_time_off.status_code == 201, free_time_off.text
    deleted_time_off = await client.delete(f"{time_off_url}/{free_time_off.json()['id']}", headers=headers)
    assert deleted_time_off.status_code == 204

    # 22:30 UTC on Sunday is already Monday 01:30 in Moscow; the conflict is by local date.
    boundary_appointment = AppointmentWindow(
        id=uuid.uuid4(),
        customer_id=uuid.uuid4(),
        service_id=uuid.uuid4(),
        status="CONFIRMED",
        starts_at=local_msk(monday, 1, 30),
        ends_at=local_msk(monday, 2, 30),
        blocked_start_at=local_msk(monday, 1, 30),
        blocked_end_at=local_msk(monday, 2, 30),
    )
    assert boundary_appointment.starts_at.astimezone(UTC).date() == monday - timedelta(days=1)
    appointments[:] = [boundary_appointment]
    fits_boundary = await put_weekly([_rule(0, "00:00", "03:00")])
    assert fits_boundary.status_code == 200, fits_boundary.text
    wrong_day = await put_weekly([_rule(6, "00:00", "03:00")])
    assert wrong_day.status_code == 409
    assert wrong_day.json()["error"]["details"]["appointments"][0]["id"] == str(boundary_appointment.id)
    restored_boundary = await put_weekly([_rule(0, "00:00", "03:00")])
    assert restored_boundary.status_code == 200
