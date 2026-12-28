"""employee schedules, overrides and time off

Revision ID: 0003_scheduling
Revises: 0002_directories
Create Date: 2026-12-28

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003_scheduling"
down_revision: Union[str, None] = "0002_directories"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "weekly_schedule_rules",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("employee_id", sa.Uuid(), nullable=False),
        sa.Column("weekday", sa.Integer(), nullable=False),
        sa.Column("start_time", sa.Time(), nullable=False),
        sa.Column("end_time", sa.Time(), nullable=False),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("weekday BETWEEN 0 AND 6", name="ck_weekly_schedule_rules_weekday_range"),
        sa.CheckConstraint("start_time < end_time", name="ck_weekly_schedule_rules_time_order"),
        sa.CheckConstraint("kind IN ('WORK', 'BREAK')", name="ck_weekly_schedule_rules_kind_valid"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "employee_id"],
            ["employees.tenant_id", "employees.id"],
            name="fk_weekly_schedule_rules_tenant_employee",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_weekly_schedule_rules"),
    )
    op.create_index(
        "ix_weekly_schedule_rules_tenant_employee_weekday",
        "weekly_schedule_rules",
        ["tenant_id", "employee_id", "weekday"],
    )

    op.create_table(
        "schedule_overrides",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("employee_id", sa.Uuid(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("kind IN ('CUSTOM_HOURS', 'DAY_OFF')", name="ck_schedule_overrides_kind_valid"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "employee_id"],
            ["employees.tenant_id", "employees.id"],
            name="fk_schedule_overrides_tenant_employee",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_schedule_overrides"),
        sa.UniqueConstraint(
            "tenant_id", "employee_id", "date", name="uq_schedule_overrides_tenant_employee_date"
        ),
    )

    op.create_table(
        "schedule_override_intervals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("override_id", sa.Uuid(), nullable=False),
        sa.Column("start_time", sa.Time(), nullable=False),
        sa.Column("end_time", sa.Time(), nullable=False),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.CheckConstraint(
            "start_time < end_time", name="ck_schedule_override_intervals_time_order"
        ),
        sa.CheckConstraint(
            "kind IN ('WORK', 'BREAK')", name="ck_schedule_override_intervals_kind_valid"
        ),
        sa.ForeignKeyConstraint(
            ["override_id"],
            ["schedule_overrides.id"],
            name="fk_schedule_override_intervals_override_id_schedule_overrides",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_schedule_override_intervals"),
    )
    op.create_index(
        "ix_schedule_override_intervals_override",
        "schedule_override_intervals",
        ["override_id"],
    )

    op.create_table(
        "time_off",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("employee_id", sa.Uuid(), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("start_date <= end_date", name="ck_time_off_date_order"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "employee_id"],
            ["employees.tenant_id", "employees.id"],
            name="fk_time_off_tenant_employee",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name="fk_time_off_created_by_user_id_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_time_off"),
    )
    op.create_index(
        "ix_time_off_tenant_employee_dates", "time_off", ["tenant_id", "employee_id", "start_date", "end_date"]
    )


def downgrade() -> None:
    op.drop_table("time_off")
    op.drop_table("schedule_override_intervals")
    op.drop_table("schedule_overrides")
    op.drop_table("weekly_schedule_rules")
