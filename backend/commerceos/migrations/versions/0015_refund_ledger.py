"""Add an auditable, order-line-linked refund ledger."""

import sqlalchemy as sa
from alembic import op

revision = "0015_refund_ledger"
down_revision = "0014_workspace_invitations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "refund_import_batches",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("store_id", sa.String(length=36), nullable=False),
        sa.Column("user_subject", sa.String(length=200), nullable=False),
        sa.Column("source_sha256", sa.String(length=64), nullable=False),
        sa.Column("input_rows", sa.Integer(), nullable=False),
        sa.Column("refund_count", sa.Integer(), nullable=False),
        sa.Column("line_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("input_rows > 0", name="ck_refund_import_input_rows_positive"),
        sa.CheckConstraint("refund_count > 0", name="ck_refund_import_count_positive"),
        sa.CheckConstraint("line_count > 0", name="ck_refund_import_lines_positive"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "organization_id", "store_id", "source_sha256", name="uq_refund_import_source"
        ),
    )
    op.create_index(
        "ix_refund_import_organization_created",
        "refund_import_batches",
        ["organization_id", "created_at"],
    )
    op.create_table(
        "refunds",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("store_id", sa.String(length=36), nullable=False),
        sa.Column("order_id", sa.String(length=36), nullable=False),
        sa.Column("import_batch_id", sa.String(length=36), nullable=False),
        sa.Column("external_ref", sa.String(length=100), nullable=False),
        sa.Column("refunded_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["import_batch_id"], ["refund_import_batches.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("store_id", "external_ref", name="uq_refunds_store_external_ref"),
    )
    op.create_index("ix_refunds_store_refunded_at", "refunds", ["store_id", "refunded_at"])
    op.create_index("ix_refunds_order", "refunds", ["order_id"])
    op.create_table(
        "refund_lines",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("refund_id", sa.String(length=36), nullable=False),
        sa.Column("order_line_id", sa.String(length=36), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("restocked_quantity", sa.Integer(), nullable=False),
        sa.Column("refund_amount", sa.Numeric(12, 2), nullable=False),
        sa.CheckConstraint("quantity > 0", name="ck_refund_line_quantity_positive"),
        sa.CheckConstraint(
            "restocked_quantity >= 0", name="ck_refund_line_restocked_nonnegative"
        ),
        sa.CheckConstraint(
            "restocked_quantity <= quantity", name="ck_refund_line_restocked_lte_quantity"
        ),
        sa.CheckConstraint("refund_amount >= 0", name="ck_refund_line_amount_nonnegative"),
        sa.ForeignKeyConstraint(["refund_id"], ["refunds.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["order_line_id"], ["order_lines.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("refund_id", "order_line_id", name="uq_refund_line_order_line"),
    )
    op.create_index("ix_refund_line_order_line", "refund_lines", ["order_line_id"])


def downgrade() -> None:
    op.drop_index("ix_refund_line_order_line", table_name="refund_lines")
    op.drop_table("refund_lines")
    op.drop_index("ix_refunds_order", table_name="refunds")
    op.drop_index("ix_refunds_store_refunded_at", table_name="refunds")
    op.drop_table("refunds")
    op.drop_index("ix_refund_import_organization_created", table_name="refund_import_batches")
    op.drop_table("refund_import_batches")
