from sqlalchemy import Boolean, CheckConstraint, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin, UUIDPrimaryKeyMixin


class Tenant(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "tenants"
    __table_args__ = (
        CheckConstraint("slot_step_minutes BETWEEN 5 AND 240", name="slot_step_range"),
        CheckConstraint("min_lead_minutes BETWEEN 0 AND 10080", name="min_lead_range"),
        CheckConstraint("max_advance_days BETWEEN 1 AND 365", name="max_advance_range"),
        CheckConstraint("reminder_hours_before BETWEEN 1 AND 168", name="reminder_hours_range"),
        CheckConstraint("cancellation_cutoff_hours BETWEEN 0 AND 168", name="cutoff_hours_range"),
    )

    name: Mapped[str] = mapped_column(String(160), nullable=False)
    slug: Mapped[str] = mapped_column(String(63), nullable=False, unique=True)
    description: Mapped[str | None] = mapped_column(Text)
    contact_email: Mapped[str | None] = mapped_column(String(254))
    contact_phone: Mapped[str | None] = mapped_column(String(32))
    address: Mapped[str | None] = mapped_column(String(500))

    timezone: Mapped[str] = mapped_column(String(64), nullable=False, server_default=text("'Europe/Moscow'"))
    currency: Mapped[str] = mapped_column(String(3), nullable=False, server_default=text("'RUB'"))

    slot_step_minutes: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("15"))
    min_lead_minutes: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    max_advance_days: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("90"))
    reminder_hours_before: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("24"))
    cancellation_cutoff_hours: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("3")
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
