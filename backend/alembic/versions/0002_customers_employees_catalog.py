"""customers, employees and service catalog

Revision ID: 0002_directories
Revises: 0001_foundation
Create Date: 2026-12-28

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002_directories"
down_revision: Union[str, None] = "0001_foundation"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "customers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("last_name", sa.String(length=100), nullable=False),
        sa.Column("first_name", sa.String(length=100), nullable=False),
        sa.Column("middle_name", sa.String(length=100), nullable=True),
        sa.Column("phone", sa.String(length=32), nullable=True),
        sa.Column("phone_normalized", sa.String(length=20), nullable=True),
        sa.Column("email", sa.String(length=254), nullable=True),
        sa.Column("birth_date", sa.Date(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("status", sa.String(length=16), nullable=False, server_default=sa.text("'ACTIVE'")),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("updated_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("status IN ('ACTIVE', 'INACTIVE', 'ARCHIVED')", name="ck_customers_status_valid"),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name="fk_customers_tenant_id_tenants", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name="fk_customers_created_by_user_id_users",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_user_id"],
            ["users.id"],
            name="fk_customers_updated_by_user_id_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_customers"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_customers_tenant_id_id"),
    )
    op.create_index(
        "uq_customers_tenant_phone_normalized",
        "customers",
        ["tenant_id", "phone_normalized"],
        unique=True,
        postgresql_where=sa.text("phone_normalized IS NOT NULL"),
    )
    op.create_index("ix_customers_tenant_status", "customers", ["tenant_id", "status"])
    op.execute(
        "CREATE INDEX ix_customers_search_name_trgm ON customers "
        "USING gin ((last_name || ' ' || first_name || ' ' || coalesce(middle_name, '')) gin_trgm_ops)"
    )
    op.execute("CREATE INDEX ix_customers_search_email_trgm ON customers USING gin (email gin_trgm_ops)")
    op.execute(
        "CREATE INDEX ix_customers_search_phone_trgm ON customers USING gin "
        "((coalesce(phone, '') || ' ' || coalesce(phone_normalized, '')) gin_trgm_ops)"
    )

    op.create_table(
        "tags",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=60), nullable=False),
        sa.Column("color", sa.String(length=7), nullable=False, server_default=sa.text("'#64748B'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], name="fk_tags_tenant_id_tenants", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_tags"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_tags_tenant_id_id"),
    )
    op.execute("CREATE UNIQUE INDEX uq_tags_tenant_name_lower ON tags (tenant_id, lower(name))")

    op.create_table(
        "customer_tags",
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("tag_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "customer_id"],
            ["customers.tenant_id", "customers.id"],
            name="fk_customer_tags_tenant_customer",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "tag_id"],
            ["tags.tenant_id", "tags.id"],
            name="fk_customer_tags_tenant_tag",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("customer_id", "tag_id", name="pk_customer_tags"),
    )
    op.create_index("ix_customer_tags_tenant_tag", "customer_tags", ["tenant_id", "tag_id"])

    op.create_table(
        "customer_interactions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("author_user_id", sa.Uuid(), nullable=True),
        sa.Column("type", sa.String(length=16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("type IN ('NOTE', 'CALL', 'MESSAGE', 'OTHER')", name="ck_customer_interactions_type_valid"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "customer_id"],
            ["customers.tenant_id", "customers.id"],
            name="fk_customer_interactions_tenant_customer",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["author_user_id"],
            ["users.id"],
            name="fk_customer_interactions_author_user_id_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_customer_interactions"),
    )
    op.create_index(
        "ix_customer_interactions_tenant_customer_created",
        "customer_interactions",
        ["tenant_id", "customer_id", "created_at"],
    )

    op.create_table(
        "employees",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("last_name", sa.String(length=100), nullable=False),
        sa.Column("first_name", sa.String(length=100), nullable=False),
        sa.Column("middle_name", sa.String(length=100), nullable=True),
        sa.Column("phone", sa.String(length=32), nullable=True),
        sa.Column("email", sa.String(length=254), nullable=True),
        sa.Column("specializations", sa.ARRAY(sa.Text()), nullable=False, server_default=sa.text("'{}'::text[]")),
        sa.Column("bio", sa.Text(), nullable=True),
        sa.Column("color", sa.String(length=7), nullable=False, server_default=sa.text("'#3B82F6'")),
        sa.Column("status", sa.String(length=16), nullable=False, server_default=sa.text("'ACTIVE'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name="ck_employees_status_valid"),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name="fk_employees_tenant_id_tenants", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_employees"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_employees_tenant_id_id"),
    )
    op.create_index("ix_employees_tenant_status", "employees", ["tenant_id", "status"])

    op.create_table(
        "service_categories",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name="fk_service_categories_tenant_id_tenants", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_service_categories"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_service_categories_tenant_id_id"),
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_service_categories_tenant_name_lower ON service_categories (tenant_id, lower(name))"
    )

    op.create_table(
        "services",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("category_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("price_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=False),
        sa.Column("buffer_before_minutes", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("buffer_after_minutes", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("price_minor >= 0", name="ck_services_price_non_negative"),
        sa.CheckConstraint("duration_minutes BETWEEN 5 AND 1440", name="ck_services_duration_range"),
        sa.CheckConstraint("buffer_before_minutes BETWEEN 0 AND 240", name="ck_services_buffer_before_range"),
        sa.CheckConstraint("buffer_after_minutes BETWEEN 0 AND 240", name="ck_services_buffer_after_range"),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name="fk_services_tenant_id_tenants", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "category_id"],
            ["service_categories.tenant_id", "service_categories.id"],
            name="fk_services_tenant_category",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_services"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_services_tenant_id_id"),
    )
    op.create_index("ix_services_tenant_category", "services", ["tenant_id", "category_id"])
    op.create_index("ix_services_tenant_active", "services", ["tenant_id", "is_active"])

    op.create_table(
        "employee_services",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("employee_id", sa.Uuid(), nullable=False),
        sa.Column("service_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "employee_id"],
            ["employees.tenant_id", "employees.id"],
            name="fk_employee_services_tenant_employee",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "service_id"],
            ["services.tenant_id", "services.id"],
            name="fk_employee_services_tenant_service",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("employee_id", "service_id", name="pk_employee_services"),
    )
    op.create_index("ix_employee_services_tenant_service", "employee_services", ["tenant_id", "service_id"])

    # Complete the tenant-scoped links on memberships now that employees/customers exist.
    op.create_foreign_key(
        "fk_tenant_memberships_tenant_employee",
        "tenant_memberships",
        "employees",
        ["tenant_id", "employee_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_tenant_memberships_tenant_customer",
        "tenant_memberships",
        "customers",
        ["tenant_id", "customer_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "uq_tenant_memberships_tenant_employee",
        "tenant_memberships",
        ["tenant_id", "employee_id"],
        unique=True,
        postgresql_where=sa.text("employee_id IS NOT NULL"),
    )
    op.create_index(
        "uq_tenant_memberships_tenant_customer",
        "tenant_memberships",
        ["tenant_id", "customer_id"],
        unique=True,
        postgresql_where=sa.text("customer_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_tenant_memberships_tenant_customer", table_name="tenant_memberships")
    op.drop_index("uq_tenant_memberships_tenant_employee", table_name="tenant_memberships")
    op.drop_constraint("fk_tenant_memberships_tenant_customer", "tenant_memberships", type_="foreignkey")
    op.drop_constraint("fk_tenant_memberships_tenant_employee", "tenant_memberships", type_="foreignkey")

    op.drop_table("employee_services")
    op.drop_table("services")
    op.drop_table("service_categories")
    op.drop_table("employees")
    op.drop_table("customer_interactions")
    op.drop_table("customer_tags")
    op.drop_table("tags")
    op.drop_table("customers")
