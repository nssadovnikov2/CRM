from enum import StrEnum


class CustomerStatus(StrEnum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
    ARCHIVED = "ARCHIVED"


class InteractionType(StrEnum):
    NOTE = "NOTE"
    CALL = "CALL"
    MESSAGE = "MESSAGE"
    OTHER = "OTHER"
