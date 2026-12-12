"""Add organization-scoped customers and optional order linkage."""

import sqlalchemy as sa
from alembic import op

revision = "0012_customer_intelligence"
down_revision = "0011_inventory_stocktakes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "customers",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("external_ref", sa.String(length=100), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=True),
        sa.CheckConstraint("length(trim(name)) > 0", name="ck_customers_name_nonempty"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "external_ref", name="uq_customers_org_external_ref"),
    )
    op.create_index("ix_customers_organization_id", "customers", ["organization_id"])
    op.create_index(
        "ix_customers_organization_name", "customers", ["organization_id", "name"]
    )
    op.create_table(
        "customer_import_batches",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("user_subject", sa.String(length=200), nullable=False),
        sa.Column("source_sha256", sa.String(length=64), nullable=False),
        sa.Column("input_rows", sa.Integer(), nullable=False),
        sa.Column("customers_created", sa.Integer(), nullable=False),
        sa.Column("customers_updated", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("input_rows > 0", name="ck_customer_import_rows_positive"),
        sa.CheckConstraint(
            "customers_created >= 0", name="ck_customer_import_created_nonnegative"
        ),
        sa.CheckConstraint(
            "customers_updated >= 0", name="ck_customer_import_updated_nonnegative"
        ),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "source_sha256", name="uq_customer_import_source"),
    )
    op.create_index(
        "ix_customer_import_organization_created",
        "customer_import_batches",
        ["organization_id", "created_at"],
    )
    with op.batch_alter_table("orders") as batch_op:
        batch_op.add_column(sa.Column("customer_id", sa.String(length=36), nullable=True))
        batch_op.create_foreign_key(
            "fk_orders_customer_id_customers", "customers", ["customer_id"], ["id"], ondelete="SET NULL"
        )
        batch_op.create_index("ix_orders_customer_id", ["customer_id"])


def downgrade() -> None:
    with op.batch_alter_table("orders") as batch_op:
        batch_op.drop_index("ix_orders_customer_id")
        batch_op.drop_constraint("fk_orders_customer_id_customers", type_="foreignkey")
        batch_op.drop_column("customer_id")
    op.drop_index("ix_customer_import_organization_created", table_name="customer_import_batches")
    op.drop_table("customer_import_batches")
    op.drop_index("ix_customers_organization_name", table_name="customers")
    op.drop_index("ix_customers_organization_id", table_name="customers")
    op.drop_table("customers")
