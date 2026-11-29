"""Record successful tenant-scoped sales CSV imports."""

import sqlalchemy as sa
from alembic import op

revision = "0004_sales_import_batches"
down_revision = "0003_agent_runs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sales_import_batches",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("store_id", sa.String(length=36), nullable=False),
        sa.Column("user_subject", sa.String(length=200), nullable=False),
        sa.Column("source_sha256", sa.String(length=64), nullable=False),
        sa.Column("input_rows", sa.Integer(), nullable=False),
        sa.Column("order_count", sa.Integer(), nullable=False),
        sa.Column("line_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("input_rows > 0", name="ck_sales_import_input_rows_positive"),
        sa.CheckConstraint("order_count > 0", name="ck_sales_import_order_count_positive"),
        sa.CheckConstraint("line_count > 0", name="ck_sales_import_line_count_positive"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "organization_id", "store_id", "source_sha256", name="uq_sales_import_source"
        ),
    )
    op.create_index(
        "ix_sales_import_organization_created",
        "sales_import_batches",
        ["organization_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_sales_import_organization_created", table_name="sales_import_batches")
    op.drop_table("sales_import_batches")
