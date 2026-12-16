"""Add an organization-scoped expense ledger."""

import sqlalchemy as sa
from alembic import op

revision = "0016_expense_ledger"
down_revision = "0015_refund_ledger"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "expense_import_batches",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("user_subject", sa.String(length=200), nullable=False),
        sa.Column("source_sha256", sa.String(length=64), nullable=False),
        sa.Column("input_rows", sa.Integer(), nullable=False),
        sa.Column("expense_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("input_rows > 0", name="ck_expense_import_input_rows_positive"),
        sa.CheckConstraint("expense_count > 0", name="ck_expense_import_count_positive"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "source_sha256", name="uq_expense_import_source"),
    )
    op.create_index(
        "ix_expense_import_org_created", "expense_import_batches", ["organization_id", "created_at"]
    )
    op.create_table(
        "expenses",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("import_batch_id", sa.String(length=36), nullable=False),
        sa.Column("external_ref", sa.String(length=100), nullable=False),
        sa.Column("incurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("category", sa.String(length=60), nullable=False),
        sa.Column("description", sa.String(length=300), nullable=True),
        sa.Column("amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.CheckConstraint("amount != 0", name="ck_expenses_amount_nonzero"),
        sa.CheckConstraint("length(currency) = 3", name="ck_expenses_currency_length"),
        sa.CheckConstraint("currency = upper(currency)", name="ck_expenses_currency_uppercase"),
        sa.CheckConstraint("length(trim(category)) > 0", name="ck_expenses_category_nonempty"),
        sa.CheckConstraint(
            "length(trim(external_ref)) > 0", name="ck_expenses_external_ref_nonempty"
        ),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["import_batch_id"], ["expense_import_batches.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "organization_id", "external_ref", name="uq_expenses_org_external_ref"
        ),
    )
    op.create_index("ix_expenses_org_incurred", "expenses", ["organization_id", "incurred_at"])
    op.create_index(
        "ix_expenses_org_category_currency",
        "expenses",
        ["organization_id", "category", "currency"],
    )


def downgrade() -> None:
    op.drop_index("ix_expenses_org_category_currency", table_name="expenses")
    op.drop_index("ix_expenses_org_incurred", table_name="expenses")
    op.drop_table("expenses")
    op.drop_index("ix_expense_import_org_created", table_name="expense_import_batches")
    op.drop_table("expense_import_batches")
