import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    column,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin, UUIDPrimaryKeyMixin


class Appointment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "appointments"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_appointments_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "customer_id"],
            ["customers.tenant_id", "customers.id"],
            name="fk_appointments_tenant_customer",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "employee_id"],
            ["employees.tenant_id", "employees.id"],
            name="fk_appointments_tenant_employee",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "service_id"],
            ["services.tenant_id", "services.id"],
            name="fk_appointments_tenant_service",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "status IN ('BOOKED', 'CONFIRMED', 'COMPLETED', 'CANCELLED', 'NO_SHOW')",
            name="status_valid",
        ),
        CheckConstraint("discount_type IN ('NONE', 'PERCENT', 'FIXED')", name="discount_type_valid"),
        CheckConstraint(
            "(discount_type = 'NONE' AND discount_value = 0) "
            "OR (discount_type = 'PERCENT' AND discount_value BETWEEN 0 AND 100) "
            "OR (discount_type = 'FIXED' AND discount_value >= 0)",
            name="discount_value_valid",
        ),
        CheckConstraint("starts_at < ends_at", name="time_order"),
        CheckConstraint("blocked_start_at <= starts_at", name="blocked_start_valid"),
        CheckConstraint("blocked_end_at >= ends_at", name="blocked_end_valid"),
        CheckConstraint(
            "discount_amount_minor BETWEEN 0 AND base_price_minor",
            name="discount_amount_valid",
        ),
        CheckConstraint(
            "total_due_minor = base_price_minor - discount_amount_minor",
            name="total_due_valid",
        ),
        ExcludeConstraint(
            (column("tenant_id"), "="),
            (column("employee_id"), "="),
            (
                func.tstzrange(
                    column("blocked_start_at"),
                    column("blocked_end_at"),
                    "[)",
                ),
                "&&",
            ),
            using="gist",
            where=text("status IN ('BOOKED', 'CONFIRMED')"),
            name="appointments_no_overlap",
        ),
        Index("ix_appointments_tenant_starts", "tenant_id", "starts_at"),
        Index("ix_appointments_tenant_employee_starts", "tenant_id", "employee_id", "starts_at"),
        Index("ix_appointments_tenant_customer_starts", "tenant_id", "customer_id", "starts_at"),
        Index("ix_appointments_tenant_status", "tenant_id", "status"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    employee_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    service_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'BOOKED'"), default="BOOKED"
    )
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    blocked_start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    blocked_end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    service_name: Mapped[str] = mapped_column(String(160), nullable=False)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    buffer_before_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    buffer_after_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    base_price_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    discount_type: Mapped[str] = mapped_column(
        String(8), nullable=False, server_default=text("'NONE'"), default="NONE"
    )
    discount_value: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0"), default=0
    )
    discount_amount_minor: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0"), default=0
    )
    total_due_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    client_comment: Mapped[str | None] = mapped_column(Text)
    internal_note: Mapped[str | None] = mapped_column(Text)
    cancellation_reason: Mapped[str | None] = mapped_column(Text)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    updated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class AppointmentEvent(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "appointment_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "appointment_id"],
            ["appointments.tenant_id", "appointments.id"],
            name="fk_appointment_events_tenant_appointment",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "type IN ('CREATED', 'UPDATED', 'RESCHEDULED', 'CONFIRMED', 'CANCELLED', "
            "'COMPLETED', 'NO_SHOW', 'PAYMENT_RECORDED', 'REFUND_RECORDED')",
            name="type_valid",
        ),
        CheckConstraint(
            "from_status IS NULL OR from_status IN "
            "('BOOKED', 'CONFIRMED', 'COMPLETED', 'CANCELLED', 'NO_SHOW')",
            name="from_status_valid",
        ),
        CheckConstraint(
            "to_status IS NULL OR to_status IN ('BOOKED', 'CONFIRMED', 'COMPLETED', 'CANCELLED', 'NO_SHOW')",
            name="to_status_valid",
        ),
        Index(
            "ix_appointment_events_tenant_appointment_created",
            "tenant_id",
            "appointment_id",
            "created_at",
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    appointment_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(16))
    to_status: Mapped[str | None] = mapped_column(String(16))
    comment: Mapped[str | None] = mapped_column(Text)
    changes: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
