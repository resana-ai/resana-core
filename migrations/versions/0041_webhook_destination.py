"""Remember where each delivery may be retried without copying the endpoint URL."""

import sqlalchemy as sa
from alembic import op

revision = "0041"
down_revision = "0040"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "webhook_deliveries", sa.Column("destination_hash", sa.String(64)), schema="platform"
    )


def downgrade() -> None:
    op.drop_column("webhook_deliveries", "destination_hash", schema="platform")
