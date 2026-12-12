"""Persist private analyst conversation threads and messages."""

import sqlalchemy as sa
from alembic import op

revision = "0013_analyst_conversations"
down_revision = "0012_customer_intelligence"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_conversations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("user_subject", sa.String(length=200), nullable=False),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "length(trim(title)) > 0", name="ck_agent_conversation_title_nonempty"
        ),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_agent_conversation_owner_updated",
        "agent_conversations",
        ["organization_id", "user_subject", "updated_at"],
    )
    op.create_table(
        "agent_conversation_messages",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("conversation_id", sa.String(length=36), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=10), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("agent_run_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("role in ('user', 'assistant')", name="ck_agent_message_role"),
        sa.CheckConstraint("position >= 0", name="ck_agent_message_position_nonnegative"),
        sa.CheckConstraint(
            "length(content) > 0 and length(content) <= 20000",
            name="ck_agent_message_content_length",
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"], ["agent_conversations.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["agent_run_id"], ["agent_run_audits.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("conversation_id", "position", name="uq_agent_message_position"),
    )
    op.create_index(
        "ix_agent_message_conversation_position",
        "agent_conversation_messages",
        ["conversation_id", "position"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_agent_message_conversation_position", table_name="agent_conversation_messages"
    )
    op.drop_table("agent_conversation_messages")
    op.drop_index("ix_agent_conversation_owner_updated", table_name="agent_conversations")
    op.drop_table("agent_conversations")
