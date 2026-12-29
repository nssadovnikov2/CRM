import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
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
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin, UUIDPrimaryKeyMixin

_EVENT_TYPES_SQL = (
    "('appointment_booked', 'appointment_confirmed', 'appointment_cancelled', "
    "'appointment_rescheduled', 'appointment_reminder', 'appointment_completed', "
    "'staff_new_appointment')"
)


class NotificationTemplate(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "notification_templates"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_notification_templates_tenant_id_id"),
        UniqueConstraint(
            "tenant_id",
            "code",
            "channel",
            name="uq_notification_templates_tenant_code_channel",
        ),
        CheckConstraint(f"code IN {_EVENT_TYPES_SQL}", name="code_valid"),
        CheckConstraint("channel IN ('IN_APP', 'EMAIL', 'SMS', 'TELEGRAM', 'PUSH')", name="channel_valid"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    channel: Mapped[str] = mapped_column(String(16), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true"), default=True
    )


class Notification(UUIDPrimaryKeyMixin, Base):
    """Journal and delivery queue for outgoing notifications."""

    __tablename__ = "notifications"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "template_id"],
            ["notification_templates.tenant_id", "notification_templates.id"],
            name="fk_notifications_tenant_template",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "appointment_id"],
            ["appointments.tenant_id", "appointments.id"],
            name="fk_notifications_tenant_appointment",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "recipient_customer_id"],
            ["customers.tenant_id", "customers.id"],
            name="fk_notifications_tenant_customer",
            ondelete="RESTRICT",
        ),
        CheckConstraint("channel IN ('IN_APP', 'EMAIL', 'SMS', 'TELEGRAM', 'PUSH')", name="channel_valid"),
        CheckConstraint(f"event_type IN {_EVENT_TYPES_SQL}", name="event_type_valid"),
        CheckConstraint("recipient_type IN ('USER', 'CUSTOMER')", name="recipient_type_valid"),
        CheckConstraint(
            "(recipient_type = 'USER' AND recipient_user_id IS NOT NULL AND recipient_customer_id IS NULL) "
            "OR (recipient_type = 'CUSTOMER' AND recipient_customer_id IS NOT NULL)",
            name="recipient_valid",
        ),
        CheckConstraint(
            "status IN ('PENDING', 'PROCESSING', 'SENT', 'FAILED', 'SKIPPED', 'CANCELLED')",
            name="status_valid",
        ),
        CheckConstraint("attempts >= 0", name="attempts_non_negative"),
        UniqueConstraint("tenant_id", "dedupe_key", name="uq_notifications_tenant_dedupe_key"),
        Index("ix_notifications_tenant_status_scheduled", "tenant_id", "status", "scheduled_for"),
        Index("ix_notifications_tenant_created", "tenant_id", text("created_at DESC")),
        Index(
            "ix_notifications_tenant_recipient_read",
            "tenant_id",
            "recipient_user_id",
            "read_at",
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    template_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    appointment_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    channel: Mapped[str] = mapped_column(String(16), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    recipient_type: Mapped[str] = mapped_column(String(16), nullable=False)
    recipient_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    recipient_customer_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    recipient_address: Mapped[str | None] = mapped_column(String(254), nullable=True)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb"), default=dict
    )
    scheduled_for: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'PENDING'"), default="PENDING"
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"), default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    locked_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    dedupe_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
