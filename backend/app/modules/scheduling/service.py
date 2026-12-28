import uuid
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.modules.audit.service import record_audit
from app.modules.catalog.models import Service
from app.modules.employees.enums import EmployeeStatus
from app.modules.employees.models import Employee, EmployeeService
from app.modules.scheduling.appointments_port import (
    AppointmentWindow,
    load_busy_intervals,
    load_future_active_appointments,
)
from app.modules.scheduling.conflicts import (
    OverrideData,
    TimeOffRange,
    local_date_range,
    override_change_conflicts,
    time_off_conflicts,
    weekly_change_conflicts,
)
from app.modules.scheduling.enums import ScheduleOverrideKind, ScheduleRuleKind
from app.modules.scheduling.intervals import (
    OverrideIntervalTuple,
    WeeklyRuleTuple,
    dates_within_advance,
    effective_for_day,
    format_minutes,
    generate_slots,
    intervals_overlap,
    local_boundary_to_utc,
    to_minutes,
)
from app.modules.scheduling.models import (
    ScheduleOverride,
    ScheduleOverrideInterval,
    TimeOff,
    WeeklyScheduleRule,
)
from app.modules.scheduling.schemas import (
    AvailabilityDayRead,
    AvailabilityRead,
    AvailabilitySlotRead,
    EmployeeScheduleRead,
    OverrideIntervalRead,
    ScheduleOverrideRead,
    ScheduleOverrideUpsert,
    TimeOffCreate,
    TimeOffRead,
    WeeklyRuleRead,
    WeeklyScheduleUpdate,
)
from app.modules.tenants.models import Tenant

MAX_AVAILABILITY_DAYS = 31


def _field_error(field: str, message: str) -> ValidationAppError:
    return ValidationAppError(details={"fields": [{"path": field, "message": message}]})


def _minutes_to_time(minutes: int) -> time:
    hours, mins = divmod(minutes, 60)
    return time(hours, mins)


def _iso_utc(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _validate_optional_range(date_from: date | None, date_to: date | None) -> None:
    if date_from is not None and date_to is not None and date_from > date_to:
        raise _field_error("date_from", "Дата начала не может быть позже даты окончания")


def _validate_availability_range(date_from: date, date_to: date) -> None:
    if date_from > date_to:
        raise _field_error("date_from", "Дата начала не может быть позже даты окончания")
    if (date_to - date_from).days + 1 > MAX_AVAILABILITY_DAYS:
        raise _field_error(
            "date_to", f"Диапазон доступности не должен превышать {MAX_AVAILABILITY_DAYS} дней"
        )


def _conflict_details(appointments: list[AppointmentWindow]) -> dict[str, object]:
    ordered = sorted(appointments, key=lambda item: (item.starts_at, str(item.id)))
    return {
        "appointments": [
            {
                "id": str(item.id),
                "customer_id": str(item.customer_id),
                "service_id": str(item.service_id),
                "status": item.status,
                "starts_at": _iso_utc(item.starts_at),
                "ends_at": _iso_utc(item.ends_at),
                "blocked_start_at": _iso_utc(item.blocked_start_at),
                "blocked_end_at": _iso_utc(item.blocked_end_at),
            }
            for item in ordered
        ]
    }


def _raise_schedule_conflict(appointments: list[AppointmentWindow]) -> None:
    raise ConflictError(
        "Изменения расписания конфликтуют с активными записями",
        code="SCHEDULE_CONFLICTS_WITH_APPOINTMENTS",
        details=_conflict_details(appointments),
    )


async def _get_employee(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    employee_id: uuid.UUID,
    for_update: bool = False,
) -> Employee:
    stmt = select(Employee).where(Employee.tenant_id == tenant_id, Employee.id == employee_id)
    if for_update:
        stmt = stmt.with_for_update()
    employee = await session.scalar(stmt)
    if employee is None:
        raise NotFoundError("Сотрудник не найден")
    return employee


# ---------------------------------------------------------------------------
# Loading helpers
# ---------------------------------------------------------------------------


async def _load_weekly(
    session: AsyncSession, *, tenant_id: uuid.UUID, employee_id: uuid.UUID
) -> list[WeeklyScheduleRule]:
    stmt = (
        select(WeeklyScheduleRule)
        .where(
            WeeklyScheduleRule.tenant_id == tenant_id,
            WeeklyScheduleRule.employee_id == employee_id,
        )
        .order_by(
            WeeklyScheduleRule.weekday.asc(),
            WeeklyScheduleRule.start_time.asc(),
            WeeklyScheduleRule.end_time.asc(),
            WeeklyScheduleRule.kind.asc(),
            WeeklyScheduleRule.id.asc(),
        )
    )
    return list((await session.execute(stmt)).scalars().all())


def _weekly_tuples(rules: list[WeeklyScheduleRule]) -> list[WeeklyRuleTuple]:
    return sorted(
        (
            rule.weekday,
            to_minutes(rule.start_time),
            to_minutes(rule.end_time),
            rule.kind,
        )
        for rule in rules
    )


def _weekly_audit(tuples: list[WeeklyRuleTuple]) -> list[dict[str, object]]:
    return [
        {
            "weekday": weekday,
            "start_time": format_minutes(start),
            "end_time": format_minutes(end),
            "kind": kind,
        }
        for weekday, start, end, kind in tuples
    ]


async def _load_overrides(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    employee_id: uuid.UUID,
    date_from: date | None = None,
    date_to: date | None = None,
) -> list[ScheduleOverride]:
    stmt = select(ScheduleOverride).where(
        ScheduleOverride.tenant_id == tenant_id,
        ScheduleOverride.employee_id == employee_id,
    )
    if date_from is not None:
        stmt = stmt.where(ScheduleOverride.date >= date_from)
    if date_to is not None:
        stmt = stmt.where(ScheduleOverride.date <= date_to)
    stmt = stmt.order_by(ScheduleOverride.date.asc(), ScheduleOverride.id.asc())
    return list((await session.execute(stmt)).scalars().all())


async def _load_override_intervals(
    session: AsyncSession, *, override_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[ScheduleOverrideInterval]]:
    mapping: dict[uuid.UUID, list[ScheduleOverrideInterval]] = {item: [] for item in override_ids}
    if not override_ids:
        return mapping
    stmt = (
        select(ScheduleOverrideInterval)
        .where(ScheduleOverrideInterval.override_id.in_(override_ids))
        .order_by(
            ScheduleOverrideInterval.start_time.asc(),
            ScheduleOverrideInterval.end_time.asc(),
            ScheduleOverrideInterval.kind.asc(),
        )
    )
    for interval in (await session.execute(stmt)).scalars().all():
        mapping.setdefault(interval.override_id, []).append(interval)
    return mapping


def _override_data(override: ScheduleOverride, intervals: list[ScheduleOverrideInterval]) -> OverrideData:
    tuples: list[OverrideIntervalTuple] = sorted(
        (to_minutes(item.start_time), to_minutes(item.end_time), item.kind) for item in intervals
    )
    return OverrideData(kind=override.kind, intervals=tuple(tuples))


def _override_audit(data: OverrideData | None, note: str | None) -> dict[str, object] | None:
    if data is None:
        return None
    return {
        "kind": data.kind,
        "note": note,
        "intervals": [
            {
                "start_time": format_minutes(start),
                "end_time": format_minutes(end),
                "kind": kind,
            }
            for start, end, kind in data.intervals
        ],
    }


def _override_read(
    override: ScheduleOverride, intervals: list[ScheduleOverrideInterval]
) -> ScheduleOverrideRead:
    return ScheduleOverrideRead(
        date=override.date,
        kind=ScheduleOverrideKind(override.kind),
        note=override.note,
        intervals=[
            OverrideIntervalRead(
                start_time=item.start_time,
                end_time=item.end_time,
                kind=ScheduleRuleKind(item.kind),
            )
            for item in sorted(
                intervals,
                key=lambda row: (row.start_time, row.end_time, row.kind),
            )
        ],
    )


async def _load_time_off(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    employee_id: uuid.UUID,
    date_from: date | None = None,
    date_to: date | None = None,
) -> list[TimeOff]:
    stmt = select(TimeOff).where(TimeOff.tenant_id == tenant_id, TimeOff.employee_id == employee_id)
    if date_from is not None:
        stmt = stmt.where(TimeOff.end_date >= date_from)
    if date_to is not None:
        stmt = stmt.where(TimeOff.start_date <= date_to)
    stmt = stmt.order_by(TimeOff.start_date.asc(), TimeOff.id.asc())
    return list((await session.execute(stmt)).scalars().all())


# ---------------------------------------------------------------------------
# Schedule reads
# ---------------------------------------------------------------------------


async def get_schedule(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    employee_id: uuid.UUID,
    date_from: date | None = None,
    date_to: date | None = None,
) -> EmployeeScheduleRead:
    _validate_optional_range(date_from, date_to)
    await _get_employee(session, tenant_id=tenant_id, employee_id=employee_id)

    rules = await _load_weekly(session, tenant_id=tenant_id, employee_id=employee_id)
    overrides = await _load_overrides(
        session,
        tenant_id=tenant_id,
        employee_id=employee_id,
        date_from=date_from,
        date_to=date_to,
    )
    intervals_map = await _load_override_intervals(session, override_ids=[item.id for item in overrides])
    time_off = await _load_time_off(
        session,
        tenant_id=tenant_id,
        employee_id=employee_id,
        date_from=date_from,
        date_to=date_to,
    )
    return EmployeeScheduleRead(
        employee_id=employee_id,
        weekly_rules=[
            WeeklyRuleRead(
                id=rule.id,
                weekday=rule.weekday,
                start_time=rule.start_time,
                end_time=rule.end_time,
                kind=ScheduleRuleKind(rule.kind),
            )
            for rule in rules
        ],
        overrides=[_override_read(override, intervals_map.get(override.id, [])) for override in overrides],
        time_off=[TimeOffRead.model_validate(item) for item in time_off],
    )


async def list_time_off(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    employee_id: uuid.UUID,
    date_from: date | None = None,
    date_to: date | None = None,
) -> list[TimeOffRead]:
    _validate_optional_range(date_from, date_to)
    await _get_employee(session, tenant_id=tenant_id, employee_id=employee_id)
    rows = await _load_time_off(
        session,
        tenant_id=tenant_id,
        employee_id=employee_id,
        date_from=date_from,
        date_to=date_to,
    )
    return [TimeOffRead.model_validate(item) for item in rows]


# ---------------------------------------------------------------------------
# Weekly schedule
# ---------------------------------------------------------------------------


async def set_weekly_rules(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    tenant_timezone: str,
    actor_user_id: uuid.UUID,
    employee_id: uuid.UUID,
    data: WeeklyScheduleUpdate,
    request_id: str | None,
    ip_address: str | None,
) -> list[WeeklyRuleRead]:
    employee = await _get_employee(session, tenant_id=tenant_id, employee_id=employee_id, for_update=True)
    tz = ZoneInfo(tenant_timezone)

    candidate_map: dict[WeeklyRuleTuple, None] = {}
    for rule in data.rules:
        key: WeeklyRuleTuple = (
            rule.weekday,
            to_minutes(rule.start_time),
            to_minutes(rule.end_time),
            rule.kind.value,
        )
        candidate_map[key] = None
    candidates = sorted(candidate_map)

    current_rules = await _load_weekly(session, tenant_id=tenant_id, employee_id=employee_id)
    current_tuples = _weekly_tuples(current_rules)
    if candidates == current_tuples:
        return [
            WeeklyRuleRead(
                id=rule.id,
                weekday=rule.weekday,
                start_time=rule.start_time,
                end_time=rule.end_time,
                kind=ScheduleRuleKind(rule.kind),
            )
            for rule in current_rules
        ]

    now = datetime.now(UTC)
    appointments = await load_future_active_appointments(
        session, tenant_id=tenant_id, employee_id=employee_id, now=now
    )
    date_range = local_date_range(appointments, tz=tz)
    if date_range is not None:
        first_date, last_date = date_range
        overrides = await _load_overrides(
            session,
            tenant_id=tenant_id,
            employee_id=employee_id,
            date_from=first_date,
            date_to=last_date,
        )
        override_intervals = await _load_override_intervals(
            session, override_ids=[item.id for item in overrides]
        )
        overrides_data = {
            item.date: _override_data(item, override_intervals.get(item.id, [])) for item in overrides
        }
        time_off = await _load_time_off(
            session,
            tenant_id=tenant_id,
            employee_id=employee_id,
            date_from=first_date,
            date_to=last_date,
        )
        time_off_ranges = [TimeOffRange(item.start_date, item.end_date) for item in time_off]
        conflicts = weekly_change_conflicts(
            appointments,
            tz=tz,
            weekly_rules=candidates,
            overrides=overrides_data,
            time_off=time_off_ranges,
        )
        if conflicts:
            _raise_schedule_conflict(conflicts)

    await session.execute(
        delete(WeeklyScheduleRule).where(
            WeeklyScheduleRule.tenant_id == tenant_id,
            WeeklyScheduleRule.employee_id == employee.id,
        )
    )
    for weekday, start, end, kind in candidates:
        session.add(
            WeeklyScheduleRule(
                tenant_id=tenant_id,
                employee_id=employee.id,
                weekday=weekday,
                start_time=_minutes_to_time(start),
                end_time=_minutes_to_time(end),
                kind=kind,
            )
        )
    record_audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action="SCHEDULE_UPDATED",
        entity_type="employee",
        entity_id=employee.id,
        summary=(
            f"Изменено недельное расписание сотрудника {employee.last_name} {employee.first_name}"
        ).strip(),
        changes={
            "weekly_rules": {
                "from": _weekly_audit(current_tuples),
                "to": _weekly_audit(candidates),
            }
        },
        request_id=request_id,
        ip_address=ip_address,
    )
    await session.commit()
    updated = await _load_weekly(session, tenant_id=tenant_id, employee_id=employee_id)
    return [
        WeeklyRuleRead(
            id=rule.id,
            weekday=rule.weekday,
            start_time=rule.start_time,
            end_time=rule.end_time,
            kind=ScheduleRuleKind(rule.kind),
        )
        for rule in updated
    ]


# ---------------------------------------------------------------------------
# Date overrides
# ---------------------------------------------------------------------------


async def upsert_override(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    tenant_timezone: str,
    actor_user_id: uuid.UUID,
    employee_id: uuid.UUID,
    day: date,
    data: ScheduleOverrideUpsert,
    request_id: str | None,
    ip_address: str | None,
) -> ScheduleOverrideRead:
    employee = await _get_employee(session, tenant_id=tenant_id, employee_id=employee_id, for_update=True)
    tz = ZoneInfo(tenant_timezone)

    existing = await session.scalar(
        select(ScheduleOverride).where(
            ScheduleOverride.tenant_id == tenant_id,
            ScheduleOverride.employee_id == employee_id,
            ScheduleOverride.date == day,
        )
    )
    old_intervals: list[ScheduleOverrideInterval] = []
    old_data: OverrideData | None = None
    old_note: str | None = None
    if existing is not None:
        old_note = existing.note
        intervals_map = await _load_override_intervals(session, override_ids=[existing.id])
        old_intervals = intervals_map.get(existing.id, [])
        old_data = _override_data(existing, old_intervals)

    raw_new: list[OverrideIntervalTuple] = sorted(
        {(to_minutes(item.start_time), to_minutes(item.end_time), item.kind.value) for item in data.intervals}
    )
    if data.kind == ScheduleOverrideKind.CUSTOM_HOURS:
        new_data = OverrideData(kind=data.kind.value, intervals=tuple(raw_new))
    else:
        new_data = OverrideData(kind=data.kind.value, intervals=())

    if (
        existing is not None
        and existing.kind == data.kind.value
        and existing.note == data.note
        and old_data == new_data
    ):
        return _override_read(existing, old_intervals)

    appointments = await load_future_active_appointments(
        session, tenant_id=tenant_id, employee_id=employee_id, now=datetime.now(UTC)
    )
    if appointments:
        weekly = await _load_weekly(session, tenant_id=tenant_id, employee_id=employee_id)
        time_off = await _load_time_off(
            session,
            tenant_id=tenant_id,
            employee_id=employee_id,
            date_from=day,
            date_to=day,
        )
        conflicts = override_change_conflicts(
            appointments,
            day=day,
            tz=tz,
            override=new_data,
            weekly_rules=_weekly_tuples(weekly),
            time_off=[TimeOffRange(item.start_date, item.end_date) for item in time_off],
        )
        if conflicts:
            _raise_schedule_conflict(conflicts)

    if existing is None:
        existing = ScheduleOverride(
            tenant_id=tenant_id,
            employee_id=employee_id,
            date=day,
            kind=new_data.kind,
            note=data.note,
        )
        session.add(existing)
        await session.flush()
    else:
        existing.kind = new_data.kind
        existing.note = data.note
        await session.execute(
            delete(ScheduleOverrideInterval).where(ScheduleOverrideInterval.override_id == existing.id)
        )

    for start, end, kind in new_data.intervals:
        session.add(
            ScheduleOverrideInterval(
                override_id=existing.id,
                start_time=_minutes_to_time(start),
                end_time=_minutes_to_time(end),
                kind=kind,
            )
        )
    record_audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action="SCHEDULE_UPDATED",
        entity_type="employee",
        entity_id=employee.id,
        summary=(
            f"Изменено расписание сотрудника {employee.last_name} {employee.first_name} на {day.isoformat()}"
        ).strip(),
        changes={
            "date": day.isoformat(),
            "override": {
                "from": _override_audit(old_data, old_note),
                "to": _override_audit(new_data, data.note),
            },
        },
        request_id=request_id,
        ip_address=ip_address,
    )
    await session.commit()

    saved = await session.scalar(
        select(ScheduleOverride).where(
            ScheduleOverride.tenant_id == tenant_id,
            ScheduleOverride.employee_id == employee_id,
            ScheduleOverride.date == day,
        )
    )
    if saved is None:  # pragma: no cover - defensive
        raise NotFoundError("Индивидуальное расписание не найдено")
    intervals_map = await _load_override_intervals(session, override_ids=[saved.id])
    return _override_read(saved, intervals_map.get(saved.id, []))


async def delete_override(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    tenant_timezone: str,
    actor_user_id: uuid.UUID,
    employee_id: uuid.UUID,
    day: date,
    request_id: str | None,
    ip_address: str | None,
) -> None:
    employee = await _get_employee(session, tenant_id=tenant_id, employee_id=employee_id, for_update=True)
    tz = ZoneInfo(tenant_timezone)
    override = await session.scalar(
        select(ScheduleOverride).where(
            ScheduleOverride.tenant_id == tenant_id,
            ScheduleOverride.employee_id == employee_id,
            ScheduleOverride.date == day,
        )
    )
    if override is None:
        raise NotFoundError("Индивидуальное расписание на эту дату не найдено")

    intervals_map = await _load_override_intervals(session, override_ids=[override.id])
    old_intervals = intervals_map.get(override.id, [])
    old_data = _override_data(override, old_intervals)

    appointments = await load_future_active_appointments(
        session, tenant_id=tenant_id, employee_id=employee_id, now=datetime.now(UTC)
    )
    if appointments:
        weekly = await _load_weekly(session, tenant_id=tenant_id, employee_id=employee_id)
        time_off = await _load_time_off(
            session,
            tenant_id=tenant_id,
            employee_id=employee_id,
            date_from=day,
            date_to=day,
        )
        conflicts = override_change_conflicts(
            appointments,
            day=day,
            tz=tz,
            override=None,
            weekly_rules=_weekly_tuples(weekly),
            time_off=[TimeOffRange(item.start_date, item.end_date) for item in time_off],
        )
        if conflicts:
            _raise_schedule_conflict(conflicts)

    await session.delete(override)
    record_audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action="SCHEDULE_UPDATED",
        entity_type="employee",
        entity_id=employee.id,
        summary=(
            f"Удалено индивидуальное расписание сотрудника "
            f"{employee.last_name} {employee.first_name} на {day.isoformat()}"
        ).strip(),
        changes={
            "date": day.isoformat(),
            "override": {
                "from": _override_audit(old_data, override.note),
                "to": None,
            },
        },
        request_id=request_id,
        ip_address=ip_address,
    )
    await session.commit()


# ---------------------------------------------------------------------------
# Time off
# ---------------------------------------------------------------------------


async def create_time_off(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    tenant_timezone: str,
    actor_user_id: uuid.UUID,
    employee_id: uuid.UUID,
    data: TimeOffCreate,
    request_id: str | None,
    ip_address: str | None,
) -> TimeOffRead:
    employee = await _get_employee(session, tenant_id=tenant_id, employee_id=employee_id, for_update=True)
    tz = ZoneInfo(tenant_timezone)
    appointments = await load_future_active_appointments(
        session, tenant_id=tenant_id, employee_id=employee_id, now=datetime.now(UTC)
    )
    if appointments:
        conflicts = time_off_conflicts(
            appointments,
            start_date=data.start_date,
            end_date=data.end_date,
            tz=tz,
        )
        if conflicts:
            _raise_schedule_conflict(conflicts)

    time_off = TimeOff(
        tenant_id=tenant_id,
        employee_id=employee_id,
        start_date=data.start_date,
        end_date=data.end_date,
        reason=data.reason,
        created_by_user_id=actor_user_id,
    )
    session.add(time_off)
    await session.flush()
    record_audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action="TIME_OFF_CREATED",
        entity_type="employee",
        entity_id=employee.id,
        summary=(
            f"Оформлен отпуск сотрудника {employee.last_name} {employee.first_name} "
            f"с {data.start_date.isoformat()} по {data.end_date.isoformat()}"
        ).strip(),
        changes={"start_date": data.start_date, "end_date": data.end_date},
        request_id=request_id,
        ip_address=ip_address,
    )
    await session.commit()
    await session.refresh(time_off)
    return TimeOffRead.model_validate(time_off)


async def delete_time_off(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    employee_id: uuid.UUID,
    time_off_id: uuid.UUID,
    request_id: str | None,
    ip_address: str | None,
) -> None:
    employee = await _get_employee(session, tenant_id=tenant_id, employee_id=employee_id, for_update=True)
    time_off = await session.scalar(
        select(TimeOff).where(
            TimeOff.tenant_id == tenant_id,
            TimeOff.employee_id == employee_id,
            TimeOff.id == time_off_id,
        )
    )
    if time_off is None:
        raise NotFoundError("Период отсутствия не найден")
    start_date, end_date = time_off.start_date, time_off.end_date
    await session.delete(time_off)
    record_audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action="TIME_OFF_DELETED",
        entity_type="employee",
        entity_id=employee.id,
        summary=(
            f"Удалён отпуск сотрудника {employee.last_name} {employee.first_name} "
            f"с {start_date.isoformat()} по {end_date.isoformat()}"
        ).strip(),
        changes={"time_off_id": time_off_id, "start_date": start_date, "end_date": end_date},
        request_id=request_id,
        ip_address=ip_address,
    )
    await session.commit()


# ---------------------------------------------------------------------------
# Availability
# ---------------------------------------------------------------------------


async def ensure_service_available_for_employee(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    service: Service,
    employee: Employee,
) -> None:
    link_exists = (
        await session.scalar(
            select(EmployeeService.employee_id).where(
                EmployeeService.tenant_id == tenant_id,
                EmployeeService.employee_id == employee.id,
                EmployeeService.service_id == service.id,
            )
        )
        is not None
    )
    if not service.is_active or employee.status != EmployeeStatus.ACTIVE.value or not link_exists:
        raise ValidationAppError(
            "Услуга недоступна для выбранного сотрудника",
            code="SERVICE_NOT_AVAILABLE_FOR_EMPLOYEE",
            details={"service_id": str(service.id), "employee_id": str(employee.id)},
        )


async def _effective_day_schedule(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    employee_id: uuid.UUID,
    day: date,
) -> list[tuple[int, int]]:
    weekly = await _load_weekly(session, tenant_id=tenant_id, employee_id=employee_id)
    overrides = await _load_overrides(
        session, tenant_id=tenant_id, employee_id=employee_id, date_from=day, date_to=day
    )
    intervals_map = await _load_override_intervals(session, override_ids=[item.id for item in overrides])
    override = None
    if overrides:
        override = _override_data(overrides[0], intervals_map.get(overrides[0].id, []))
    time_off = await _load_time_off(
        session, tenant_id=tenant_id, employee_id=employee_id, date_from=day, date_to=day
    )
    is_off = any(TimeOffRange(item.start_date, item.end_date).covers(day) for item in time_off)
    return effective_for_day(
        weekday=day.weekday(),
        weekly_rules=_weekly_tuples(weekly),
        override_kind=override.kind if override is not None else None,
        override_intervals=override.intervals if override is not None else (),
        is_time_off=is_off,
    )


async def ensure_slot_bookable(
    session: AsyncSession,
    *,
    tenant: Tenant,
    service: Service,
    employee: Employee,
    starts_at: datetime,
    exclude_appointment_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> None:
    """Validate that starts_at is a bookable slot for service and employee.

    Structural schedule violations (inactive/unlinked service or employee,
    outside the booking window, wrong step, buffers not fitting, lead time)
    raise 422 VALIDATION_ERROR. Overlap with another active appointment raises
    409 APPOINTMENT_SLOT_CONFLICT. The database exclusion constraint remains
    the source of truth under concurrency; callers should lock the employee
    row when they need schedule changes and bookings to serialize.
    """
    await ensure_service_available_for_employee(
        session, tenant_id=tenant.id, service=service, employee=employee
    )
    tz = ZoneInfo(tenant.timezone)
    current = (now or datetime.now(UTC)).astimezone(UTC)
    start_utc = starts_at.astimezone(UTC)
    day = start_utc.astimezone(tz).date()
    today = current.astimezone(tz).date()
    if not (today <= day <= today + timedelta(days=tenant.max_advance_days)):
        raise _field_error("starts_at", "Дата записи вне допустимого окна бронирования")

    local_intervals = await _effective_day_schedule(
        session, tenant_id=tenant.id, employee_id=employee.id, day=day
    )
    structural_slots = generate_slots(
        day=day,
        local_intervals=local_intervals,
        tz=tz,
        duration_minutes=service.duration_minutes,
        buffer_before_minutes=service.buffer_before_minutes,
        buffer_after_minutes=service.buffer_after_minutes,
        slot_step_minutes=tenant.slot_step_minutes,
        now=current,
        min_lead_minutes=tenant.min_lead_minutes,
    )
    if not any(slot.start_at == start_utc for slot in structural_slots):
        raise _field_error("starts_at", "Выбранное время недоступно для записи")

    range_start = local_boundary_to_utc(day, 0, tz)
    range_end = local_boundary_to_utc(day + timedelta(days=1), 0, tz)
    busy = await load_busy_intervals(
        session,
        tenant_id=tenant.id,
        employee_id=employee.id,
        range_start=range_start,
        range_end=range_end,
        exclude_appointment_id=exclude_appointment_id,
    )
    blocked_start = start_utc - timedelta(minutes=service.buffer_before_minutes)
    ends_at = start_utc + timedelta(minutes=service.duration_minutes)
    blocked_end = ends_at + timedelta(minutes=service.buffer_after_minutes)
    if any(
        intervals_overlap(busy_start, busy_end, blocked_start, blocked_end) for busy_start, busy_end in busy
    ):
        raise ConflictError(
            "Выбранное время уже занято",
            code="APPOINTMENT_SLOT_CONFLICT",
            details={
                "employee_id": str(employee.id),
                "starts_at": _iso_utc(start_utc),
                "ends_at": _iso_utc(ends_at),
            },
        )


async def get_availability(
    session: AsyncSession,
    *,
    tenant: Tenant,
    service_id: uuid.UUID,
    employee_id: uuid.UUID,
    date_from: date,
    date_to: date,
    now: datetime | None = None,
) -> AvailabilityRead:
    _validate_availability_range(date_from, date_to)

    service = await session.scalar(
        select(Service).where(Service.tenant_id == tenant.id, Service.id == service_id)
    )
    if service is None:
        raise NotFoundError("Услуга не найдена")
    employee = await _get_employee(session, tenant_id=tenant.id, employee_id=employee_id)
    await ensure_service_available_for_employee(
        session, tenant_id=tenant.id, service=service, employee=employee
    )

    tz = ZoneInfo(tenant.timezone)
    current = (now or datetime.now(UTC)).astimezone(UTC)
    today = current.astimezone(tz).date()
    days = dates_within_advance(date_from, date_to, today=today, max_advance_days=tenant.max_advance_days)
    if not days:
        return AvailabilityRead(
            timezone=tenant.timezone, service_id=service.id, employee_id=employee.id, days=[]
        )

    first_day, last_day = days[0], days[-1]
    weekly = await _load_weekly(session, tenant_id=tenant.id, employee_id=employee.id)
    weekly_tuples = _weekly_tuples(weekly)
    overrides = await _load_overrides(
        session,
        tenant_id=tenant.id,
        employee_id=employee.id,
        date_from=first_day,
        date_to=last_day,
    )
    intervals_map = await _load_override_intervals(session, override_ids=[item.id for item in overrides])
    overrides_data = {item.date: _override_data(item, intervals_map.get(item.id, [])) for item in overrides}
    time_off = await _load_time_off(
        session,
        tenant_id=tenant.id,
        employee_id=employee.id,
        date_from=first_day,
        date_to=last_day,
    )
    time_off_ranges = [TimeOffRange(item.start_date, item.end_date) for item in time_off]

    range_start = local_boundary_to_utc(first_day, 0, tz)
    range_end = local_boundary_to_utc(last_day + timedelta(days=1), 0, tz)
    busy = await load_busy_intervals(
        session,
        tenant_id=tenant.id,
        employee_id=employee.id,
        range_start=range_start,
        range_end=range_end,
    )

    result_days: list[AvailabilityDayRead] = []
    for day in days:
        is_off = any(item.covers(day) for item in time_off_ranges)
        override = overrides_data.get(day)
        local_intervals = effective_for_day(
            weekday=day.weekday(),
            weekly_rules=weekly_tuples,
            override_kind=override.kind if override is not None else None,
            override_intervals=override.intervals if override is not None else (),
            is_time_off=is_off,
        )
        slots = generate_slots(
            day=day,
            local_intervals=local_intervals,
            tz=tz,
            duration_minutes=service.duration_minutes,
            buffer_before_minutes=service.buffer_before_minutes,
            buffer_after_minutes=service.buffer_after_minutes,
            slot_step_minutes=tenant.slot_step_minutes,
            now=current,
            min_lead_minutes=tenant.min_lead_minutes,
            busy_intervals=busy,
        )
        result_days.append(
            AvailabilityDayRead(
                date=day,
                slots=[AvailabilitySlotRead(start_at=slot.start_at, end_at=slot.end_at) for slot in slots],
            )
        )
    return AvailabilityRead(
        timezone=tenant.timezone,
        service_id=service.id,
        employee_id=employee.id,
        days=result_days,
    )
