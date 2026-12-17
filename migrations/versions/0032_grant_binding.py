"""A one-time pass is for the call a person approved: it keeps a hash of the approved arguments."""

import sqlalchemy as sa
from alembic import op

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("policy_grants", sa.Column("args_hash", sa.String(64)), schema="platform")
    # a pass from before this column is not bound to what was approved: it lets nothing through
    # (they live for minutes; the product asks the person again)
    op.execute("UPDATE platform.policy_grants SET remaining = 0 WHERE remaining > 0")


def downgrade() -> None:
    op.drop_column("policy_grants", "args_hash", schema="platform")
