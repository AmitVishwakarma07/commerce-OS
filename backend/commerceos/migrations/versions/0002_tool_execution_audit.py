"""Add tenant-scoped tool invocation audit records.

Revision ID: 0002_tool_audit
Revises: 0001_initial
"""

import sqlalchemy as sa
from alembic import op

revision = "0002_tool_audit"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tool_execution_audits",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("user_subject", sa.String(length=200), nullable=False),
        sa.Column("tool_name", sa.String(length=100), nullable=False),
        sa.Column("input_arguments", sa.JSON(), nullable=False),
        sa.Column("result_summary", sa.JSON(), nullable=True),
        sa.Column("outcome", sa.String(length=20), nullable=False),
        sa.Column("error_code", sa.String(length=80), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "outcome in ('succeeded', 'failed', 'denied')",
            name="ck_tool_audit_outcome",
        ),
        sa.CheckConstraint("duration_ms >= 0", name="ck_tool_audit_duration_nonnegative"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_tool_audit_organization_created",
        "tool_execution_audits",
        ["organization_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_tool_audit_organization_created", table_name="tool_execution_audits")
    op.drop_table("tool_execution_audits")
