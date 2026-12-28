import uuid

from tests.helpers import (
    audit_actions,
    bearer,
    create_employee,
    create_employee_user,
    login,
    login_employee,
    new_client,
)


async def _service(client, headers, name="Лечебный массаж", price_minor=300000, duration_minutes=60) -> dict:
    response = await client.post(
        "/api/v1/services",
        headers=headers,
        json={"name": name, "price_minor": price_minor, "duration_minutes": duration_minutes},
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_employee_crud_service_binding_and_access(client, tenant_factory):
    tenant = await tenant_factory()
    headers = bearer((await login(client, tenant))["access_token"])
    service_one = await _service(client, headers)
    service_two = await _service(
        client, headers, name="Спортивный массаж", price_minor=400000, duration_minutes=75
    )

    created = await client.post(
        "/api/v1/employees",
        headers=headers,
        json={
            "last_name": "  Соколова ",
            "first_name": "Анна",
            "middle_name": "  ",
            "phone": " +7 999 222-33-44 ",
            "email": "ANNA@Example.com",
            "specializations": ["  ЛФК ", "ЛФК", "Спортивный массаж"],
            "bio": "  опыт 5 лет  ",
            "color": "#10b981",
        },
    )
    assert created.status_code == 201, created.text
    employee = created.json()
    assert employee["last_name"] == "Соколова"
    assert employee["middle_name"] is None
    assert employee["phone"] == "+7 999 222-33-44"
    assert employee["email"] == "anna@example.com"
    assert employee["specializations"] == ["ЛФК", "Спортивный массаж"]
    assert employee["bio"] == "опыт 5 лет"
    assert employee["color"] == "#10B981"
    assert employee["status"] == "ACTIVE"
    assert employee["service_ids"] == []
    assert employee["services"] == []
    assert employee["access"] is None
    employee_id = employee["id"]

    invalid_payloads = [
        {"last_name": "  ", "first_name": "Анна"},
        {"last_name": "Соколова", "first_name": "Анна", "email": "not-an-email"},
        {"last_name": "Соколова", "first_name": "Анна", "color": "green"},
        {"last_name": "Соколова", "first_name": "Анна", "status": "ARCHIVED"},
        {"last_name": "Соколова", "first_name": "Анна", "specializations": ["  "]},
        {"last_name": "Соколова", "first_name": "Анна", "phone": "abc"},
    ]
    for payload in invalid_payloads:
        response = await client.post("/api/v1/employees", headers=headers, json=payload)
        assert response.status_code == 422, payload

    mass_assignment = await client.post(
        "/api/v1/employees",
        headers=headers,
        json={
            "last_name": "Взлом",
            "first_name": "Полей",
            "tenant_id": str(uuid.uuid4()),
        },
    )
    assert mass_assignment.status_code == 422

    bound = await client.put(
        f"/api/v1/employees/{employee_id}/services",
        headers=headers,
        json={"service_ids": [service_one["id"], service_two["id"], service_one["id"]]},
    )
    assert bound.status_code == 200, bound.text
    assert bound.json()["service_ids"] == [service_one["id"], service_two["id"]]
    assert {item["name"] for item in bound.json()["services"]} == {"Лечебный массаж", "Спортивный массаж"}
    assert bound.json()["services"][0]["price_minor"] in (300000, 400000)

    second = await create_employee(
        client, headers, first_name="Пётр", last_name="Мастеров", email="petr@balance-crm.ru"
    )
    await client.put(
        f"/api/v1/employees/{second['id']}/services",
        headers=headers,
        json={"service_ids": [service_one["id"]]},
    )

    by_service = await client.get(f"/api/v1/employees?service_id={service_one['id']}", headers=headers)
    assert by_service.status_code == 200
    assert by_service.json()["total"] == 2
    only_two = await client.get(f"/api/v1/employees?service_id={service_two['id']}", headers=headers)
    assert [item["id"] for item in only_two.json()["items"]] == [employee_id]

    by_search = await client.get("/api/v1/employees?q=пётр", headers=headers)
    assert [item["id"] for item in by_search.json()["items"]] == [second["id"]]
    by_phone = await client.get("/api/v1/employees?q=222-33-44", headers=headers)
    assert [item["id"] for item in by_phone.json()["items"]] == [employee_id]

    bad_bind = await client.put(
        f"/api/v1/employees/{employee_id}/services",
        headers=headers,
        json={"service_ids": [str(uuid.uuid4())]},
    )
    assert bad_bind.status_code == 422
    assert bad_bind.json()["error"]["details"]["fields"][0]["path"] == "service_ids"

    # Link a system account to the employee profile.
    account = await client.post(
        "/api/v1/users",
        headers=headers,
        json={
            "email": "anna.user@balance-crm.ru",
            "full_name": "Соколова Анна",
            "password": "employee12345",
            "role": "EMPLOYEE",
            "employee_id": employee_id,
        },
    )
    assert account.status_code == 201, account.text
    account_body = account.json()

    detail = await client.get(f"/api/v1/employees/{employee_id}", headers=headers)
    assert detail.status_code == 200
    detail_body = detail.json()
    assert detail_body["access"] == {
        "membership_id": account_body["membership_id"],
        "user_id": account_body["id"],
        "email": "anna.user@balance-crm.ru",
        "full_name": "Соколова Анна",
        "is_active": True,
    }

    duplicate_link = await client.post(
        "/api/v1/users",
        headers=headers,
        json={
            "email": "second.anna@balance-crm.ru",
            "full_name": "Вторая Анна",
            "password": "employee12345",
            "role": "EMPLOYEE",
            "employee_id": employee_id,
        },
    )
    assert duplicate_link.status_code == 409
    assert duplicate_link.json()["error"]["code"] == "LINKED_ACCOUNT_EXISTS"

    updated = await client.patch(
        f"/api/v1/employees/{employee_id}",
        headers=headers,
        json={
            "middle_name": "Игоревна",
            "phone": None,
            "specializations": [],
            "status": "INACTIVE",
            "color": "#000000",
        },
    )
    assert updated.status_code == 200, updated.text
    body = updated.json()
    assert body["middle_name"] == "Игоревна"
    assert body["phone"] is None
    assert body["specializations"] == []
    assert body["status"] == "INACTIVE"
    assert body["color"] == "#000000"
    assert body["access"]["is_active"] is True

    null_last_name = await client.patch(
        f"/api/v1/employees/{employee_id}", headers=headers, json={"last_name": None}
    )
    assert null_last_name.status_code == 422
    null_status = await client.patch(
        f"/api/v1/employees/{employee_id}", headers=headers, json={"status": None}
    )
    assert null_status.status_code == 422

    inactive_filter = await client.get("/api/v1/employees?status=INACTIVE", headers=headers)
    assert [item["id"] for item in inactive_filter.json()["items"]] == [employee_id]

    # Deactivating the linked account is reflected in the employee card.
    await client.patch(f"/api/v1/users/{account_body['id']}", headers=headers, json={"is_active": False})
    detail_after = await client.get(f"/api/v1/employees/{employee_id}", headers=headers)
    assert detail_after.json()["access"]["is_active"] is False

    actions = await audit_actions(tenant.id)
    assert actions.count("EMPLOYEE_CREATED") >= 2
    assert actions.count("EMPLOYEE_UPDATED") >= 2


async def test_employee_rbac_self_scope(client, tenant_factory):
    tenant = await tenant_factory()
    headers = bearer((await login(client, tenant))["access_token"])
    employee_one, _ = await create_employee_user(client, headers, email="emp1@balance-crm.ru")
    employee_two = await create_employee(
        client, headers, first_name="Второй", last_name="Сотрудник", email="emp2@balance-crm.ru"
    )
    service = await _service(client, headers)
    await client.put(
        f"/api/v1/employees/{employee_one['id']}/services",
        headers=headers,
        json={"service_ids": [service["id"]]},
    )

    employee_client, employee_headers = await login_employee("emp1@balance-crm.ru")
    listing = await employee_client.get("/api/v1/employees", headers=employee_headers)
    assert listing.status_code == 200
    assert listing.json()["total"] == 1
    assert [item["id"] for item in listing.json()["items"]] == [employee_one["id"]]

    own = await employee_client.get(f"/api/v1/employees/{employee_one['id']}", headers=employee_headers)
    assert own.status_code == 200
    assert own.json()["access"]["email"] == "emp1@balance-crm.ru"

    other = await employee_client.get(f"/api/v1/employees/{employee_two['id']}", headers=employee_headers)
    assert other.status_code == 403
    assert other.json()["error"]["code"] == "FORBIDDEN"

    random = await employee_client.get(f"/api/v1/employees/{uuid.uuid4()}", headers=employee_headers)
    assert random.status_code == 403

    forbidden_create = await employee_client.post(
        "/api/v1/employees",
        headers=employee_headers,
        json={"last_name": "Нельзя", "first_name": "Создать"},
    )
    assert forbidden_create.status_code == 403
    forbidden_patch = await employee_client.patch(
        f"/api/v1/employees/{employee_one['id']}", headers=employee_headers, json={"bio": "Нельзя"}
    )
    assert forbidden_patch.status_code == 403
    forbidden_services = await employee_client.put(
        f"/api/v1/employees/{employee_one['id']}/services",
        headers=employee_headers,
        json={"service_ids": []},
    )
    assert forbidden_services.status_code == 403
    await employee_client.aclose()


async def test_employee_tenant_isolation_and_membership_links(client, tenant_factory, other_tenant_factory):
    tenant_a = await tenant_factory()
    tenant_b = await other_tenant_factory()
    headers_a = bearer((await login(client, tenant_a))["access_token"])
    employee_a = await create_employee(client, headers_a)
    service_a = await _service(client, headers_a)
    customer_a = (
        await client.post(
            "/api/v1/customers",
            headers=headers_a,
            json={"last_name": "Клиент", "first_name": "ТенантаА", "phone": "+7 902 000-00-01"},
        )
    ).json()

    other_client = new_client()
    async with other_client:
        headers_b = bearer((await login(other_client, tenant_b))["access_token"])
        assert (await other_client.get("/api/v1/employees", headers=headers_b)).json()["total"] == 0
        assert (
            await other_client.get(f"/api/v1/employees/{employee_a['id']}", headers=headers_b)
        ).status_code == 404
        assert (
            await other_client.patch(
                f"/api/v1/employees/{employee_a['id']}", headers=headers_b, json={"bio": "Взлом"}
            )
        ).status_code == 404
        assert (
            await other_client.put(
                f"/api/v1/employees/{employee_a['id']}/services",
                headers=headers_b,
                json={"service_ids": []},
            )
        ).status_code == 404
        foreign_service = await other_client.put(
            f"/api/v1/employees/{employee_a['id']}/services",
            headers=headers_b,
            json={"service_ids": [service_a["id"]]},
        )
        assert foreign_service.status_code == 404

        # User in tenant B cannot be linked to tenant A's employee/customer profiles.
        foreign_employee = await other_client.post(
            "/api/v1/users",
            headers=headers_b,
            json={
                "email": "foreign.emp@other-studio.ru",
                "full_name": "Чужой Сотрудник",
                "password": "employee12345",
                "role": "EMPLOYEE",
                "employee_id": employee_a["id"],
            },
        )
        assert foreign_employee.status_code == 422
        assert foreign_employee.json()["error"]["details"]["fields"][0]["path"] == "employee_id"

        foreign_customer = await other_client.post(
            "/api/v1/users",
            headers=headers_b,
            json={
                "email": "foreign.client@other-studio.ru",
                "full_name": "Чужой Клиент",
                "password": "customer12345",
                "role": "CUSTOMER",
                "customer_id": customer_a["id"],
            },
        )
        assert foreign_customer.status_code == 422
        assert foreign_customer.json()["error"]["details"]["fields"][0]["path"] == "customer_id"

        # Tenant B may create its own customer account and it works for the right customer.
        customer_b = await other_client.post(
            "/api/v1/customers",
            headers=headers_b,
            json={"last_name": "Клиент", "first_name": "ТенантаБ", "phone": "+7 902 000-00-02"},
        )
        assert customer_b.status_code == 201
        own_customer_user = await other_client.post(
            "/api/v1/users",
            headers=headers_b,
            json={
                "email": "client.b@other-studio.ru",
                "full_name": "Клиент Тенанта Б",
                "password": "customer12345",
                "role": "CUSTOMER",
                "customer_id": customer_b.json()["id"],
            },
        )
        assert own_customer_user.status_code == 201
        assert own_customer_user.json()["customer_id"] == customer_b.json()["id"]
