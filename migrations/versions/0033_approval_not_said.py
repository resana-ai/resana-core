"""An approval keeps what the agent left out, so that the person sees it before a yes."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "approvals",
        sa.Column("not_said", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        schema="platform",
    )


def downgrade() -> None:
    op.drop_column("approvals", "not_said", schema="platform")
