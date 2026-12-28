import uuid
from datetime import date, datetime, time

from pydantic import Field, field_serializer, field_validator, model_validator

from app.core.schemas import APIModel, ReadModel
from app.modules.scheduling.enums import ScheduleOverrideKind, ScheduleRuleKind


def _format_time(value: time) -> str:
    return value.strftime("%H:%M")


def _validate_local_time(value: time) -> time:
    if value.tzinfo is not None:
        raise ValueError("Время расписания указывается локально, без часового пояса")
    if value.second or value.microsecond:
        raise ValueError("Время указывается с точностью до минуты")
    return value


class ScheduleIntervalInput(APIModel):
    start_time: time
    end_time: time
    kind: ScheduleRuleKind

    @field_validator("start_time", "end_time")
    @classmethod
    def validate_time(cls, value: time) -> time:
        return _validate_local_time(value)

    @model_validator(mode="after")
    def validate_order(self) -> "ScheduleIntervalInput":
        if self.start_time >= self.end_time:
            raise ValueError("Время начала должно быть меньше времени окончания")
        return self


class WeeklyRuleInput(ScheduleIntervalInput):
    weekday: int = Field(ge=0, le=6, description="0 = понедельник … 6 = воскресенье")


class WeeklyScheduleUpdate(APIModel):
    rules: list[WeeklyRuleInput] = Field(max_length=200)


class ScheduleOverrideUpsert(APIModel):
    kind: ScheduleOverrideKind
    note: str | None = Field(default=None, max_length=500)
    intervals: list[ScheduleIntervalInput] = Field(default_factory=list, max_length=50)

    @field_validator("note")
    @classmethod
    def clean_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @model_validator(mode="after")
    def validate_intervals(self) -> "ScheduleOverrideUpsert":
        if self.kind == ScheduleOverrideKind.DAY_OFF and self.intervals:
            raise ValueError("Для выходного дня интервалы не указываются")
        if self.kind == ScheduleOverrideKind.CUSTOM_HOURS:
            if not self.intervals:
                raise ValueError("Для индивидуального расписания укажите хотя бы один интервал")
            if not any(item.kind == ScheduleRuleKind.WORK for item in self.intervals):
                raise ValueError("Индивидуальное расписание должно содержать рабочий интервал")
        return self


class WeeklyRuleRead(ReadModel):
    id: uuid.UUID
    weekday: int
    start_time: time
    end_time: time
    kind: ScheduleRuleKind

    @field_serializer("start_time", "end_time")
    def serialize_time(self, value: time) -> str:
        return _format_time(value)


class OverrideIntervalRead(ReadModel):
    start_time: time
    end_time: time
    kind: ScheduleRuleKind

    @field_serializer("start_time", "end_time")
    def serialize_time(self, value: time) -> str:
        return _format_time(value)


class ScheduleOverrideRead(ReadModel):
    date: date
    kind: ScheduleOverrideKind
    note: str | None
    intervals: list[OverrideIntervalRead]


class TimeOffCreate(APIModel):
    start_date: date
    end_date: date
    reason: str | None = Field(default=None, max_length=500)

    @field_validator("reason")
    @classmethod
    def clean_reason(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @model_validator(mode="after")
    def validate_dates(self) -> "TimeOffCreate":
        if self.start_date > self.end_date:
            raise ValueError("Дата начала не может быть позже даты окончания")
        return self


class TimeOffRead(ReadModel):
    id: uuid.UUID
    start_date: date
    end_date: date
    reason: str | None
    created_at: datetime


class EmployeeScheduleRead(ReadModel):
    employee_id: uuid.UUID
    weekly_rules: list[WeeklyRuleRead]
    overrides: list[ScheduleOverrideRead]
    time_off: list[TimeOffRead]


class AvailabilitySlotRead(ReadModel):
    start_at: datetime
    end_at: datetime


class AvailabilityDayRead(ReadModel):
    date: date
    slots: list[AvailabilitySlotRead]


class AvailabilityRead(ReadModel):
    timezone: str
    service_id: uuid.UUID
    employee_id: uuid.UUID
    days: list[AvailabilityDayRead]
