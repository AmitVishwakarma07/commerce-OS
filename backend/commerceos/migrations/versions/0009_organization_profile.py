"""Add business profile fields for organization onboarding."""

import sqlalchemy as sa
from alembic import op

revision = "0009_organization_profile"
down_revision = "0008_workspace_onboarding"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("organizations") as batch_op:
        batch_op.add_column(sa.Column("business_type", sa.String(length=40), nullable=True))
        batch_op.add_column(sa.Column("industry", sa.String(length=80), nullable=True))
        batch_op.add_column(sa.Column("country_code", sa.String(length=2), nullable=True))
        batch_op.add_column(sa.Column("website_url", sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column("business_size", sa.String(length=20), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("organizations") as batch_op:
        batch_op.drop_column("business_size")
        batch_op.drop_column("website_url")
        batch_op.drop_column("country_code")
        batch_op.drop_column("industry")
        batch_op.drop_column("business_type")
