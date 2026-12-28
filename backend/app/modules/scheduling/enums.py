from enum import StrEnum


class ScheduleRuleKind(StrEnum):
    WORK = "WORK"
    BREAK = "BREAK"


class ScheduleOverrideKind(StrEnum):
    CUSTOM_HOURS = "CUSTOM_HOURS"
    DAY_OFF = "DAY_OFF"
