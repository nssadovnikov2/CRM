"""Pure interval arithmetic and slot generation for schedules.

All schedule rules are stored as local wall-clock minutes within a day in the
organization timezone. This module converts effective intervals to UTC and
generates bookable slots without touching the database.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

MinuteInterval = tuple[int, int]
WeeklyRuleTuple = tuple[int, int, int, str]  # weekday, start, end, kind
OverrideIntervalTuple = tuple[int, int, str]  # start, end, kind


@dataclass(frozen=True)
class Slot:
    start_at: datetime
    end_at: datetime


def to_minutes(value: time) -> int:
    return value.hour * 60 + value.minute


def format_minutes(minutes: int) -> str:
    hours, mins = divmod(minutes, 60)
    return f"{hours:02d}:{mins:02d}"


def merge_intervals(intervals: Iterable[MinuteInterval]) -> list[MinuteInterval]:
    items = sorted((start, end) for start, end in intervals if start < end)
    if not items:
        return []
    merged: list[MinuteInterval] = [items[0]]
    for start, end in items[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    return merged


def subtract_intervals(
    base: Iterable[MinuteInterval], holes: Iterable[MinuteInterval]
) -> list[MinuteInterval]:
    merged_holes = merge_intervals(holes)
    result: list[MinuteInterval] = []
    for start, end in merge_intervals(base):
        cursor = start
        for hole_start, hole_end in merged_holes:
            if hole_end <= cursor:
                continue
            if hole_start >= end:
                break
            if hole_start > cursor:
                result.append((cursor, min(hole_start, end)))
            cursor = max(cursor, hole_end)
            if cursor >= end:
                break
        if cursor < end:
            result.append((cursor, end))
    return result


def effective_local_intervals(
    work: Iterable[MinuteInterval], breaks: Iterable[MinuteInterval]
) -> list[MinuteInterval]:
    return subtract_intervals(work, breaks)


def effective_for_day(
    *,
    weekday: int,
    weekly_rules: Iterable[WeeklyRuleTuple],
    override_kind: str | None = None,
    override_intervals: Iterable[OverrideIntervalTuple] = (),
    is_time_off: bool = False,
) -> list[MinuteInterval]:
    """Resolve one local date: time_off -> override -> weekly rules."""
    if is_time_off:
        return []
    if override_kind == "DAY_OFF":
        return []
    if override_kind == "CUSTOM_HOURS":
        intervals = list(override_intervals)
        work = [(start, end) for start, end, kind in intervals if kind == "WORK"]
        breaks = [(start, end) for start, end, kind in intervals if kind == "BREAK"]
        return effective_local_intervals(work, breaks)

    day_rules = [rule for rule in weekly_rules if rule[0] == weekday]
    work = [(start, end) for _, start, end, kind in day_rules if kind == "WORK"]
    breaks = [(start, end) for _, start, end, kind in day_rules if kind == "BREAK"]
    return effective_local_intervals(work, breaks)


def local_datetime_exists(day: date, minutes: int, tz: ZoneInfo) -> datetime | None:
    """Return aware UTC datetime for an existing local wall time, else None.

    Handles DST gaps: a local time skipped by the spring-forward transition
    does not exist and returns None. Ambiguous autumn times use the first
    occurrence (fold=0).
    """
    if not 0 <= minutes < 24 * 60:
        return None
    hours, mins = divmod(minutes, 60)
    naive = datetime.combine(day, time(hours, mins))
    aware = naive.replace(tzinfo=tz)
    roundtrip = aware.astimezone(UTC).astimezone(tz).replace(tzinfo=None)
    if roundtrip != naive:
        return None
    return aware.astimezone(UTC)


def local_boundary_to_utc(day: date, minutes: int, tz: ZoneInfo) -> datetime:
    """Map a local boundary to UTC, shifting nonexistent times forward by the gap.

    Zoneinfo maps a nonexistent wall time forward using the pre-transition
    offset, which yields 03:30 for a 02:30 boundary in a 02:00->03:00 gap.
    """
    days, mins = divmod(minutes, 24 * 60)
    hours, minutes = divmod(mins, 60)
    actual_day = day + timedelta(days=days)
    local = datetime.combine(actual_day, time(hours, minutes), tzinfo=tz)
    return local.astimezone(UTC)


def local_intervals_to_utc(
    day: date, intervals: Sequence[MinuteInterval], tz: ZoneInfo
) -> list[tuple[datetime, datetime]]:
    result: list[tuple[datetime, datetime]] = []
    for start, end in intervals:
        if start >= end:
            continue
        start_utc = local_boundary_to_utc(day, start, tz)
        end_utc = local_boundary_to_utc(day, end, tz)
        if end_utc <= start_utc:
            continue
        if result and start_utc <= result[-1][1]:
            result[-1] = (result[-1][0], max(result[-1][1], end_utc))
        else:
            result.append((start_utc, end_utc))
    return result


def dates_within_advance(date_from: date, date_to: date, *, today: date, max_advance_days: int) -> list[date]:
    first = max(date_from, today)
    last = min(date_to, today + timedelta(days=max_advance_days))
    if first > last:
        return []
    count = (last - first).days + 1
    return [first + timedelta(days=offset) for offset in range(count)]


def intervals_overlap(
    first_start: datetime, first_end: datetime, second_start: datetime, second_end: datetime
) -> bool:
    return first_start < second_end and second_start < first_end


def generate_slots(
    *,
    day: date,
    local_intervals: Sequence[MinuteInterval],
    tz: ZoneInfo,
    duration_minutes: int,
    buffer_before_minutes: int,
    buffer_after_minutes: int,
    slot_step_minutes: int,
    now: datetime,
    min_lead_minutes: int,
    busy_intervals: Sequence[tuple[datetime, datetime]] = (),
) -> list[Slot]:
    """Generate bookable slots for one local date within effective intervals.

    Uses the tenant timezone for wall-clock generation and UTC for lead-time
    and busy-interval checks. Buffers must fit inside the same effective
    interval; they are not included in the returned slot boundaries.
    """
    duration = timedelta(minutes=duration_minutes)
    before = timedelta(minutes=buffer_before_minutes)
    after = timedelta(minutes=buffer_after_minutes)
    earliest_start = now + timedelta(minutes=min_lead_minutes)
    slots: list[Slot] = []

    for local_start, local_end in merge_intervals(local_intervals):
        interval_start = local_boundary_to_utc(day, local_start, tz)
        interval_end = local_boundary_to_utc(day, local_end, tz)
        if interval_end <= interval_start:
            continue
        minutes = local_start
        while minutes < local_end:
            start_at = local_datetime_exists(day, minutes, tz)
            minutes += slot_step_minutes
            if start_at is None:
                continue
            blocked_start = start_at - before
            blocked_end = start_at + duration + after
            if blocked_start < interval_start or blocked_end > interval_end:
                continue
            if start_at < earliest_start:
                continue
            if any(
                intervals_overlap(busy_start, busy_end, blocked_start, blocked_end)
                for busy_start, busy_end in busy_intervals
            ):
                continue
            slots.append(Slot(start_at=start_at, end_at=start_at + duration))
    return slots
