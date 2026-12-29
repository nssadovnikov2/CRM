"""payments, notification templates and notifications

Revision ID: 0005_payments_notifications
Revises: 0004_appointments
Create Date: 2026-12-29

"""

import uuid
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import insert as pg_insert

revision: str = "0005_payments_notifications"
down_revision: Union[str, None] = "0004_appointments"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_EVENT_TYPES_SQL = (
    "('appointment_booked', 'appointment_confirmed', 'appointment_cancelled', "
    "'appointment_rescheduled', 'appointment_reminder', 'appointment_completed', "
    "'staff_new_appointment')"
)

_DEFAULT_TEMPLATES: list[tuple[str, str, str, str]] = [
    (
        "appointment_booked",
        "EMAIL",
        "Запись создана — {{service_name}}",
        "Здравствуйте, {{customer_name}}!\n\n"
        "Вы записаны в «{{organization_name}}» на услугу «{{service_name}}».\n"
        "Специалист: {{employee_name}}.\n"
        "Дата и время: {{starts_at_local}}.\n\n"
        "Если планы изменятся, пожалуйста, свяжитесь с администратором.",
    ),
    (
        "appointment_booked",
        "IN_APP",
        "Запись создана",
        "{{customer_name}}, вы записаны на «{{service_name}}» — {{starts_at_local}}. "
        "Специалист: {{employee_name}}.",
    ),
    (
        "appointment_confirmed",
        "EMAIL",
        "Запись подтверждена — {{service_name}}",
        "Здравствуйте, {{customer_name}}!\n\n"
        "Ваша запись на услугу «{{service_name}}» в «{{organization_name}}» подтверждена.\n"
        "Специалист: {{employee_name}}.\n"
        "Дата и время: {{starts_at_local}}.",
    ),
    (
        "appointment_confirmed",
        "IN_APP",
        "Запись подтверждена",
        "Ваша запись на «{{service_name}}» подтверждена: {{starts_at_local}}, {{employee_name}}.",
    ),
    (
        "appointment_cancelled",
        "EMAIL",
        "Запись отменена — {{service_name}}",
        "Здравствуйте, {{customer_name}}!\n\n"
        "Ваша запись на услугу «{{service_name}}» ({{starts_at_local}}) "
        "в «{{organization_name}}» отменена.",
    ),
    (
        "appointment_cancelled",
        "IN_APP",
        "Запись отменена",
        "Запись на «{{service_name}}» ({{starts_at_local}}) отменена.",
    ),
    (
        "appointment_rescheduled",
        "EMAIL",
        "Запись перенесена — {{service_name}}",
        "Здравствуйте, {{customer_name}}!\n\n"
        "Ваша запись на услугу «{{service_name}}» перенесена.\n"
        "Новые дата и время: {{starts_at_local}}.\n"
        "Специалист: {{employee_name}}.\n"
        "Организация: {{organization_name}}.",
    ),
    (
        "appointment_rescheduled",
        "IN_APP",
        "Запись перенесена",
        "Запись на «{{service_name}}» перенесена на {{starts_at_local}} ({{employee_name}}).",
    ),
    (
        "appointment_reminder",
        "EMAIL",
        "Напоминание о записи — {{service_name}}",
        "Здравствуйте, {{customer_name}}!\n\n"
        "Напоминаем о записи в «{{organization_name}}» на услугу «{{service_name}}».\n"
        "Дата и время: {{starts_at_local}}.\n"
        "Специалист: {{employee_name}}.",
    ),
    (
        "appointment_reminder",
        "IN_APP",
        "Напоминание о записи",
        "Напоминаем: «{{service_name}}» — {{starts_at_local}}, специалист {{employee_name}}.",
    ),
    (
        "appointment_completed",
        "EMAIL",
        "Спасибо за визит — {{organization_name}}",
        "Здравствуйте, {{customer_name}}!\n\n"
        "Спасибо, что посетили «{{organization_name}}». Будем рады видеть вас снова!",
    ),
    (
        "appointment_completed",
        "IN_APP",
        "Спасибо за визит",
        "Спасибо, что посетили «{{organization_name}}»! Будем рады видеть вас снова.",
    ),
    (
        "staff_new_appointment",
        "IN_APP",
        "Новая запись",
        "Новая запись: {{customer_name}} — «{{service_name}}», {{starts_at_local}}. "
        "Специалист: {{employee_name}}.",
    ),
]


def upgrade() -> None:
    op.create_table(
        "payments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("appointment_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("method", sa.String(length=16), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("kind IN ('RECEIVED', 'REFUND')", name="ck_payments_kind_valid"),
        sa.CheckConstraint(
            "method IN ('CASH', 'CARD', 'TRANSFER', 'OTHER')", name="ck_payments_method_valid"
        ),
        sa.CheckConstraint("amount_minor > 0", name="ck_payments_amount_positive"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_payments_tenant_id_tenants",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "appointment_id"],
            ["appointments.tenant_id", "appointments.id"],
            name="fk_payments_tenant_appointment",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name="fk_payments_created_by_user_id_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_payments"),
    )
    op.create_index("ix_payments_tenant_paid_at", "payments", ["tenant_id", "paid_at"])
    op.create_index("ix_payments_tenant_appointment", "payments", ["tenant_id", "appointment_id"])

    op.create_table(
        "notification_templates",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("channel", sa.String(length=16), nullable=False),
        sa.Column("subject", sa.String(length=255), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(f"code IN {_EVENT_TYPES_SQL}", name="ck_notification_templates_code_valid"),
        sa.CheckConstraint(
            "channel IN ('IN_APP', 'EMAIL', 'SMS', 'TELEGRAM', 'PUSH')",
            name="ck_notification_templates_channel_valid",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_notification_templates_tenant_id_tenants",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_notification_templates"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_notification_templates_tenant_id_id"),
        sa.UniqueConstraint(
            "tenant_id",
            "code",
            "channel",
            name="uq_notification_templates_tenant_code_channel",
        ),
    )

    op.create_table(
        "notifications",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("template_id", sa.Uuid(), nullable=True),
        sa.Column("appointment_id", sa.Uuid(), nullable=True),
        sa.Column("channel", sa.String(length=16), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("recipient_type", sa.String(length=16), nullable=False),
        sa.Column("recipient_user_id", sa.Uuid(), nullable=True),
        sa.Column("recipient_customer_id", sa.Uuid(), nullable=True),
        sa.Column("recipient_address", sa.String(length=254), nullable=True),
        sa.Column("subject", sa.String(length=255), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default=sa.text("'PENDING'")),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("locked_by", sa.String(length=128), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("dedupe_key", sa.String(length=255), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "channel IN ('IN_APP', 'EMAIL', 'SMS', 'TELEGRAM', 'PUSH')",
            name="ck_notifications_channel_valid",
        ),
        sa.CheckConstraint(
            f"event_type IN {_EVENT_TYPES_SQL}", name="ck_notifications_event_type_valid"
        ),
        sa.CheckConstraint(
            "recipient_type IN ('USER', 'CUSTOMER')", name="ck_notifications_recipient_type_valid"
        ),
        sa.CheckConstraint(
            "(recipient_type = 'USER' AND recipient_user_id IS NOT NULL "
            "AND recipient_customer_id IS NULL) "
            "OR (recipient_type = 'CUSTOMER' AND recipient_customer_id IS NOT NULL)",
            name="ck_notifications_recipient_valid",
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'PROCESSING', 'SENT', 'FAILED', 'SKIPPED', 'CANCELLED')",
            name="ck_notifications_status_valid",
        ),
        sa.CheckConstraint("attempts >= 0", name="ck_notifications_attempts_non_negative"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_notifications_tenant_id_tenants",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "template_id"],
            ["notification_templates.tenant_id", "notification_templates.id"],
            name="fk_notifications_tenant_template",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "appointment_id"],
            ["appointments.tenant_id", "appointments.id"],
            name="fk_notifications_tenant_appointment",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "recipient_customer_id"],
            ["customers.tenant_id", "customers.id"],
            name="fk_notifications_tenant_customer",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["recipient_user_id"],
            ["users.id"],
            name="fk_notifications_recipient_user_id_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_notifications"),
        sa.UniqueConstraint("tenant_id", "dedupe_key", name="uq_notifications_tenant_dedupe_key"),
    )
    op.create_index(
        "ix_notifications_tenant_status_scheduled",
        "notifications",
        ["tenant_id", "status", "scheduled_for"],
    )
    op.execute(
        "CREATE INDEX ix_notifications_tenant_created ON notifications (tenant_id, created_at DESC)"
    )
    op.create_index(
        "ix_notifications_tenant_recipient_read",
        "notifications",
        ["tenant_id", "recipient_user_id", "read_at"],
    )

    _seed_default_templates()


def _seed_default_templates() -> None:
    bind = op.get_bind()
    tenant_ids = bind.execute(sa.text("SELECT id FROM tenants")).scalars().all()
    if not tenant_ids:
        return
    templates_table = sa.table(
        "notification_templates",
        sa.column("id", sa.Uuid()),
        sa.column("tenant_id", sa.Uuid()),
        sa.column("code", sa.String()),
        sa.column("channel", sa.String()),
        sa.column("subject", sa.String()),
        sa.column("body", sa.Text()),
    )
    rows = [
        {
            "id": uuid.uuid4(),
            "tenant_id": tenant_id,
            "code": code,
            "channel": channel,
            "subject": subject,
            "body": body,
        }
        for tenant_id in tenant_ids
        for code, channel, subject, body in _DEFAULT_TEMPLATES
    ]
    stmt = (
        pg_insert(templates_table)
        .values(rows)
        .on_conflict_do_nothing(index_elements=["tenant_id", "code", "channel"])
    )
    bind.execute(stmt)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_notifications_tenant_created")
    op.drop_index("ix_notifications_tenant_recipient_read", table_name="notifications")
    op.drop_index("ix_notifications_tenant_status_scheduled", table_name="notifications")
    op.drop_table("notifications")
    op.drop_table("notification_templates")
    op.drop_index("ix_payments_tenant_appointment", table_name="payments")
    op.drop_index("ix_payments_tenant_paid_at", table_name="payments")
    op.drop_table("payments")
