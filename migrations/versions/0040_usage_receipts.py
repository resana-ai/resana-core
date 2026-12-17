"""Bind each new usage receipt to its unit, amount and optional reservation."""

import sqlalchemy as sa
from alembic import op

revision = "0040"
down_revision = "0039"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Older receipts do not contain enough information to reconstruct the request.
    op.add_column("usage_keys", sa.Column("request_hash", sa.String(64)), schema="platform")


def downgrade() -> None:
    op.drop_column("usage_keys", "request_hash", schema="platform")
