"""Shared helpers for appointment API tests."""

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from tests.helpers import bearer, create_employee, login

MOSCOW = ZoneInfo("Europe/Moscow")


def moscow_today() -> date:
    return datetime.now(UTC).astimezone(MOSCOW).date()


def local_msk(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=MOSCOW).astimezone(UTC)


def iso_local(value: datetime) -> str:
    return value.astimezone(MOSCOW).isoformat()


def iso_z(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def parse_dt(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def rule(weekday: int, start: str, end: str, kind: str = "WORK") -> dict:
    return {"weekday": weekday, "start_time": start, "end_time": end, "kind": kind}


async def put_weekly(client, headers, employee_id: str, rules: list[dict]) -> dict:
    response = await client.put(
        f"/api/v1/employees/{employee_id}/schedule/weekly", headers=headers, json={"rules": rules}
    )
    assert response.status_code == 200, response.text
    return response.json()


async def create_service(
    client,
    headers,
    *,
    name: str = "Лечебный массаж",
    price_minor: int = 350000,
    duration_minutes: int = 60,
    buffer_before_minutes: int = 10,
    buffer_after_minutes: int = 15,
) -> dict:
    response = await client.post(
        "/api/v1/services",
        headers=headers,
        json={
            "name": name,
            "price_minor": price_minor,
            "duration_minutes": duration_minutes,
            "buffer_before_minutes": buffer_before_minutes,
            "buffer_after_minutes": buffer_after_minutes,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


async def bind_services(client, headers, employee_id: str, service_ids: list[str]) -> None:
    response = await client.put(
        f"/api/v1/employees/{employee_id}/services", headers=headers, json={"service_ids": service_ids}
    )
    assert response.status_code == 200, response.text


async def create_customer(
    client,
    headers,
    *,
    last_name: str = "Клиентов",
    first_name: str = "Иван",
    middle_name: str | None = "Петрович",
    phone: str = "+7 903 000-00-01",
    email: str = "client@example.com",
) -> dict:
    payload: dict = {
        "last_name": last_name,
        "first_name": first_name,
        "phone": phone,
        "email": email,
    }
    if middle_name is not None:
        payload["middle_name"] = middle_name
    response = await client.post("/api/v1/customers", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


async def book(
    client,
    headers,
    *,
    customer_id: str,
    service_id: str,
    employee_id: str,
    starts_at: datetime | str,
    discount: dict | None = None,
    client_comment: str | None = None,
    internal_note: str | None = None,
    extra: dict | None = None,
):
    payload: dict = {
        "customer_id": customer_id,
        "service_id": service_id,
        "employee_id": employee_id,
        "starts_at": starts_at if isinstance(starts_at, str) else iso_local(starts_at),
    }
    if discount is not None:
        payload["discount"] = discount
    if client_comment is not None:
        payload["client_comment"] = client_comment
    if internal_note is not None:
        payload["internal_note"] = internal_note
    if extra:
        payload.update(extra)
    return await client.post("/api/v1/appointments", headers=headers, json=payload)


async def setup_base(client, tenant):
    """Create a tenant baseline: employee, service, customer and a 7-day schedule."""
    headers = bearer((await login(client, tenant))["access_token"])
    employee = await create_employee(client, headers)
    service = await create_service(client, headers)
    await bind_services(client, headers, employee["id"], [service["id"]])
    customer = await create_customer(client, headers)
    await put_weekly(client, headers, employee["id"], [rule(w, "09:00", "18:00") for w in range(7)])
    target = moscow_today() + timedelta(days=10)
    return headers, employee, service, customer, target


async def slot_starts(client, headers, *, service_id: str, employee_id: str, day: date) -> list[datetime]:
    response = await client.get(
        "/api/v1/availability/slots",
        headers=headers,
        params={
            "service_id": service_id,
            "employee_id": employee_id,
            "date_from": day.isoformat(),
            "date_to": day.isoformat(),
        },
    )
    assert response.status_code == 200, response.text
    return [parse_dt(slot["start_at"]) for slot in response.json()["days"][0]["slots"]]
