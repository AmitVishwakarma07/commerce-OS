"""Add audited analyst agent runs and tool-call correlation."""

import sqlalchemy as sa
from alembic import op

revision = "0003_agent_runs"
down_revision = "0002_tool_audit"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_run_audits",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("user_subject", sa.String(length=200), nullable=False),
        sa.Column("agent_name", sa.String(length=80), nullable=False),
        sa.Column("model", sa.String(length=100), nullable=False),
        sa.Column("question_chars", sa.Integer(), nullable=False),
        sa.Column("outcome", sa.String(length=20), nullable=False),
        sa.Column("tool_names", sa.JSON(), nullable=False),
        sa.Column("tool_audit_ids", sa.JSON(), nullable=False),
        sa.Column("error_code", sa.String(length=80), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "outcome in ('running', 'succeeded', 'failed')",
            name="ck_agent_run_audit_outcome",
        ),
        sa.CheckConstraint("question_chars >= 1", name="ck_agent_run_question_chars_positive"),
        sa.CheckConstraint("duration_ms >= 0", name="ck_agent_run_duration_nonnegative"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_agent_run_audit_organization_created",
        "agent_run_audits",
        ["organization_id", "created_at"],
        unique=False,
    )
    op.add_column(
        "tool_execution_audits",
        sa.Column("agent_run_id", sa.String(length=36), nullable=True),
    )
    op.create_index(
        "ix_tool_audit_agent_run",
        "tool_execution_audits",
        ["organization_id", "agent_run_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_tool_audit_agent_run", table_name="tool_execution_audits")
    op.drop_column("tool_execution_audits", "agent_run_id")
    op.drop_index("ix_agent_run_audit_organization_created", table_name="agent_run_audits")
    op.drop_table("agent_run_audits")
