"""appointments and appointment events

Revision ID: 0004_appointments
Revises: 0003_scheduling
Create Date: 2026-12-28

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_appointments"
down_revision: Union[str, None] = "0003_scheduling"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "appointments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("employee_id", sa.Uuid(), nullable=False),
        sa.Column("service_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default=sa.text("'BOOKED'")),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("blocked_start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("blocked_end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("service_name", sa.String(length=160), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=False),
        sa.Column("buffer_before_minutes", sa.Integer(), nullable=False),
        sa.Column("buffer_after_minutes", sa.Integer(), nullable=False),
        sa.Column("base_price_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("discount_type", sa.String(length=8), nullable=False, server_default=sa.text("'NONE'")),
        sa.Column("discount_value", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("discount_amount_minor", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("total_due_minor", sa.BigInteger(), nullable=False),
        sa.Column("client_comment", sa.Text(), nullable=True),
        sa.Column("internal_note", sa.Text(), nullable=True),
        sa.Column("cancellation_reason", sa.Text(), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("updated_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint(
            "status IN ('BOOKED', 'CONFIRMED', 'COMPLETED', 'CANCELLED', 'NO_SHOW')",
            name="ck_appointments_status_valid",
        ),
        sa.CheckConstraint(
            "discount_type IN ('NONE', 'PERCENT', 'FIXED')",
            name="ck_appointments_discount_type_valid",
        ),
        sa.CheckConstraint(
            "(discount_type = 'NONE' AND discount_value = 0) "
            "OR (discount_type = 'PERCENT' AND discount_value BETWEEN 0 AND 100) "
            "OR (discount_type = 'FIXED' AND discount_value >= 0)",
            name="ck_appointments_discount_value_valid",
        ),
        sa.CheckConstraint("starts_at < ends_at", name="ck_appointments_time_order"),
        sa.CheckConstraint("blocked_start_at <= starts_at", name="ck_appointments_blocked_start_valid"),
        sa.CheckConstraint("blocked_end_at >= ends_at", name="ck_appointments_blocked_end_valid"),
        sa.CheckConstraint(
            "discount_amount_minor BETWEEN 0 AND base_price_minor",
            name="ck_appointments_discount_amount_valid",
        ),
        sa.CheckConstraint(
            "total_due_minor = base_price_minor - discount_amount_minor",
            name="ck_appointments_total_due_valid",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name="fk_appointments_tenant_id_tenants", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "customer_id"],
            ["customers.tenant_id", "customers.id"],
            name="fk_appointments_tenant_customer",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "employee_id"],
            ["employees.tenant_id", "employees.id"],
            name="fk_appointments_tenant_employee",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "service_id"],
            ["services.tenant_id", "services.id"],
            name="fk_appointments_tenant_service",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["cancelled_by_user_id"],
            ["users.id"],
            name="fk_appointments_cancelled_by_user_id_users",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name="fk_appointments_created_by_user_id_users",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_user_id"],
            ["users.id"],
            name="fk_appointments_updated_by_user_id_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_appointments"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_appointments_tenant_id_id"),
    )
    op.create_index("ix_appointments_tenant_starts", "appointments", ["tenant_id", "starts_at"])
    op.create_index(
        "ix_appointments_tenant_employee_starts",
        "appointments",
        ["tenant_id", "employee_id", "starts_at"],
    )
    op.create_index(
        "ix_appointments_tenant_customer_starts",
        "appointments",
        ["tenant_id", "customer_id", "starts_at"],
    )
    op.create_index("ix_appointments_tenant_status", "appointments", ["tenant_id", "status"])
    op.execute(
        """
        ALTER TABLE appointments
        ADD CONSTRAINT appointments_no_overlap
        EXCLUDE USING gist (
            tenant_id WITH =,
            employee_id WITH =,
            tstzrange(blocked_start_at, blocked_end_at, '[)') WITH &&
        )
        WHERE (status IN ('BOOKED', 'CONFIRMED'))
        """
    )

    op.create_table(
        "appointment_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("appointment_id", sa.Uuid(), nullable=False),
        sa.Column("actor_user_id", sa.Uuid(), nullable=True),
        sa.Column("type", sa.String(length=32), nullable=False),
        sa.Column("from_status", sa.String(length=16), nullable=True),
        sa.Column("to_status", sa.String(length=16), nullable=True),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("changes", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint(
            "type IN ('CREATED', 'UPDATED', 'RESCHEDULED', 'CONFIRMED', 'CANCELLED', "
            "'COMPLETED', 'NO_SHOW', 'PAYMENT_RECORDED', 'REFUND_RECORDED')",
            name="ck_appointment_events_type_valid",
        ),
        sa.CheckConstraint(
            "from_status IS NULL OR from_status IN "
            "('BOOKED', 'CONFIRMED', 'COMPLETED', 'CANCELLED', 'NO_SHOW')",
            name="ck_appointment_events_from_status_valid",
        ),
        sa.CheckConstraint(
            "to_status IS NULL OR to_status IN ('BOOKED', 'CONFIRMED', 'COMPLETED', 'CANCELLED', 'NO_SHOW')",
            name="ck_appointment_events_to_status_valid",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_appointment_events_tenant_id_tenants",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "appointment_id"],
            ["appointments.tenant_id", "appointments.id"],
            name="fk_appointment_events_tenant_appointment",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.id"],
            name="fk_appointment_events_actor_user_id_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_appointment_events"),
    )
    op.create_index(
        "ix_appointment_events_tenant_appointment_created",
        "appointment_events",
        ["tenant_id", "appointment_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_appointment_events_tenant_appointment_created", table_name="appointment_events")
    op.drop_table("appointment_events")
    op.execute("ALTER TABLE appointments DROP CONSTRAINT appointments_no_overlap")
    op.drop_index("ix_appointments_tenant_status", table_name="appointments")
    op.drop_index("ix_appointments_tenant_customer_starts", table_name="appointments")
    op.drop_index("ix_appointments_tenant_employee_starts", table_name="appointments")
    op.drop_index("ix_appointments_tenant_starts", table_name="appointments")
    op.drop_table("appointments")
