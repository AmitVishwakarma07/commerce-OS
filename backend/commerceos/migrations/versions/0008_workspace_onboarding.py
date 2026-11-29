"""Add workspace mode and email verification tokens."""

import sqlalchemy as sa
from alembic import op

revision = "0008_workspace_onboarding"
down_revision = "0007_native_accounts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("organizations") as batch_op:
        batch_op.add_column(
            sa.Column("data_mode", sa.String(length=10), server_default="live", nullable=False)
        )
        batch_op.create_check_constraint(
            "ck_organizations_data_mode", "data_mode in ('demo', 'live')"
        )
    op.execute("UPDATE organizations SET data_mode = 'demo' WHERE slug = 'demo'")

    op.create_table(
        "email_verification_tokens",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index(
        "ix_email_verification_tokens_user_id", "email_verification_tokens", ["user_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_email_verification_tokens_user_id", table_name="email_verification_tokens")
    op.drop_table("email_verification_tokens")
    with op.batch_alter_table("organizations") as batch_op:
        batch_op.drop_constraint("ck_organizations_data_mode", type_="check")
        batch_op.drop_column("data_mode")
