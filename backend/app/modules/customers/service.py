import uuid
from typing import Any

from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, ForbiddenError, NotFoundError, ValidationAppError
from app.core.text import like_pattern, mask_email, mask_phone, normalize_phone
from app.modules.audit.service import record_audit
from app.modules.customers.enums import CustomerStatus, InteractionType
from app.modules.customers.models import Customer, CustomerInteraction, CustomerTag, Tag
from app.modules.customers.schemas import (
    CustomerCreate,
    CustomerDetail,
    CustomerRead,
    CustomerStats,
    CustomerUpdate,
    InteractionCreate,
    InteractionRead,
    TagCreate,
    TagRead,
    TagUpdate,
)
from app.modules.iam.models import User

PHONE_CONSTRAINT = "uq_customers_tenant_phone_normalized"


def _field_error(field: str, message: str) -> ValidationAppError:
    return ValidationAppError(details={"fields": [{"path": field, "message": message}]})


def _parse_phone(raw: str | None) -> tuple[str | None, str | None]:
    if raw is None:
        return None, None
    cleaned = raw.strip()
    if not cleaned:
        return None, None
    digits = normalize_phone(cleaned)
    if digits is None or not (5 <= len(digits) <= 20):
        raise _field_error("phone", "Некорректный номер телефона")
    return cleaned, digits


def _assert_contact_present(phone: str | None, email: str | None) -> None:
    if not phone and not email:
        raise ValidationAppError(
            "Укажите телефон или email",
            details={
                "fields": [
                    {"path": "phone", "message": "Укажите телефон или email"},
                    {"path": "email", "message": "Укажите телефон или email"},
                ]
            },
        )


def _dedupe(ids: list[uuid.UUID]) -> list[uuid.UUID]:
    seen: set[uuid.UUID] = set()
    result: list[uuid.UUID] = []
    for item in ids:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


async def _validate_tag_ids(
    session: AsyncSession, *, tenant_id: uuid.UUID, tag_ids: list[uuid.UUID]
) -> list[Tag]:
    ids = _dedupe(tag_ids)
    if not ids:
        return []
    rows = list(
        (await session.execute(select(Tag).where(Tag.tenant_id == tenant_id, Tag.id.in_(ids))))
        .scalars()
        .all()
    )
    found = {tag.id for tag in rows}
    missing = [str(item) for item in ids if item not in found]
    if missing:
        raise _field_error("tag_ids", "Один или несколько тегов не найдены")
    by_id = {tag.id: tag for tag in rows}
    return [by_id[item] for item in ids]


async def _load_tags_for_customers(
    session: AsyncSession, *, tenant_id: uuid.UUID, customer_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[Tag]]:
    if not customer_ids:
        return {}
    stmt = (
        select(CustomerTag.customer_id, Tag)
        .join(Tag, (Tag.id == CustomerTag.tag_id) & (Tag.tenant_id == CustomerTag.tenant_id))
        .where(CustomerTag.tenant_id == tenant_id, CustomerTag.customer_id.in_(customer_ids))
        .order_by(Tag.name.asc())
    )
    mapping: dict[uuid.UUID, list[Tag]] = {cid: [] for cid in customer_ids}
    for customer_id, tag in (await session.execute(stmt)).all():
        mapping[customer_id].append(tag)
    return mapping


def _to_read(customer: Customer, tags: list[Tag]) -> CustomerRead:
    return CustomerRead(
        id=customer.id,
        last_name=customer.last_name,
        first_name=customer.first_name,
        middle_name=customer.middle_name,
        phone=customer.phone,
        email=customer.email,
        birth_date=customer.birth_date,
        notes=customer.notes,
        status=CustomerStatus(customer.status),
        tags=[TagRead.model_validate(tag) for tag in tags],
        created_at=customer.created_at,
        updated_at=customer.updated_at,
    )


async def _replace_customer_tags(
    session: AsyncSession, *, tenant_id: uuid.UUID, customer_id: uuid.UUID, tag_ids: list[uuid.UUID]
) -> list[Tag]:
    tags = await _validate_tag_ids(session, tenant_id=tenant_id, tag_ids=tag_ids)
    await session.execute(
        delete(CustomerTag).where(CustomerTag.tenant_id == tenant_id, CustomerTag.customer_id == customer_id)
    )
    for tag in tags:
        session.add(CustomerTag(tenant_id=tenant_id, customer_id=customer_id, tag_id=tag.id))
    return tags


async def _phone_taken(
    session: AsyncSession, *, tenant_id: uuid.UUID, phone_normalized: str, exclude_id: uuid.UUID | None = None
) -> bool:
    stmt = select(Customer.id).where(
        Customer.tenant_id == tenant_id, Customer.phone_normalized == phone_normalized
    )
    if exclude_id is not None:
        stmt = stmt.where(Customer.id != exclude_id)
    return (await session.scalar(stmt)) is not None


def _is_phone_conflict(exc: IntegrityError) -> bool:
    return PHONE_CONSTRAINT in str(exc.orig)


# ---------------------------------------------------------------------------
# Customers
# ---------------------------------------------------------------------------


async def get_customer(session: AsyncSession, *, tenant_id: uuid.UUID, customer_id: uuid.UUID) -> Customer:
    customer = await session.scalar(
        select(Customer).where(Customer.tenant_id == tenant_id, Customer.id == customer_id)
    )
    if customer is None:
        raise NotFoundError("Клиент не найден")
    return customer


async def get_customer_read(
    session: AsyncSession, *, tenant_id: uuid.UUID, customer_id: uuid.UUID
) -> CustomerRead:
    customer = await get_customer(session, tenant_id=tenant_id, customer_id=customer_id)
    tags = (await _load_tags_for_customers(session, tenant_id=tenant_id, customer_ids=[customer.id]))[
        customer.id
    ]
    return _to_read(customer, tags)


async def compute_customer_stats(
    session: AsyncSession, *, tenant_id: uuid.UUID, customer_id: uuid.UUID
) -> CustomerStats:
    # Appointments and payments are introduced in iterations 4–5. Until then a client
    # has no visits, payments or upcoming appointments, so the honest stats are empty.
    return CustomerStats()


async def get_customer_stats(
    session: AsyncSession, *, tenant_id: uuid.UUID, customer_id: uuid.UUID
) -> CustomerStats:
    await get_customer(session, tenant_id=tenant_id, customer_id=customer_id)
    return await compute_customer_stats(session, tenant_id=tenant_id, customer_id=customer_id)


async def get_customer_detail(
    session: AsyncSession, *, tenant_id: uuid.UUID, customer_id: uuid.UUID
) -> CustomerDetail:
    customer = await get_customer(session, tenant_id=tenant_id, customer_id=customer_id)
    tags = (await _load_tags_for_customers(session, tenant_id=tenant_id, customer_ids=[customer.id]))[
        customer.id
    ]
    stats = await compute_customer_stats(session, tenant_id=tenant_id, customer_id=customer_id)
    base = _to_read(customer, tags)
    return CustomerDetail(**base.model_dump(), stats=stats)


async def list_customers(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    page: int,
    page_size: int,
    q: str | None = None,
    status: CustomerStatus | None = None,
    tag_id: uuid.UUID | None = None,
    sort: str = "-created_at",
) -> tuple[list[CustomerRead], int]:
    conditions: list[Any] = [Customer.tenant_id == tenant_id]
    if status is not None:
        conditions.append(Customer.status == status.value)
    if tag_id is not None:
        conditions.append(
            select(CustomerTag.customer_id)
            .where(
                CustomerTag.tenant_id == tenant_id,
                CustomerTag.tag_id == tag_id,
                CustomerTag.customer_id == Customer.id,
            )
            .exists()
        )
    if q and q.strip():
        pattern = like_pattern(q.strip())
        full_name = (
            Customer.last_name + " " + Customer.first_name + " " + func.coalesce(Customer.middle_name, "")
        )
        phone_expr = func.coalesce(Customer.phone, "") + " " + func.coalesce(Customer.phone_normalized, "")
        conditions.append(
            or_(
                full_name.ilike(pattern, escape="\\"),
                phone_expr.ilike(pattern, escape="\\"),
                func.coalesce(Customer.email, "").ilike(pattern, escape="\\"),
            )
        )

    total = int(await session.scalar(select(func.count()).select_from(Customer).where(*conditions)) or 0)

    order_by = {
        "-created_at": (Customer.created_at.desc(), Customer.id.desc()),
        "created_at": (Customer.created_at.asc(), Customer.id.asc()),
        "last_name": (Customer.last_name.asc(), Customer.first_name.asc(), Customer.id.asc()),
        "-last_name": (Customer.last_name.desc(), Customer.first_name.desc(), Customer.id.desc()),
    }[sort]
    stmt = (
        select(Customer)
        .where(*conditions)
        .order_by(*order_by)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    customers = list((await session.execute(stmt)).scalars().all())
    tags_map = await _load_tags_for_customers(
        session, tenant_id=tenant_id, customer_ids=[customer.id for customer in customers]
    )
    return [_to_read(customer, tags_map.get(customer.id, [])) for customer in customers], total


async def create_customer(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    data: CustomerCreate,
    request_id: str | None,
    ip_address: str | None,
) -> CustomerRead:
    phone, phone_normalized = _parse_phone(data.phone)
    email = str(data.email).lower() if data.email is not None else None
    _assert_contact_present(phone, email)

    if phone_normalized is not None and await _phone_taken(
        session, tenant_id=tenant_id, phone_normalized=phone_normalized
    ):
        raise ConflictError("Клиент с таким телефоном уже существует", code="DUPLICATE_PHONE")

    tags = await _validate_tag_ids(session, tenant_id=tenant_id, tag_ids=data.tag_ids)

    customer = Customer(
        tenant_id=tenant_id,
        last_name=data.last_name,
        first_name=data.first_name,
        middle_name=data.middle_name,
        phone=phone,
        phone_normalized=phone_normalized,
        email=email,
        birth_date=data.birth_date,
        notes=data.notes or "",
        status=CustomerStatus.ACTIVE.value,
        created_by_user_id=actor_user_id,
        updated_by_user_id=actor_user_id,
    )
    session.add(customer)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        if _is_phone_conflict(exc):
            raise ConflictError("Клиент с таким телефоном уже существует", code="DUPLICATE_PHONE") from exc
        raise

    for tag in tags:
        session.add(CustomerTag(tenant_id=tenant_id, customer_id=customer.id, tag_id=tag.id))

    record_audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action="CUSTOMER_CREATED",
        entity_type="customer",
        entity_id=customer.id,
        summary=f"Создан клиент {customer.last_name} {customer.first_name}".strip(),
        changes={
            "last_name": customer.last_name,
            "first_name": customer.first_name,
            "middle_name": customer.middle_name,
            "phone": mask_phone(customer.phone),
            "email": mask_email(customer.email),
            "status": customer.status,
            "tag_ids": [str(tag.id) for tag in tags],
        },
        request_id=request_id,
        ip_address=ip_address,
    )
    await session.commit()
    await session.refresh(customer)
    return _to_read(customer, tags)


async def update_customer(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    is_admin: bool,
    customer_id: uuid.UUID,
    data: CustomerUpdate,
    request_id: str | None,
    ip_address: str | None,
) -> CustomerRead:
    customer = await get_customer(session, tenant_id=tenant_id, customer_id=customer_id)
    fields = data.model_dump(exclude_unset=True)
    if not fields:
        return await get_customer_read(session, tenant_id=tenant_id, customer_id=customer_id)

    if "status" in fields and not is_admin:
        raise ForbiddenError("Изменение статуса клиента доступно только администратору")

    new_phone, new_phone_normalized = customer.phone, customer.phone_normalized
    if "phone" in fields:
        new_phone, new_phone_normalized = _parse_phone(fields["phone"])
    new_email = customer.email
    if "email" in fields:
        new_email = str(fields["email"]).lower() if fields["email"] is not None else None

    contact_changed = "phone" in fields or "email" in fields
    if contact_changed:
        _assert_contact_present(new_phone, new_email)
    if (
        new_phone_normalized is not None
        and new_phone_normalized != customer.phone_normalized
        and await _phone_taken(
            session, tenant_id=tenant_id, phone_normalized=new_phone_normalized, exclude_id=customer.id
        )
    ):
        raise ConflictError("Клиент с таким телефоном уже существует", code="DUPLICATE_PHONE")

    changes: dict[str, dict[str, Any]] = {}
    scalar_fields = ("last_name", "first_name", "middle_name", "birth_date", "notes")
    for attr in scalar_fields:
        if attr in fields:
            new_value = fields[attr]
            if attr == "notes" and new_value is None:
                new_value = ""
            old_value = getattr(customer, attr)
            if old_value != new_value:
                changes[attr] = {"from": old_value, "to": new_value}
                setattr(customer, attr, new_value)

    if "phone" in fields and customer.phone != new_phone:
        changes["phone"] = {"from": mask_phone(customer.phone), "to": mask_phone(new_phone)}
        customer.phone = new_phone
        customer.phone_normalized = new_phone_normalized
    if "email" in fields and customer.email != new_email:
        changes["email"] = {"from": mask_email(customer.email), "to": mask_email(new_email)}
        customer.email = new_email
    if "status" in fields:
        new_status = (
            fields["status"].value if isinstance(fields["status"], CustomerStatus) else str(fields["status"])
        )
        if customer.status != new_status:
            changes["status"] = {"from": customer.status, "to": new_status}
            customer.status = new_status

    new_tags: list[Tag] | None = None
    if "tag_ids" in fields:
        old_tags = (await _load_tags_for_customers(session, tenant_id=tenant_id, customer_ids=[customer.id]))[
            customer.id
        ]
        old_ids = sorted(str(tag.id) for tag in old_tags)
        new_ids = sorted({str(item) for item in fields["tag_ids"]})
        if old_ids != new_ids:
            new_tags = await _replace_customer_tags(
                session, tenant_id=tenant_id, customer_id=customer.id, tag_ids=fields["tag_ids"]
            )
            changes["tag_ids"] = {"from": old_ids, "to": new_ids}
        else:
            new_tags = old_tags

    if not changes:
        return await get_customer_read(session, tenant_id=tenant_id, customer_id=customer.id)

    customer.updated_by_user_id = actor_user_id
    archived = "status" in changes and changes["status"]["to"] == CustomerStatus.ARCHIVED.value
    action = "CUSTOMER_ARCHIVED" if archived else "CUSTOMER_UPDATED"
    summary = (
        f"Клиент {customer.last_name} {customer.first_name} архивирован"
        if action == "CUSTOMER_ARCHIVED"
        else f"Изменены данные клиента {customer.last_name} {customer.first_name}".strip()
    )
    record_audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action=action,
        entity_type="customer",
        entity_id=customer.id,
        summary=summary,
        changes=changes,
        request_id=request_id,
        ip_address=ip_address,
    )
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        if _is_phone_conflict(exc):
            raise ConflictError("Клиент с таким телефоном уже существует", code="DUPLICATE_PHONE") from exc
        raise
    await session.refresh(customer)
    tags = (
        new_tags
        if new_tags is not None
        else (await _load_tags_for_customers(session, tenant_id=tenant_id, customer_ids=[customer.id]))[
            customer.id
        ]
    )
    return _to_read(customer, tags)


async def list_interactions(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    customer_id: uuid.UUID,
    page: int,
    page_size: int,
) -> tuple[list[InteractionRead], int]:
    await get_customer(session, tenant_id=tenant_id, customer_id=customer_id)
    total = int(
        await session.scalar(
            select(func.count())
            .select_from(CustomerInteraction)
            .where(CustomerInteraction.tenant_id == tenant_id, CustomerInteraction.customer_id == customer_id)
        )
        or 0
    )
    stmt = (
        select(CustomerInteraction, User.full_name)
        .outerjoin(User, User.id == CustomerInteraction.author_user_id)
        .where(CustomerInteraction.tenant_id == tenant_id, CustomerInteraction.customer_id == customer_id)
        .order_by(CustomerInteraction.created_at.desc(), CustomerInteraction.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    rows = [
        InteractionRead(
            id=interaction.id,
            customer_id=interaction.customer_id,
            type=InteractionType(interaction.type),
            content=interaction.content,
            author_user_id=interaction.author_user_id,
            author_full_name=author_name,
            created_at=interaction.created_at,
        )
        for interaction, author_name in (await session.execute(stmt)).all()
    ]
    return rows, total


async def add_interaction(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    customer_id: uuid.UUID,
    data: InteractionCreate,
) -> InteractionRead:
    await get_customer(session, tenant_id=tenant_id, customer_id=customer_id)
    interaction = CustomerInteraction(
        tenant_id=tenant_id,
        customer_id=customer_id,
        author_user_id=actor_user_id,
        type=data.type.value,
        content=data.content,
    )
    session.add(interaction)
    await session.commit()
    await session.refresh(interaction)
    author_name = await session.scalar(select(User.full_name).where(User.id == actor_user_id))
    return InteractionRead(
        id=interaction.id,
        customer_id=interaction.customer_id,
        type=InteractionType(interaction.type),
        content=interaction.content,
        author_user_id=interaction.author_user_id,
        author_full_name=author_name,
        created_at=interaction.created_at,
    )


# ---------------------------------------------------------------------------
# Tags
# ---------------------------------------------------------------------------


async def list_tags(session: AsyncSession, *, tenant_id: uuid.UUID) -> list[Tag]:
    return list(
        (await session.execute(select(Tag).where(Tag.tenant_id == tenant_id).order_by(Tag.name.asc())))
        .scalars()
        .all()
    )


async def _tag_name_taken(
    session: AsyncSession, *, tenant_id: uuid.UUID, name: str, exclude_id: uuid.UUID | None = None
) -> bool:
    stmt = select(Tag.id).where(Tag.tenant_id == tenant_id, func.lower(Tag.name) == name.lower())
    if exclude_id is not None:
        stmt = stmt.where(Tag.id != exclude_id)
    return (await session.scalar(stmt)) is not None


async def create_tag(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    data: TagCreate,
    request_id: str | None,
    ip_address: str | None,
) -> Tag:
    if await _tag_name_taken(session, tenant_id=tenant_id, name=data.name):
        raise ConflictError("Тег с таким названием уже существует", code="DUPLICATE_NAME")
    tag = Tag(tenant_id=tenant_id, name=data.name, color=data.color)
    session.add(tag)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("Тег с таким названием уже существует", code="DUPLICATE_NAME") from exc
    record_audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action="TAG_CREATED",
        entity_type="tag",
        entity_id=tag.id,
        summary=f"Создан тег «{tag.name}»",
        changes={"name": tag.name, "color": tag.color},
        request_id=request_id,
        ip_address=ip_address,
    )
    await session.commit()
    await session.refresh(tag)
    return tag


async def update_tag(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    tag_id: uuid.UUID,
    data: TagUpdate,
    request_id: str | None,
    ip_address: str | None,
) -> Tag:
    tag = await session.scalar(select(Tag).where(Tag.tenant_id == tenant_id, Tag.id == tag_id))
    if tag is None:
        raise NotFoundError("Тег не найден")
    fields = data.model_dump(exclude_unset=True)
    if not fields:
        return tag
    if "name" in fields and fields["name"].lower() != tag.name.lower():
        if await _tag_name_taken(session, tenant_id=tenant_id, name=fields["name"], exclude_id=tag.id):
            raise ConflictError("Тег с таким названием уже существует", code="DUPLICATE_NAME")
    changes: dict[str, dict[str, Any]] = {}
    for attr in ("name", "color"):
        if attr in fields and getattr(tag, attr) != fields[attr]:
            changes[attr] = {"from": getattr(tag, attr), "to": fields[attr]}
            setattr(tag, attr, fields[attr])
    if not changes:
        return tag
    record_audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action="TAG_UPDATED",
        entity_type="tag",
        entity_id=tag.id,
        summary=f"Изменён тег «{tag.name}»",
        changes=changes,
        request_id=request_id,
        ip_address=ip_address,
    )
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("Тег с таким названием уже существует", code="DUPLICATE_NAME") from exc
    await session.refresh(tag)
    return tag


async def delete_tag(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    tag_id: uuid.UUID,
    request_id: str | None,
    ip_address: str | None,
) -> None:
    tag = await session.scalar(select(Tag).where(Tag.tenant_id == tenant_id, Tag.id == tag_id))
    if tag is None:
        raise NotFoundError("Тег не найден")
    name = tag.name
    await session.delete(tag)
    record_audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action="TAG_DELETED",
        entity_type="tag",
        entity_id=tag_id,
        summary=f"Удалён тег «{name}»",
        request_id=request_id,
        ip_address=ip_address,
    )
    await session.commit()
