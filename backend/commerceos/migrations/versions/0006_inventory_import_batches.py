"""Record successful tenant-scoped inventory snapshot CSV imports."""

import sqlalchemy as sa
from alembic import op

revision = "0006_inventory_import_batches"
down_revision = "0005_product_import_batches"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "inventory_import_batches",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("store_id", sa.String(length=36), nullable=False),
        sa.Column("user_subject", sa.String(length=200), nullable=False),
        sa.Column("source_sha256", sa.String(length=64), nullable=False),
        sa.Column("snapshot_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("input_rows", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("input_rows > 0", name="ck_inventory_import_input_rows_positive"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "organization_id", "store_id", "source_sha256", name="uq_inventory_import_source"
        ),
    )
    op.create_index(
        "ix_inventory_import_organization_created",
        "inventory_import_batches",
        ["organization_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_inventory_import_organization_created", table_name="inventory_import_batches"
    )
    op.drop_table("inventory_import_batches")
