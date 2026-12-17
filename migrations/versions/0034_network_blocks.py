"""A person can keep a company from finding or asking them in the talent network."""

import sqlalchemy as sa
from alembic import op

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "network_blocks",
        sa.Column(
            "user_id",
            sa.String(40),
            sa.ForeignKey("platform.users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "org_id",
            sa.String(40),
            sa.ForeignKey("platform.orgs.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        schema="platform",
    )
    op.create_index("ix_network_blocks_org_id", "network_blocks", ["org_id"], schema="platform")


def downgrade() -> None:
    op.drop_table("network_blocks", schema="platform")
