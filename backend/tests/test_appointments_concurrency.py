import asyncio
from datetime import timedelta

from tests.appointment_helpers import (
    bind_services,
    book,
    iso_local,
    local_msk,
    parse_dt,
    put_weekly,
    rule,
    setup_base,
    slot_starts,
)
from tests.helpers import (
    audit_actions,
    create_employee,
    new_client,
)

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


def _booking_payload(*, customer_id: str, service_id: str, employee_id: str, starts_at) -> dict:
    return {
        "customer_id": customer_id,
        "service_id": service_id,
        "employee_id": employee_id,
        "starts_at": starts_at if isinstance(starts_at, str) else iso_local(starts_at),
    }


async def test_concurrent_booking_same_slot_allows_only_one(client, tenant_factory):
    tenant = await tenant_factory()
    headers, employee, service, customer, target = await setup_base(client, tenant)

    payload = _booking_payload(
        customer_id=customer["id"],
        service_id=service["id"],
        employee_id=employee["id"],
        starts_at=local_msk(target, 10, 0),
    )
    responses = await _send_concurrently([("POST", "/api/v1/appointments", headers, payload)] * 4)
    statuses = sorted(response.status_code for response in responses)
    assert statuses == [201, 409, 409, 409], [response.text for response in responses]

    winner = next(response for response in responses if response.status_code == 201)
    winner_body = winner.json()
    assert winner_body["status"] == "BOOKED"
    assert parse_dt(winner_body["starts_at"]) == local_msk(target, 10, 0)

    conflicts = [response for response in responses if response.status_code == 409]
    for conflict in conflicts:
        error = conflict.json()["error"]
        assert error["code"] == "APPOINTMENT_SLOT_CONFLICT"
        assert error["details"]["employee_id"] == employee["id"]
        assert parse_dt(error["details"]["starts_at"]) == local_msk(target, 10, 0)
        assert parse_dt(error["details"]["ends_at"]) == local_msk(target, 11, 0)

    # Exactly one appointment, one event and one audit entry exist, and the slot stays blocked.
    listing = (await client.get("/api/v1/appointments", headers=headers)).json()
    assert listing["total"] == 1
    assert [item["id"] for item in listing["items"]] == [winner_body["id"]]
    events = (await client.get(f"/api/v1/appointments/{winner_body['id']}/events", headers=headers)).json()
    assert [event["type"] for event in events] == ["CREATED"]
    assert (await audit_actions(tenant.id)).count("APPOINTMENT_CREATED") == 1

    slots = await slot_starts(
        client, headers, service_id=service["id"], employee_id=employee["id"], day=target
    )
    assert slots == [local_msk(target, 11, 30) + timedelta(minutes=15 * i) for i in range(22)]


async def test_concurrent_overlapping_and_adjacent_requests(client, tenant_factory):
    tenant = await tenant_factory()
    headers, employee, service, customer, target = await setup_base(client, tenant)

    # Second employee: overlapping attempts (10:00 and 10:30 share the buffers) -> only one wins.
    overlapping_employee = await create_employee(
        client, headers, email="overlap@balance-crm.ru", first_name="Пересечение"
    )
    await bind_services(client, headers, overlapping_employee["id"], [service["id"]])
    await put_weekly(
        client, headers, overlapping_employee["id"], [rule(w, "09:00", "18:00") for w in range(7)]
    )
    overlap_specs: list[RequestSpec] = [
        (
            "POST",
            "/api/v1/appointments",
            headers,
            _booking_payload(
                customer_id=customer["id"],
                service_id=service["id"],
                employee_id=overlapping_employee["id"],
                starts_at=local_msk(target, hour, minute),
            ),
        )
        for hour, minute in ((10, 0), (10, 30))
    ]
    overlap_responses = await _send_concurrently(overlap_specs)
    assert sorted(response.status_code for response in overlap_responses) == [201, 409]
    conflict = next(response for response in overlap_responses if response.status_code == 409)
    assert conflict.json()["error"]["code"] == "APPOINTMENT_SLOT_CONFLICT"
    overlap_listing = (
        await client.get(
            "/api/v1/appointments",
            headers=headers,
            params={"employee_id": overlapping_employee["id"]},
        )
    ).json()
    assert overlap_listing["total"] == 1

    # Third employee: non-overlapping blocked windows (10:00 blocks [09:50, 11:15) and
    # 11:30 blocks [11:20, 12:45)) are both created concurrently.
    adjacent_employee = await create_employee(
        client, headers, email="adjacent@balance-crm.ru", first_name="Сосед"
    )
    await bind_services(client, headers, adjacent_employee["id"], [service["id"]])
    await put_weekly(client, headers, adjacent_employee["id"], [rule(w, "09:00", "18:00") for w in range(7)])
    adjacent_specs: list[RequestSpec] = [
        (
            "POST",
            "/api/v1/appointments",
            headers,
            _booking_payload(
                customer_id=customer["id"],
                service_id=service["id"],
                employee_id=adjacent_employee["id"],
                starts_at=local_msk(target, hour, minute),
            ),
        )
        for hour, minute in ((10, 0), (11, 30))
    ]
    adjacent_responses = await _send_concurrently(adjacent_specs)
    assert [response.status_code for response in adjacent_responses] == [201, 201], [
        response.text for response in adjacent_responses
    ]
    adjacent_listing = (
        await client.get(
            "/api/v1/appointments",
            headers=headers,
            params={"employee_id": adjacent_employee["id"]},
        )
    ).json()
    assert adjacent_listing["total"] == 2
    assert sorted(parse_dt(item["starts_at"]) for item in adjacent_listing["items"]) == [
        local_msk(target, 10, 0),
        local_msk(target, 11, 30),
    ]
    assert (await audit_actions(tenant.id)).count("APPOINTMENT_CREATED") == 3


async def test_concurrent_reschedule_conflicts_and_race_for_one_slot(client, tenant_factory):
    tenant = await tenant_factory()
    headers, employee, service, customer, target = await setup_base(client, tenant)

    async def book_at(hour: int) -> dict:
        response = await book(
            client,
            headers,
            customer_id=customer["id"],
            service_id=service["id"],
            employee_id=employee["id"],
            starts_at=local_msk(target, hour, 0),
        )
        assert response.status_code == 201, response.text
        return response.json()

    # Blocked windows: A [09:50, 11:15), B [11:50, 13:15), C [13:50, 15:15).
    appointment_a = await book_at(10)
    appointment_b = await book_at(12)
    appointment_c = await book_at(14)
    url_a = f"/api/v1/appointments/{appointment_a['id']}"
    url_b = f"/api/v1/appointments/{appointment_b['id']}"
    url_c = f"/api/v1/appointments/{appointment_c['id']}"

    async def detail(url: str) -> dict:
        response = await client.get(url, headers=headers)
        assert response.status_code == 200, response.text
        return response.json()

    async def events(url: str) -> list[dict]:
        response = await client.get(f"{url}/events", headers=headers)
        assert response.status_code == 200, response.text
        return response.json()

    # Both transfers target slot 14:00 occupied by C: both fail, nothing changes.
    to_14_00 = {"starts_at": iso_local(local_msk(target, 14, 0))}
    occupied_responses = await _send_concurrently(
        [
            ("PATCH", url_a, headers, to_14_00),
            ("PATCH", url_b, headers, to_14_00),
        ]
    )
    for response in occupied_responses:
        assert response.status_code == 409, response.text
        error = response.json()["error"]
        assert error["code"] == "APPOINTMENT_SLOT_CONFLICT"
        assert error["details"]["employee_id"] == employee["id"]
        assert parse_dt(error["details"]["starts_at"]) == local_msk(target, 14, 0)

    unchanged_a = await detail(url_a)
    unchanged_b = await detail(url_b)
    assert parse_dt(unchanged_a["starts_at"]) == local_msk(target, 10, 0)
    assert parse_dt(unchanged_b["starts_at"]) == local_msk(target, 12, 0)
    assert [event["type"] for event in await events(url_a)] == ["CREATED"]
    assert [event["type"] for event in await events(url_b)] == ["CREATED"]
    assert [event["type"] for event in await events(url_c)] == ["CREATED"]
    assert (await audit_actions(tenant.id)).count("APPOINTMENT_RESCHEDULED") == 0

    # Concurrent transfers of A and B into the same free slot 16:00: exactly one succeeds.
    to_16_00 = {"starts_at": iso_local(local_msk(target, 16, 0))}
    response_a, response_b = await _send_concurrently(
        [
            ("PATCH", url_a, headers, to_16_00),
            ("PATCH", url_b, headers, to_16_00),
        ]
    )
    assert sorted((response_a.status_code, response_b.status_code)) == [200, 409], (
        response_a.text,
        response_b.text,
    )

    winner_url, loser_url = (url_a, url_b) if response_a.status_code == 200 else (url_b, url_a)
    winner_original_start = local_msk(target, 10, 0) if winner_url == url_a else local_msk(target, 12, 0)
    loser_original_start = local_msk(target, 12, 0) if winner_url == url_a else local_msk(target, 10, 0)

    conflict = response_b if response_a.status_code == 200 else response_a
    assert conflict.json()["error"]["code"] == "APPOINTMENT_SLOT_CONFLICT"
    assert parse_dt(conflict.json()["error"]["details"]["starts_at"]) == local_msk(target, 16, 0)

    winner = await detail(winner_url)
    assert parse_dt(winner["starts_at"]) == local_msk(target, 16, 0)
    assert parse_dt(winner["ends_at"]) == local_msk(target, 17, 0)
    assert parse_dt(winner["blocked_start_at"]) == local_msk(target, 15, 50)
    assert parse_dt(winner["blocked_end_at"]) == local_msk(target, 17, 15)
    assert [event["type"] for event in await events(winner_url)] == ["CREATED", "RESCHEDULED"]

    loser = await detail(loser_url)
    assert parse_dt(loser["starts_at"]) == loser_original_start
    assert [event["type"] for event in await events(loser_url)] == ["CREATED"]

    # The winner's old slot is released; the loser's slot and the new slot stay blocked.
    slots = await slot_starts(
        client, headers, service_id=service["id"], employee_id=employee["id"], day=target
    )
    assert winner_original_start in slots
    assert loser_original_start not in slots
    assert local_msk(target, 15, 30) not in slots
    assert local_msk(target, 16, 0) not in slots

    assert (await audit_actions(tenant.id)).count("APPOINTMENT_CREATED") == 3
    assert (await audit_actions(tenant.id)).count("APPOINTMENT_RESCHEDULED") == 1
