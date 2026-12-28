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


async def _category(client, headers, name="Массаж", **overrides) -> dict:
    payload = {"name": name}
    payload.update(overrides)
    response = await client.post("/api/v1/service-categories", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


async def _service(client, headers, **overrides) -> dict:
    payload = {
        "name": "Классический массаж",
        "price_minor": 350000,
        "duration_minutes": 60,
    }
    payload.update(overrides)
    response = await client.post("/api/v1/services", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


async def test_service_categories_crud_and_delete_guard(client, tenant_factory):
    tenant = await tenant_factory()
    headers = bearer((await login(client, tenant))["access_token"])

    assert (await client.get("/api/v1/service-categories", headers=headers)).json() == []

    massage = await _category(
        client, headers, name="Массаж", description="  Телесные практики  ", sort_order=2
    )
    assert massage["name"] == "Массаж"
    assert massage["description"] == "Телесные практики"
    assert massage["sort_order"] == 2

    cosmetics = await _category(client, headers, name="Косметология", sort_order=1)

    duplicate = await client.post("/api/v1/service-categories", headers=headers, json={"name": "массаж"})
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "DUPLICATE_NAME"

    blank = await client.post("/api/v1/service-categories", headers=headers, json={"name": "   "})
    assert blank.status_code == 422

    mass_assignment = await client.post(
        "/api/v1/service-categories",
        headers=headers,
        json={"name": "Взлом", "tenant_id": str(uuid.uuid4())},
    )
    assert mass_assignment.status_code == 422

    listing = await client.get("/api/v1/service-categories", headers=headers)
    assert [item["name"] for item in listing.json()] == ["Косметология", "Массаж"]

    renamed = await client.patch(
        f"/api/v1/service-categories/{cosmetics['id']}",
        headers=headers,
        json={"name": "Уход за лицом", "description": "Чистки и пилинги", "sort_order": 5},
    )
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "Уход за лицом"
    assert renamed.json()["sort_order"] == 5

    conflict_rename = await client.patch(
        f"/api/v1/service-categories/{cosmetics['id']}", headers=headers, json={"name": "массаж"}
    )
    assert conflict_rename.status_code == 409

    missing = await client.patch(
        f"/api/v1/service-categories/{uuid.uuid4()}", headers=headers, json={"name": "Нет"}
    )
    assert missing.status_code == 404

    service = await _service(client, headers, category_id=massage["id"])
    blocked = await client.delete(f"/api/v1/service-categories/{massage['id']}", headers=headers)
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "DEPENDENT_ENTITIES_EXIST"

    deleted = await client.delete(f"/api/v1/service-categories/{cosmetics['id']}", headers=headers)
    assert deleted.status_code == 204
    assert [
        item["id"] for item in (await client.get("/api/v1/service-categories", headers=headers)).json()
    ] == [massage["id"]]

    actions = await audit_actions(tenant.id)
    for expected in (
        "SERVICE_CATEGORY_CREATED",
        "SERVICE_CATEGORY_UPDATED",
        "SERVICE_CATEGORY_DELETED",
        "SERVICE_CREATED",
    ):
        assert expected in actions
    assert service["category_id"] == massage["id"]


async def test_services_crud_filters_bindings_and_audit(client, tenant_factory):
    tenant = await tenant_factory()
    headers = bearer((await login(client, tenant))["access_token"])
    category = await _category(client, headers)

    created = await client.post(
        "/api/v1/services",
        headers=headers,
        json={
            "name": "  Классический массаж  ",
            "description": "  Общий оздоровительный курс  ",
            "category_id": category["id"],
            "price_minor": 350000,
            "duration_minutes": 60,
            "buffer_before_minutes": 10,
            "buffer_after_minutes": 15,
        },
    )
    assert created.status_code == 201, created.text
    service = created.json()
    assert service["name"] == "Классический массаж"
    assert service["description"] == "Общий оздоровительный курс"
    assert service["category_name"] == "Массаж"
    assert service["currency"] == "RUB"
    assert service["is_active"] is True
    assert service["employee_ids"] == []
    service_id = service["id"]

    invalid_cases = [
        {"name": "Минус", "price_minor": -1, "duration_minutes": 60},
        {"name": "Коротко", "price_minor": 100, "duration_minutes": 4},
        {"name": "Длинно", "price_minor": 100, "duration_minutes": 1441},
        {"name": "Буфер", "price_minor": 100, "duration_minutes": 30, "buffer_after_minutes": 241},
        {"name": "Дробно", "price_minor": 100.5, "duration_minutes": 30},
    ]
    for payload in invalid_cases:
        response = await client.post("/api/v1/services", headers=headers, json=payload)
        assert response.status_code == 422, payload

    unknown_category = await client.post(
        "/api/v1/services",
        headers=headers,
        json={
            "name": "Без категории",
            "category_id": str(uuid.uuid4()),
            "price_minor": 100,
            "duration_minutes": 30,
        },
    )
    assert unknown_category.status_code == 422
    assert unknown_category.json()["error"]["details"]["fields"][0]["path"] == "category_id"

    mass_assignment = await client.post(
        "/api/v1/services",
        headers=headers,
        json={
            "name": "Взлом",
            "price_minor": 100,
            "duration_minutes": 30,
            "currency": "USD",
            "is_active": False,
            "tenant_id": str(uuid.uuid4()),
        },
    )
    assert mass_assignment.status_code == 422

    second = await _service(
        client,
        headers,
        name="Стоун-терапия",
        description="Горячие камни",
        price_minor=500000,
        duration_minutes=90,
    )

    employee_one = await create_employee(client, headers)
    employee_two = await create_employee(
        client, headers, first_name="Пётр", last_name="Мастеров", email="petr@balance-crm.ru"
    )

    assign = await client.put(
        f"/api/v1/services/{service_id}/employees",
        headers=headers,
        json={"employee_ids": [employee_one["id"], employee_one["id"]]},
    )
    assert assign.status_code == 200, assign.text
    assert assign.json()["employee_ids"] == [employee_one["id"]]

    bad_assign = await client.put(
        f"/api/v1/services/{service_id}/employees",
        headers=headers,
        json={"employee_ids": [str(uuid.uuid4())]},
    )
    assert bad_assign.status_code == 422
    assert bad_assign.json()["error"]["details"]["fields"][0]["path"] == "employee_ids"

    # Assigning from the employee side produces the same link.
    employee_side = await client.put(
        f"/api/v1/employees/{employee_two['id']}/services",
        headers=headers,
        json={"service_ids": [service_id]},
    )
    assert employee_side.status_code == 200
    detail = await client.get(f"/api/v1/services/{service_id}", headers=headers)
    assert sorted(detail.json()["employee_ids"]) == sorted([employee_one["id"], employee_two["id"]])

    by_employee = await client.get(f"/api/v1/services?employee_id={employee_one['id']}", headers=headers)
    assert [item["id"] for item in by_employee.json()["items"]] == [service_id]

    by_category = await client.get(f"/api/v1/services?category_id={category['id']}", headers=headers)
    assert [item["id"] for item in by_category.json()["items"]] == [service_id]

    search = await client.get("/api/v1/services?q=камни", headers=headers)
    assert [item["id"] for item in search.json()["items"]] == [second["id"]]

    # Price change and rename are audited separately.
    updated = await client.patch(
        f"/api/v1/services/{service_id}",
        headers=headers,
        json={"name": "Классический массаж спины", "price_minor": 400000, "duration_minutes": 70},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["price_minor"] == 400000
    assert updated.json()["duration_minutes"] == 70
    actions = await audit_actions(tenant.id)
    assert "SERVICE_PRICE_CHANGED" in actions
    assert "SERVICE_UPDATED" in actions

    deactivated = await client.patch(
        f"/api/v1/services/{service_id}", headers=headers, json={"is_active": False}
    )
    assert deactivated.status_code == 200
    assert deactivated.json()["is_active"] is False
    actions = await audit_actions(tenant.id)
    assert "SERVICE_DEACTIVATED" in actions

    inactive_list = await client.get("/api/v1/services?is_active=false", headers=headers)
    assert [item["id"] for item in inactive_list.json()["items"]] == [service_id]
    active_list = await client.get("/api/v1/services?is_active=true", headers=headers)
    assert [item["id"] for item in active_list.json()["items"]] == [second["id"]]

    reactivated = await client.patch(
        f"/api/v1/services/{service_id}", headers=headers, json={"is_active": True}
    )
    assert reactivated.status_code == 200
    assert reactivated.json()["is_active"] is True

    null_required = await client.patch(
        f"/api/v1/services/{service_id}", headers=headers, json={"price_minor": None}
    )
    assert null_required.status_code == 422

    mass_patch = await client.patch(
        f"/api/v1/services/{service_id}", headers=headers, json={"currency": "USD"}
    )
    assert mass_patch.status_code == 422

    # Clearing a category is allowed.
    cleared = await client.patch(
        f"/api/v1/services/{service_id}", headers=headers, json={"category_id": None}
    )
    assert cleared.status_code == 200
    assert cleared.json()["category_id"] is None
    assert cleared.json()["category_name"] is None

    assert (await client.get(f"/api/v1/services/{uuid.uuid4()}", headers=headers)).status_code == 404

    # Currency is organization-wide: while there are no appointments, services follow it.
    currency_update = await client.patch("/api/v1/tenant", headers=headers, json={"currency": "KZT"})
    assert currency_update.status_code == 200
    all_services = await client.get("/api/v1/services?page_size=100", headers=headers)
    assert {item["currency"] for item in all_services.json()["items"]} == {"KZT"}
    new_service = await _service(client, headers, name="Новая услуга", price_minor=1000, duration_minutes=30)
    assert new_service["currency"] == "KZT"


async def test_catalog_rbac_for_employee(client, tenant_factory):
    tenant = await tenant_factory()
    admin_headers = bearer((await login(client, tenant))["access_token"])
    category = await _category(client, admin_headers)
    service = await _service(client, admin_headers, category_id=category["id"])
    _, _ = await create_employee_user(client, admin_headers)

    employee_client, employee_headers = await login_employee()
    assert (
        await employee_client.get("/api/v1/service-categories", headers=employee_headers)
    ).status_code == 200
    services = await employee_client.get("/api/v1/services", headers=employee_headers)
    assert services.status_code == 200
    assert services.json()["total"] == 1
    assert (
        await employee_client.get(f"/api/v1/services/{service['id']}", headers=employee_headers)
    ).status_code == 200

    forbidden_create = await employee_client.post(
        "/api/v1/services",
        headers=employee_headers,
        json={"name": "Нельзя", "price_minor": 100, "duration_minutes": 30},
    )
    assert forbidden_create.status_code == 403
    forbidden_patch = await employee_client.patch(
        f"/api/v1/services/{service['id']}", headers=employee_headers, json={"price_minor": 1}
    )
    assert forbidden_patch.status_code == 403
    forbidden_bind = await employee_client.put(
        f"/api/v1/services/{service['id']}/employees", headers=employee_headers, json={"employee_ids": []}
    )
    assert forbidden_bind.status_code == 403
    forbidden_category = await employee_client.post(
        "/api/v1/service-categories", headers=employee_headers, json={"name": "Нельзя"}
    )
    assert forbidden_category.status_code == 403
    forbidden_category_delete = await employee_client.delete(
        f"/api/v1/service-categories/{category['id']}", headers=employee_headers
    )
    assert forbidden_category_delete.status_code == 403
    await employee_client.aclose()


async def test_catalog_tenant_isolation(client, tenant_factory, other_tenant_factory):
    tenant_a = await tenant_factory()
    tenant_b = await other_tenant_factory()
    headers_a = bearer((await login(client, tenant_a))["access_token"])
    category_a = await _category(client, headers_a)
    service_a = await _service(client, headers_a, category_id=category_a["id"])
    employee_a = await create_employee(client, headers_a)

    other_client = new_client()
    async with other_client:
        headers_b = bearer((await login(other_client, tenant_b))["access_token"])
        assert (await other_client.get("/api/v1/service-categories", headers=headers_b)).json() == []
        assert (
            await other_client.get(f"/api/v1/services/{service_a['id']}", headers=headers_b)
        ).status_code == 404
        assert (
            await other_client.patch(
                f"/api/v1/services/{service_a['id']}", headers=headers_b, json={"name": "Взлом"}
            )
        ).status_code == 404
        assert (
            await other_client.put(
                f"/api/v1/services/{service_a['id']}/employees",
                headers=headers_b,
                json={"employee_ids": []},
            )
        ).status_code == 404
        assert (
            await other_client.delete(f"/api/v1/service-categories/{category_a['id']}", headers=headers_b)
        ).status_code == 404
        assert (await other_client.get("/api/v1/services", headers=headers_b)).json()["total"] == 0

        # Service in tenant B cannot use tenant A's category or employee.
        foreign_category = await other_client.post(
            "/api/v1/services",
            headers=headers_b,
            json={
                "name": "Чужая категория",
                "category_id": category_a["id"],
                "price_minor": 100,
                "duration_minutes": 30,
            },
        )
        assert foreign_category.status_code == 422
        assert foreign_category.json()["error"]["details"]["fields"][0]["path"] == "category_id"

        service_b = await _service(other_client, headers_b, name="Услуга B")
        foreign_employee = await other_client.put(
            f"/api/v1/services/{service_b['id']}/employees",
            headers=headers_b,
            json={"employee_ids": [employee_a["id"]]},
        )
        assert foreign_employee.status_code == 422
        assert foreign_employee.json()["error"]["details"]["fields"][0]["path"] == "employee_ids"
