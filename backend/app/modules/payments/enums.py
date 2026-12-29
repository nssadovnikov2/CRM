from enum import StrEnum


class PaymentKind(StrEnum):
    RECEIVED = "RECEIVED"
    REFUND = "REFUND"


class PaymentMethod(StrEnum):
    CASH = "CASH"
    CARD = "CARD"
    TRANSFER = "TRANSFER"
    OTHER = "OTHER"
