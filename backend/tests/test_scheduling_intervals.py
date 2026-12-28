import uuid
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.modules.scheduling.appointments_port import AppointmentWindow
from app.modules.scheduling.conflicts import (
    OverrideData,
    TimeOffRange,
    override_change_conflicts,
    time_off_conflicts,
    weekly_change_conflicts,
)
from app.modules.scheduling.intervals import (
    dates_within_advance,
    effective_for_day,
    effective_local_intervals,
    generate_slots,
    local_datetime_exists,
    merge_intervals,
    subtract_intervals,
)

MOSCOW = ZoneInfo("Europe/Moscow")
NEW_YORK = ZoneInfo("America/New_York")


def _utc(year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=UTC)


def test_interval_merge_subtract_and_effective_priority():
    assert merge_intervals([]) == []
    assert merge_intervals([(600, 660), (540, 600), (540, 700)]) == [(540, 700)]
    assert merge_intervals([(780, 900), (540, 720)]) == [(540, 720), (780, 900)]

    assert subtract_intervals([(540, 1080)], [(720, 780)]) == [(540, 720), (780, 1080)]
    assert subtract_intervals([(540, 1080)], [(480, 600), (700, 800), (1000, 1100)]) == [
        (600, 700),
        (800, 1000),
    ]
    assert subtract_intervals([(540, 600)], [(540, 600)]) == []
    assert subtract_intervals([(540, 600)], [(600, 700)]) == [(540, 600)]

    weekly = [
        (0, 540, 840, "WORK"),
        (0, 900, 1080, "WORK"),
        (0, 720, 780, "BREAK"),
        (0, 960, 1000, "BREAK"),
        (1, 540, 720, "WORK"),
    ]
    assert effective_local_intervals([(540, 840), (900, 1080)], [(720, 780), (960, 1000)]) == [
        (540, 720),
        (780, 840),
        (900, 960),
        (1000, 1080),
    ]
    assert effective_for_day(weekday=0, weekly_rules=weekly) == [
        (540, 720),
        (780, 840),
        (900, 960),
        (1000, 1080),
    ]
    # Override replaces the weekly schedule completely.
    assert effective_for_day(
        weekday=0,
        weekly_rules=weekly,
        override_kind="CUSTOM_HOURS",
        override_intervals=[(600, 700, "WORK"), (620, 640, "BREAK")],
    ) == [(600, 620), (640, 700)]
    assert effective_for_day(weekday=0, weekly_rules=weekly, override_kind="DAY_OFF") == []
    # Time off has the highest priority, even over a custom override.
    assert (
        effective_for_day(
            weekday=0,
            weekly_rules=weekly,
            override_kind="CUSTOM_HOURS",
            override_intervals=[(600, 700, "WORK")],
            is_time_off=True,
        )
        == []
    )
    assert effective_for_day(weekday=2, weekly_rules=weekly) == []


def test_generate_slots_respects_step_buffers_and_multiple_shifts():
    day = date(2026, 1, 12)  # Monday
    local_intervals = effective_local_intervals(
        [(540, 840), (900, 1080)],  # 09:00-14:00 and 15:00-18:00
        [(720, 780)],  # 12:00-13:00
    )
    slots = generate_slots(
        day=day,
        local_intervals=local_intervals,
        tz=MOSCOW,
        duration_minutes=60,
        buffer_before_minutes=10,
        buffer_after_minutes=15,
        slot_step_minutes=15,
        now=_utc(2026, 1, 1, 0, 0),
        min_lead_minutes=0,
    )
    expected_local_minutes = [
        555,
        570,
        585,
        600,
        615,
        630,
        645,
        915,
        930,
        945,
        960,
        975,
        990,
        1005,
    ]
    assert len(slots) == 14
    for slot, minutes in zip(slots, expected_local_minutes, strict=True):
        hours, mins = divmod(minutes, 60)
        expected_start = datetime.combine(day, time(hours, mins), tzinfo=MOSCOW).astimezone(UTC)
        assert slot.start_at == expected_start
        assert slot.end_at == expected_start + timedelta(minutes=60)
    assert slots[0].start_at == _utc(2026, 1, 12, 6, 15)
    assert slots[0].end_at == _utc(2026, 1, 12, 7, 15)
    assert slots[-1].start_at == _utc(2026, 1, 12, 13, 45)
    assert slots[-1].end_at == _utc(2026, 1, 12, 14, 45)


def test_generate_slots_without_buffers_uses_interval_origin():
    day = date(2026, 1, 12)
    slots = generate_slots(
        day=day,
        local_intervals=[(540, 600)],
        tz=MOSCOW,
        duration_minutes=20,
        buffer_before_minutes=0,
        buffer_after_minutes=0,
        slot_step_minutes=15,
        now=_utc(2026, 1, 1, 0, 0),
        min_lead_minutes=0,
    )
    assert [slot.start_at.astimezone(MOSCOW).strftime("%H:%M") for slot in slots] == [
        "09:00",
        "09:15",
        "09:30",
    ]


def test_generate_slots_lead_time_and_advance_window():
    day = date(2026, 1, 12)
    now = _utc(2026, 1, 12, 5, 30)  # 08:30 in Moscow
    slots = generate_slots(
        day=day,
        local_intervals=[(540, 720)],
        tz=MOSCOW,
        duration_minutes=60,
        buffer_before_minutes=0,
        buffer_after_minutes=0,
        slot_step_minutes=30,
        now=now,
        min_lead_minutes=90,  # earliest start 07:00 UTC = 10:00 Moscow
    )
    assert slots[0].start_at == _utc(2026, 1, 12, 7, 0)
    assert all(slot.start_at >= _utc(2026, 1, 12, 7, 0) for slot in slots)
    assert [slot.start_at.astimezone(MOSCOW).strftime("%H:%M") for slot in slots] == [
        "10:00",
        "10:30",
        "11:00",
    ]

    today = date(2026, 1, 10)
    assert dates_within_advance(date(2026, 1, 8), date(2026, 1, 15), today=today, max_advance_days=3) == [
        date(2026, 1, 10),
        date(2026, 1, 11),
        date(2026, 1, 12),
        date(2026, 1, 13),
    ]
    assert dates_within_advance(date(2026, 1, 14), date(2026, 1, 20), today=today, max_advance_days=3) == []
    assert dates_within_advance(date(2026, 1, 13), date(2026, 1, 13), today=today, max_advance_days=3) == [
        date(2026, 1, 13)
    ]


def test_generate_slots_busy_intervals_and_buffers():
    day = date(2026, 1, 12)
    busy = [(_utc(2026, 1, 12, 6, 30), _utc(2026, 1, 12, 7, 45))]
    slots = generate_slots(
        day=day,
        local_intervals=[(540, 720)],
        tz=MOSCOW,
        duration_minutes=60,
        buffer_before_minutes=0,
        buffer_after_minutes=0,
        slot_step_minutes=30,
        now=_utc(2026, 1, 1, 0, 0),
        min_lead_minutes=0,
        busy_intervals=busy,
    )
    # 06:00, 06:30, 07:00 and 07:30 UTC starts overlap 06:30-07:45; 08:00 is the last slot that fits.
    assert [slot.start_at for slot in slots] == [_utc(2026, 1, 12, 8, 0)]

    # Existing appointment 10:00-11:00 UTC; a 30-minute after-buffer must also stay clear of it.
    slots_with_buffer = generate_slots(
        day=day,
        local_intervals=[(600, 840)],  # 10:00-14:00 Moscow = 07:00-11:00 UTC
        tz=MOSCOW,
        duration_minutes=60,
        buffer_before_minutes=0,
        buffer_after_minutes=30,
        slot_step_minutes=30,
        now=_utc(2026, 1, 1, 0, 0),
        min_lead_minutes=0,
        busy_intervals=[(_utc(2026, 1, 12, 10, 0), _utc(2026, 1, 12, 11, 0))],
    )
    # 08:30-09:30 plus buffer ends exactly at 10:00 and is allowed; 09:00-10:00 plus buffer overlaps.
    assert [slot.start_at for slot in slots_with_buffer] == [
        _utc(2026, 1, 12, 7, 0),
        _utc(2026, 1, 12, 7, 30),
        _utc(2026, 1, 12, 8, 0),
        _utc(2026, 1, 12, 8, 30),
    ]


def test_dst_spring_forward_skips_nonexistent_slots():
    day = date(2026, 3, 8)  # Sunday, clocks jump 02:00 -> 03:00 in New York
    assert local_datetime_exists(day, 90, NEW_YORK) == _utc(2026, 3, 8, 6, 30)  # 01:30 EST
    assert local_datetime_exists(day, 150, NEW_YORK) is None  # 02:30 does not exist
    assert local_datetime_exists(day, 210, NEW_YORK) == _utc(2026, 3, 8, 7, 30)  # 03:30 EDT

    slots = generate_slots(
        day=day,
        local_intervals=[(60, 300)],  # 01:00-05:00 local
        tz=NEW_YORK,
        duration_minutes=60,
        buffer_before_minutes=0,
        buffer_after_minutes=0,
        slot_step_minutes=60,
        now=_utc(2026, 3, 1, 0, 0),
        min_lead_minutes=0,
    )
    assert [slot.start_at for slot in slots] == [
        _utc(2026, 3, 8, 6, 0),  # 01:00 EST
        _utc(2026, 3, 8, 7, 0),  # 03:00 EDT (02:00 does not exist)
        _utc(2026, 3, 8, 8, 0),  # 04:00 EDT
    ]
    assert [slot.end_at for slot in slots] == [
        _utc(2026, 3, 8, 7, 0),
        _utc(2026, 3, 8, 8, 0),
        _utc(2026, 3, 8, 9, 0),
    ]

    # A boundary in the gap shifts to the first existing local time.
    shifted = generate_slots(
        day=day,
        local_intervals=[(120, 300)],  # 02:00-05:00 local
        tz=NEW_YORK,
        duration_minutes=60,
        buffer_before_minutes=0,
        buffer_after_minutes=0,
        slot_step_minutes=60,
        now=_utc(2026, 3, 1, 0, 0),
        min_lead_minutes=0,
    )
    assert [slot.start_at for slot in shifted] == [
        _utc(2026, 3, 8, 7, 0),  # 03:00 EDT
        _utc(2026, 3, 8, 8, 0),  # 04:00 EDT
    ]

    # A shift that starts before the gap still gets its full wall-clock working window.
    early_shift = generate_slots(
        day=day,
        local_intervals=[(60, 360)],  # 01:00-06:00 local = 4 real hours
        tz=NEW_YORK,
        duration_minutes=60,
        buffer_before_minutes=0,
        buffer_after_minutes=0,
        slot_step_minutes=60,
        now=_utc(2026, 3, 1, 0, 0),
        min_lead_minutes=0,
    )
    assert [slot.start_at for slot in early_shift] == [
        _utc(2026, 3, 8, 6, 0),
        _utc(2026, 3, 8, 7, 0),
        _utc(2026, 3, 8, 8, 0),
        _utc(2026, 3, 8, 9, 0),
    ]
    assert early_shift[-1].end_at == _utc(2026, 3, 8, 10, 0)


def test_dst_fall_back_uses_first_occurrence_and_longer_utc_day():
    day = date(2026, 11, 1)  # Sunday, clocks repeat 01:00-02:00 in New York
    assert local_datetime_exists(day, 90, NEW_YORK) == _utc(2026, 11, 1, 5, 30)

    slots = generate_slots(
        day=day,
        local_intervals=[(0, 240)],  # 00:00-04:00 local
        tz=NEW_YORK,
        duration_minutes=60,
        buffer_before_minutes=0,
        buffer_after_minutes=0,
        slot_step_minutes=60,
        now=_utc(2026, 10, 1, 0, 0),
        min_lead_minutes=0,
    )
    assert [slot.start_at for slot in slots] == [
        _utc(2026, 11, 1, 4, 0),  # 00:00 EDT
        _utc(2026, 11, 1, 5, 0),  # 01:00 EDT (first occurrence)
        _utc(2026, 11, 1, 7, 0),  # 02:00 EST
        _utc(2026, 11, 1, 8, 0),  # 03:00 EST
    ]
    assert [slot.end_at for slot in slots] == [
        _utc(2026, 11, 1, 5, 0),
        _utc(2026, 11, 1, 6, 0),
        _utc(2026, 11, 1, 8, 0),
        _utc(2026, 11, 1, 9, 0),
    ]


def test_conflict_helpers_respect_local_dates_override_priority_and_buffers():
    monday = date(2026, 1, 12)
    appointment = AppointmentWindow(
        id=uuid.uuid4(),
        customer_id=uuid.uuid4(),
        service_id=uuid.uuid4(),
        status="BOOKED",
        starts_at=_utc(2026, 1, 12, 7, 0),  # 10:00 Moscow
        ends_at=_utc(2026, 1, 12, 8, 0),
        blocked_start_at=_utc(2026, 1, 12, 7, 0),
        blocked_end_at=_utc(2026, 1, 12, 8, 0),
    )
    full_day = [(0, 540, 1080, "WORK")]
    assert (
        weekly_change_conflicts(
            [appointment],
            tz=MOSCOW,
            weekly_rules=full_day,
            overrides={},
            time_off=[],
        )
        == []
    )
    assert (
        weekly_change_conflicts(
            [appointment],
            tz=MOSCOW,
            weekly_rules=[(0, 540, 660, "WORK")],  # 09:00-11:00 fits the 10:00-11:00 blocked window
            overrides={},
            time_off=[],
        )
        == []
    )
    assert weekly_change_conflicts(
        [appointment],
        tz=MOSCOW,
        weekly_rules=[(0, 540, 630, "WORK")],
        overrides={},
        time_off=[],
    ) == [appointment]
    # Weekly changes do not apply where an override or time off is active.
    assert (
        weekly_change_conflicts(
            [appointment],
            tz=MOSCOW,
            weekly_rules=[],
            overrides={monday: OverrideData(kind="CUSTOM_HOURS", intervals=((540, 1080, "WORK"),))},
            time_off=[],
        )
        == []
    )
    assert (
        weekly_change_conflicts(
            [appointment],
            tz=MOSCOW,
            weekly_rules=[],
            overrides={},
            time_off=[TimeOffRange(monday, monday)],
        )
        == []
    )

    # An appointment stored in UTC on Sunday evening is a Monday appointment in Moscow.
    utc_boundary = AppointmentWindow(
        id=uuid.uuid4(),
        customer_id=uuid.uuid4(),
        service_id=uuid.uuid4(),
        status="CONFIRMED",
        starts_at=_utc(2026, 1, 11, 22, 30),
        ends_at=_utc(2026, 1, 11, 23, 30),
        blocked_start_at=_utc(2026, 1, 11, 22, 30),
        blocked_end_at=_utc(2026, 1, 11, 23, 30),
    )
    assert weekly_change_conflicts(
        [utc_boundary],
        tz=MOSCOW,
        weekly_rules=[(6, 540, 1080, "WORK")],  # only Sunday rules
        overrides={},
        time_off=[],
    ) == [utc_boundary]

    # Override changes only consider their own local date; DAY_OFF removes work time.
    assert override_change_conflicts(
        [appointment],
        day=monday,
        tz=MOSCOW,
        override=OverrideData(kind="DAY_OFF"),
        weekly_rules=full_day,
        time_off=[],
    ) == [appointment]
    assert (
        override_change_conflicts(
            [appointment],
            day=monday,
            tz=MOSCOW,
            override=OverrideData(kind="CUSTOM_HOURS", intervals=((540, 1080, "WORK"),)),
            weekly_rules=[],
            time_off=[],
        )
        == []
    )
    assert (
        override_change_conflicts(
            [appointment],
            day=monday,
            tz=MOSCOW,
            override=OverrideData(kind="DAY_OFF"),
            weekly_rules=[],
            time_off=[TimeOffRange(monday, monday)],
        )
        == []
    )
    assert time_off_conflicts([appointment, utc_boundary], start_date=monday, end_date=monday, tz=MOSCOW) == [
        appointment,
        utc_boundary,
    ]
    assert time_off_conflicts(
        [appointment, utc_boundary],
        start_date=monday - timedelta(days=1),
        end_date=monday,
        tz=MOSCOW,
    ) == [appointment, utc_boundary]
    assert (
        time_off_conflicts(
            [appointment, utc_boundary],
            start_date=monday + timedelta(days=1),
            end_date=monday + timedelta(days=2),
            tz=MOSCOW,
        )
        == []
    )
    assert (
        time_off_conflicts(
            [appointment, utc_boundary],
            start_date=monday - timedelta(days=2),
            end_date=monday - timedelta(days=1),
            tz=MOSCOW,
        )
        == []
    )
