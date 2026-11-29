"""Add auditable, append-only manual inventory stocktakes."""

import sqlalchemy as sa
from alembic import op

revision = "0011_inventory_stocktakes"
down_revision = "0010_reporting_timezone"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "inventory_stocktake_audits",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("store_id", sa.String(length=36), nullable=False),
        sa.Column("product_id", sa.String(length=36), nullable=False),
        sa.Column("inventory_snapshot_id", sa.String(length=36), nullable=False),
        sa.Column("request_id", sa.String(length=36), nullable=False),
        sa.Column("request_sha256", sa.String(length=64), nullable=False),
        sa.Column("user_subject", sa.String(length=200), nullable=False),
        sa.Column("store_name", sa.String(length=160), nullable=False),
        sa.Column("sku", sa.String(length=80), nullable=False),
        sa.Column("product_name", sa.String(length=200), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column("previous_snapshot_id", sa.String(length=36), nullable=True),
        sa.Column("previous_snapshot_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("previous_on_hand", sa.Integer(), nullable=True),
        sa.Column("previous_reserved", sa.Integer(), nullable=True),
        sa.Column("previous_incoming", sa.Integer(), nullable=True),
        sa.Column("counted_on_hand", sa.Integer(), nullable=False),
        sa.Column("counted_reserved", sa.Integer(), nullable=False),
        sa.Column("counted_incoming", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("length(trim(reason)) >= 5", name="ck_inventory_stocktake_reason_length"),
        sa.CheckConstraint("counted_on_hand >= 0", name="ck_stocktake_on_hand_nonnegative"),
        sa.CheckConstraint("counted_reserved >= 0", name="ck_stocktake_reserved_nonnegative"),
        sa.CheckConstraint("counted_incoming >= 0", name="ck_stocktake_incoming_nonnegative"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"]),
        sa.ForeignKeyConstraint(
            ["previous_snapshot_id"], ["inventory_snapshots.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["inventory_snapshot_id"], ["inventory_snapshots.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "organization_id", "request_id", name="uq_inventory_stocktake_request"
        ),
        sa.UniqueConstraint(
            "inventory_snapshot_id", name="uq_inventory_stocktake_snapshot"
        ),
    )
    op.create_index(
        "ix_inventory_stocktake_org_created",
        "inventory_stocktake_audits",
        ["organization_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_inventory_stocktake_org_created", table_name="inventory_stocktake_audits"
    )
    op.drop_table("inventory_stocktake_audits")
