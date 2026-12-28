"""Pure checks that schedule changes do not break future active appointments."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from zoneinfo import ZoneInfo

from app.modules.scheduling.appointments_port import AppointmentWindow
from app.modules.scheduling.intervals import (
    MinuteInterval,
    OverrideIntervalTuple,
    WeeklyRuleTuple,
    effective_for_day,
    local_intervals_to_utc,
)


@dataclass(frozen=True)
class OverrideData:
    kind: str
    intervals: tuple[OverrideIntervalTuple, ...] = ()


@dataclass(frozen=True)
class TimeOffRange:
    start_date: date
    end_date: date

    def covers(self, day: date) -> bool:
        return self.start_date <= day <= self.end_date


def appointment_fits(
    appointment: AppointmentWindow,
    *,
    day: date,
    tz: ZoneInfo,
    local_intervals: Sequence[MinuteInterval],
) -> bool:
    """True when the appointment's full blocked window fits one work interval."""
    if not local_intervals:
        return False
    utc_intervals = local_intervals_to_utc(day, local_intervals, tz)
    return any(
        interval_start <= appointment.blocked_start_at and appointment.blocked_end_at <= interval_end
        for interval_start, interval_end in utc_intervals
    )


def weekly_change_conflicts(
    appointments: Iterable[AppointmentWindow],
    *,
    tz: ZoneInfo,
    weekly_rules: Sequence[WeeklyRuleTuple],
    overrides: Mapping[date, OverrideData],
    time_off: Sequence[TimeOffRange],
) -> list[AppointmentWindow]:
    """Appointments broken by replacing weekly rules.

    Dates with an active override or time off do not use weekly rules and are
    therefore unaffected by a weekly change.
    """
    conflicts: list[AppointmentWindow] = []
    for appointment in appointments:
        local_date = appointment.starts_at.astimezone(tz).date()
        if local_date in overrides or any(item.covers(local_date) for item in time_off):
            continue
        intervals = effective_for_day(
            weekday=local_date.weekday(),
            weekly_rules=weekly_rules,
        )
        if not appointment_fits(appointment, day=local_date, tz=tz, local_intervals=intervals):
            conflicts.append(appointment)
    return conflicts


def override_change_conflicts(
    appointments: Iterable[AppointmentWindow],
    *,
    day: date,
    tz: ZoneInfo,
    override: OverrideData | None,
    weekly_rules: Sequence[WeeklyRuleTuple],
    time_off: Sequence[TimeOffRange],
) -> list[AppointmentWindow]:
    """Appointments broken by setting (or deleting) an override for one date."""
    if any(item.covers(day) for item in time_off):
        return []
    intervals = effective_for_day(
        weekday=day.weekday(),
        weekly_rules=weekly_rules,
        override_kind=override.kind if override is not None else None,
        override_intervals=override.intervals if override is not None else (),
    )
    conflicts: list[AppointmentWindow] = []
    for appointment in appointments:
        if appointment.starts_at.astimezone(tz).date() != day:
            continue
        if not appointment_fits(appointment, day=day, tz=tz, local_intervals=intervals):
            conflicts.append(appointment)
    return conflicts


def time_off_conflicts(
    appointments: Iterable[AppointmentWindow],
    *,
    start_date: date,
    end_date: date,
    tz: ZoneInfo,
) -> list[AppointmentWindow]:
    conflicts: list[AppointmentWindow] = []
    for appointment in appointments:
        local_date = appointment.starts_at.astimezone(tz).date()
        if start_date <= local_date <= end_date:
            conflicts.append(appointment)
    return conflicts


def local_date_range(appointments: Sequence[AppointmentWindow], *, tz: ZoneInfo) -> tuple[date, date] | None:
    if not appointments:
        return None
    dates = [appointment.starts_at.astimezone(tz).date() for appointment in appointments]
    return min(dates), max(dates)
