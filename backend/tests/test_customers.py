import uuid

from tests.helpers import (
    audit_actions,
    bearer,
    create_employee_user,
    login,
    login_employee,
    new_client,
)


async def test_customer_crud_tags_and_audit(client, tenant_factory):
    tenant = await tenant_factory()
    data = await login(client, tenant)
    headers = bearer(data["access_token"])

    tag_response = await client.post(
        "/api/v1/tags", headers=headers, json={"name": "VIP", "color": "#ff00aa"}
    )
    assert tag_response.status_code == 201, tag_response.text
    tag = tag_response.json()
    assert tag["color"] == "#FF00AA"

    duplicate_tag = await client.post("/api/v1/tags", headers=headers, json={"name": "vip"})
    assert duplicate_tag.status_code == 409
    assert duplicate_tag.json()["error"]["code"] == "DUPLICATE_NAME"

    bad_color = await client.post("/api/v1/tags", headers=headers, json={"name": "Bad", "color": "red"})
    assert bad_color.status_code == 422

    created = await client.post(
        "/api/v1/customers",
        headers=headers,
        json={
            "last_name": "  Иванов ",
            "first_name": "Иван",
            "middle_name": "  ",
            "phone": "+7 (999) 123-45-67",
            "email": "Ivan@Example.COM",
            "birth_date": "1990-05-01",
            "notes": "  любит глубокий массаж  ",
            "tag_ids": [tag["id"]],
        },
    )
    assert created.status_code == 201, created.text
    customer = created.json()
    assert customer["last_name"] == "Иванов"
    assert customer["middle_name"] is None
    assert customer["email"] == "ivan@example.com"
    assert customer["phone"] == "+7 (999) 123-45-67"
    assert customer["notes"] == "любит глубокий массаж"
    assert customer["status"] == "ACTIVE"
    assert [item["id"] for item in customer["tags"]] == [tag["id"]]
    customer_id = customer["id"]

    duplicate_phone = await client.post(
        "/api/v1/customers",
        headers=headers,
        json={"last_name": "Петров", "first_name": "Пётр", "phone": "7 999 123 45 67"},
    )
    assert duplicate_phone.status_code == 409
    assert duplicate_phone.json()["error"]["code"] == "DUPLICATE_PHONE"

    no_contact = await client.post(
        "/api/v1/customers", headers=headers, json={"last_name": "Без", "first_name": "Контактов"}
    )
    assert no_contact.status_code == 422
    assert no_contact.json()["error"]["code"] == "VALIDATION_ERROR"

    bad_phone = await client.post(
        "/api/v1/customers",
        headers=headers,
        json={"last_name": "Кривой", "first_name": "Телефон", "phone": "abc"},
    )
    assert bad_phone.status_code == 422

    future_birth = await client.post(
        "/api/v1/customers",
        headers=headers,
        json={
            "last_name": "Будущий",
            "first_name": "Клиент",
            "email": "future@example.com",
            "birth_date": "2999-01-01",
        },
    )
    assert future_birth.status_code == 422

    mass_assignment = await client.post(
        "/api/v1/customers",
        headers=headers,
        json={
            "last_name": "Взлом",
            "first_name": "Полей",
            "email": "mass@example.com",
            "tenant_id": str(uuid.uuid4()),
            "status": "ARCHIVED",
        },
    )
    assert mass_assignment.status_code == 422

    email_only = await client.post(
        "/api/v1/customers",
        headers=headers,
        json={"last_name": "Онлайн", "first_name": "Клиент", "email": "online@example.com"},
    )
    assert email_only.status_code == 201
    assert email_only.json()["phone"] is None
    email_only_id = email_only.json()["id"]

    detail = await client.get(f"/api/v1/customers/{customer_id}", headers=headers)
    assert detail.status_code == 200
    detail_body = detail.json()
    assert detail_body["stats"] == {
        "total_visits": 0,
        "cancellations": 0,
        "no_shows": 0,
        "total_paid_minor": 0,
        "total_refunded_minor": 0,
        "average_check_minor": 0,
        "first_visit_at": None,
        "last_visit_at": None,
        "next_appointment_at": None,
    }
    stats = await client.get(f"/api/v1/customers/{customer_id}/stats", headers=headers)
    assert stats.status_code == 200
    assert stats.json()["total_visits"] == 0

    updated = await client.patch(
        f"/api/v1/customers/{customer_id}",
        headers=headers,
        json={"middle_name": "Сергеевич", "phone": None, "tag_ids": []},
    )
    assert updated.status_code == 200, updated.text
    body = updated.json()
    assert body["middle_name"] == "Сергеевич"
    assert body["phone"] is None
    assert body["tags"] == []
    assert body["notes"] == "любит глубокий массаж"

    no_contacts_after_clear = await client.patch(
        f"/api/v1/customers/{customer_id}", headers=headers, json={"email": None}
    )
    assert no_contacts_after_clear.status_code == 422

    phone_again = await client.patch(
        f"/api/v1/customers/{customer_id}",
        headers=headers,
        json={"phone": "+7 999 123 45 67", "email": ""},
    )
    assert phone_again.status_code == 200
    assert phone_again.json()["email"] is None
    assert phone_again.json()["phone"] == "+7 999 123 45 67"

    # Phone duplicates are checked on update too.
    dup_update = await client.patch(
        f"/api/v1/customers/{email_only_id}", headers=headers, json={"phone": "+79991234567"}
    )
    assert dup_update.status_code == 409
    assert dup_update.json()["error"]["code"] == "DUPLICATE_PHONE"

    unknown_tag = await client.patch(
        f"/api/v1/customers/{customer_id}",
        headers=headers,
        json={"tag_ids": [str(uuid.uuid4())]},
    )
    assert unknown_tag.status_code == 422
    assert unknown_tag.json()["error"]["details"]["fields"][0]["path"] == "tag_ids"

    # Re-attach the tag, then delete it: customer_tags rows cascade and the card is clean.
    attach = await client.patch(
        f"/api/v1/customers/{customer_id}", headers=headers, json={"tag_ids": [tag["id"]]}
    )
    assert attach.status_code == 200
    renamed_tag = await client.patch(
        f"/api/v1/tags/{tag['id']}", headers=headers, json={"name": "Постоянный", "color": "#00AA00"}
    )
    assert renamed_tag.status_code == 200
    assert renamed_tag.json()["name"] == "Постоянный"
    deleted_tag = await client.delete(f"/api/v1/tags/{tag['id']}", headers=headers)
    assert deleted_tag.status_code == 204
    after_tag_delete = await client.get(f"/api/v1/customers/{customer_id}", headers=headers)
    assert after_tag_delete.json()["tags"] == []
    assert (await client.get("/api/v1/tags", headers=headers)).json() == []

    archived = await client.patch(
        f"/api/v1/customers/{customer_id}", headers=headers, json={"status": "ARCHIVED"}
    )
    assert archived.status_code == 200
    assert archived.json()["status"] == "ARCHIVED"

    actions = await audit_actions(tenant.id)
    for expected in (
        "TAG_CREATED",
        "TAG_UPDATED",
        "TAG_DELETED",
        "CUSTOMER_CREATED",
        "CUSTOMER_UPDATED",
        "CUSTOMER_ARCHIVED",
    ):
        assert expected in actions


async def test_customer_filters_search_and_pagination(client, tenant_factory):
    tenant = await tenant_factory()
    headers = bearer((await login(client, tenant))["access_token"])

    tag_a = (await client.post("/api/v1/tags", headers=headers, json={"name": "Спорт"})).json()
    tag_b = (await client.post("/api/v1/tags", headers=headers, json={"name": "Спина"})).json()

    payloads = [
        {
            "last_name": "Алексеев",
            "first_name": "Алексей",
            "phone": "+7 900 111-11-11",
            "tag_ids": [tag_a["id"]],
        },
        {
            "last_name": "Борисова",
            "first_name": "Борислава",
            "email": "borisova@example.com",
            "tag_ids": [tag_b["id"]],
        },
        {"last_name": "Волков", "first_name": "Виктор", "phone": "+7 900 333-33-33"},
    ]
    created = []
    for payload in payloads:
        response = await client.post("/api/v1/customers", headers=headers, json=payload)
        assert response.status_code == 201, response.text
        created.append(response.json())

    async def search(query: str) -> list[str]:
        response = await client.get(f"/api/v1/customers?q={query}", headers=headers)
        assert response.status_code == 200, response.text
        return [item["id"] for item in response.json()["items"]]

    assert await search("Алексеев") == [created[0]["id"]]
    assert await search("900111") == [created[0]["id"]]
    assert await search("BORISOVA@EXAMPLE") == [created[1]["id"]]
    assert await search("%") == []

    by_status = await client.get("/api/v1/customers?status=ACTIVE", headers=headers)
    assert by_status.json()["total"] == 3

    await client.patch(f"/api/v1/customers/{created[2]['id']}", headers=headers, json={"status": "INACTIVE"})
    inactive = await client.get("/api/v1/customers?status=INACTIVE", headers=headers)
    assert [item["id"] for item in inactive.json()["items"]] == [created[2]["id"]]

    by_tag = await client.get(f"/api/v1/customers?tag_id={tag_b['id']}", headers=headers)
    assert [item["id"] for item in by_tag.json()["items"]] == [created[1]["id"]]

    page = await client.get("/api/v1/customers?page=1&page_size=1&sort=last_name", headers=headers)
    assert page.json()["total"] == 3
    assert len(page.json()["items"]) == 1
    assert page.json()["items"][0]["last_name"] == "Алексеев"

    bad_sort = await client.get("/api/v1/customers?sort=drop_table", headers=headers)
    assert bad_sort.status_code == 422


async def test_customer_interactions(client, tenant_factory):
    tenant = await tenant_factory()
    headers = bearer((await login(client, tenant))["access_token"])
    customer = (
        await client.post(
            "/api/v1/customers",
            headers=headers,
            json={"last_name": "Смирнов", "first_name": "Антон", "phone": "+7 900 000-00-01"},
        )
    ).json()

    first = await client.post(
        f"/api/v1/customers/{customer['id']}/interactions",
        headers=headers,
        json={"type": "NOTE", "content": "  Аллергия на эвкалипт  "},
    )
    assert first.status_code == 201, first.text
    body = first.json()
    assert body["content"] == "Аллергия на эвкалипт"
    assert body["type"] == "NOTE"
    assert body["author_user_id"] == str(tenant.admin_id)
    assert body["author_full_name"] == "Администратор"

    second = await client.post(
        f"/api/v1/customers/{customer['id']}/interactions",
        headers=headers,
        json={"type": "CALL", "content": "Подтвердил время визита"},
    )
    assert second.status_code == 201

    empty = await client.post(
        f"/api/v1/customers/{customer['id']}/interactions",
        headers=headers,
        json={"type": "NOTE", "content": "   "},
    )
    assert empty.status_code == 422

    bad_type = await client.post(
        f"/api/v1/customers/{customer['id']}/interactions",
        headers=headers,
        json={"type": "EMAIL", "content": "text"},
    )
    assert bad_type.status_code == 422

    listing = await client.get(f"/api/v1/customers/{customer['id']}/interactions", headers=headers)
    assert listing.status_code == 200
    assert listing.json()["total"] == 2
    assert listing.json()["items"][0]["type"] == "CALL"

    paginated = await client.get(
        f"/api/v1/customers/{customer['id']}/interactions?page=2&page_size=1", headers=headers
    )
    assert paginated.json()["items"][0]["type"] == "NOTE"

    missing = await client.get(f"/api/v1/customers/{uuid.uuid4()}/interactions", headers=headers)
    assert missing.status_code == 404


async def test_customers_rbac_and_tenant_isolation(client, tenant_factory, other_tenant_factory):
    tenant_a = await tenant_factory()
    tenant_b = await other_tenant_factory()
    headers_a = bearer((await login(client, tenant_a))["access_token"])

    employee, _ = await create_employee_user(client, headers_a)
    employee_client, employee_headers = await login_employee()
    created = await employee_client.post(
        "/api/v1/customers",
        headers=employee_headers,
        json={"last_name": "Клиент", "first_name": "ОтСотрудника", "phone": "+7 901 000-00-01"},
    )
    assert created.status_code == 201, created.text
    customer_id = created.json()["id"]

    editable = await employee_client.patch(
        f"/api/v1/customers/{customer_id}",
        headers=employee_headers,
        json={"notes": "Заметка сотрудника", "email": "client@example.com"},
    )
    assert editable.status_code == 200

    forbidden_status = await employee_client.patch(
        f"/api/v1/customers/{customer_id}",
        headers=employee_headers,
        json={"status": "INACTIVE"},
    )
    assert forbidden_status.status_code == 403
    assert forbidden_status.json()["error"]["code"] == "FORBIDDEN"

    interaction = await employee_client.post(
        f"/api/v1/customers/{customer_id}/interactions",
        headers=employee_headers,
        json={"type": "CALL", "content": "Позвонить перед визитом"},
    )
    assert interaction.status_code == 201

    assert (await employee_client.get("/api/v1/tags", headers=employee_headers)).status_code == 200
    tag_create = await employee_client.post("/api/v1/tags", headers=employee_headers, json={"name": "Нельзя"})
    assert tag_create.status_code == 403
    tag_update = await employee_client.patch(
        f"/api/v1/tags/{uuid.uuid4()}", headers=employee_headers, json={"name": "Нельзя"}
    )
    assert tag_update.status_code == 403
    tag_delete = await employee_client.delete(f"/api/v1/tags/{uuid.uuid4()}", headers=employee_headers)
    assert tag_delete.status_code == 403
    assert (await employee_client.get("/api/v1/users", headers=employee_headers)).status_code == 403
    await employee_client.aclose()

    # Admin of tenant A still sees the customer; employee profile exists in own tenant.
    own_detail = await client.get(f"/api/v1/customers/{customer_id}", headers=headers_a)
    assert own_detail.status_code == 200
    assert employee["id"]

    # Tenant B cannot read or mutate tenant A's customer or interactions.
    other_client = new_client()
    async with other_client:
        headers_b = bearer((await login(other_client, tenant_b))["access_token"])
        assert (
            await other_client.get(f"/api/v1/customers/{customer_id}", headers=headers_b)
        ).status_code == 404
        assert (
            await other_client.patch(
                f"/api/v1/customers/{customer_id}", headers=headers_b, json={"notes": "Взлом"}
            )
        ).status_code == 404
        assert (
            await other_client.get(f"/api/v1/customers/{customer_id}/stats", headers=headers_b)
        ).status_code == 404
        assert (
            await other_client.get(f"/api/v1/customers/{customer_id}/interactions", headers=headers_b)
        ).status_code == 404
        assert (
            await other_client.post(
                f"/api/v1/customers/{customer_id}/interactions",
                headers=headers_b,
                json={"type": "NOTE", "content": "Чужое"},
            )
        ).status_code == 404

        listing_b = await other_client.get("/api/v1/customers", headers=headers_b)
        assert listing_b.json()["total"] == 0
        assert (
            await other_client.delete(f"/api/v1/tags/{uuid.uuid4()}", headers=headers_b)
        ).status_code == 404

        # Tenant A cannot attach tenant B's tag to its own customer.
        tag_b = (await other_client.post("/api/v1/tags", headers=headers_b, json={"name": "Чужой"})).json()
        cross_tag = await client.patch(
            f"/api/v1/customers/{customer_id}", headers=headers_a, json={"tag_ids": [tag_b["id"]]}
        )
        assert cross_tag.status_code == 422
        assert cross_tag.json()["error"]["details"]["fields"][0]["path"] == "tag_ids"

    # Same tag name is allowed in different organizations.
    tag_a = await client.post("/api/v1/tags", headers=headers_a, json={"name": "Чужой"})
    assert tag_a.status_code == 201
