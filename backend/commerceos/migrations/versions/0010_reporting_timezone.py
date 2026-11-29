"""Store an organization's reporting timezone."""

import sqlalchemy as sa
from alembic import op

revision = "0010_reporting_timezone"
down_revision = "0009_organization_profile"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("organizations") as batch_op:
        batch_op.add_column(sa.Column("reporting_timezone", sa.String(length=80), nullable=True))
    op.execute(
        "UPDATE organizations SET reporting_timezone = 'Asia/Kolkata' "
        "WHERE slug = 'demo' AND reporting_timezone IS NULL"
    )


def downgrade() -> None:
    with op.batch_alter_table("organizations") as batch_op:
        batch_op.drop_column("reporting_timezone")
