"""Keep operational timestamps for team invite mail without retaining any address or text."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0044"
down_revision = "0043"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "messages",
        sa.Column(
            "delivery_attempts", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        schema="platform",
    )


def downgrade() -> None:
    op.drop_column("messages", "delivery_attempts", schema="platform")
