"""Employer-owned checklists and stage gates for jobs on Core."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("market_jobs", "market_applications"):
        op.add_column(
            table,
            sa.Column(
                "review_plan", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False
            ),
            schema="platform",
        )


def downgrade() -> None:
    for table in ("market_applications", "market_jobs"):
        op.drop_column(table, "review_plan", schema="platform")
