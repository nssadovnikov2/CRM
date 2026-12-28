import uuid
from datetime import date, datetime, time

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    Time,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin, UUIDPrimaryKeyMixin


class WeeklyScheduleRule(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "weekly_schedule_rules"
    __table_args__ = (
        CheckConstraint("weekday BETWEEN 0 AND 6", name="weekday_range"),
        CheckConstraint("start_time < end_time", name="time_order"),
        CheckConstraint("kind IN ('WORK', 'BREAK')", name="kind_valid"),
        ForeignKeyConstraint(
            ["tenant_id", "employee_id"],
            ["employees.tenant_id", "employees.id"],
            name="fk_weekly_schedule_rules_tenant_employee",
            ondelete="CASCADE",
        ),
        Index(
            "ix_weekly_schedule_rules_tenant_employee_weekday",
            "tenant_id",
            "employee_id",
            "weekday",
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    employee_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    weekday: Mapped[int] = mapped_column(nullable=False)
    start_time: Mapped[time] = mapped_column(Time, nullable=False)
    end_time: Mapped[time] = mapped_column(Time, nullable=False)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)


class ScheduleOverride(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "schedule_overrides"
    __table_args__ = (
        CheckConstraint("kind IN ('CUSTOM_HOURS', 'DAY_OFF')", name="kind_valid"),
        ForeignKeyConstraint(
            ["tenant_id", "employee_id"],
            ["employees.tenant_id", "employees.id"],
            name="fk_schedule_overrides_tenant_employee",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "tenant_id", "employee_id", "date", name="uq_schedule_overrides_tenant_employee_date"
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    employee_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)


class ScheduleOverrideInterval(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "schedule_override_intervals"
    __table_args__ = (
        CheckConstraint("start_time < end_time", name="time_order"),
        CheckConstraint("kind IN ('WORK', 'BREAK')", name="kind_valid"),
        Index("ix_schedule_override_intervals_override", "override_id"),
    )

    override_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("schedule_overrides.id", ondelete="CASCADE"), nullable=False
    )
    start_time: Mapped[time] = mapped_column(Time, nullable=False)
    end_time: Mapped[time] = mapped_column(Time, nullable=False)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)


class TimeOff(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "time_off"
    __table_args__ = (
        CheckConstraint("start_date <= end_date", name="date_order"),
        ForeignKeyConstraint(
            ["tenant_id", "employee_id"],
            ["employees.tenant_id", "employees.id"],
            name="fk_time_off_tenant_employee",
            ondelete="CASCADE",
        ),
        Index("ix_time_off_tenant_employee_dates", "tenant_id", "employee_id", "start_date", "end_date"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    employee_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
