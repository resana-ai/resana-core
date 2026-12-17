"""Private product invitations on Core job applications."""

import sqlalchemy as sa
from alembic import op

revision = "0021"
down_revision = "realtime_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "candidate_steps",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column(
            "application_id",
            sa.String(40),
            sa.ForeignKey("platform.market_applications.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("org_id", sa.String(40), nullable=False),
        sa.Column("product", sa.String(40), nullable=False),
        sa.Column("sealed_url", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True)),
        sa.Column("reply", sa.String(20)),
        sa.Column("replied_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("application_id", "product"),
        sa.ForeignKeyConstraint(
            ["org_id", "product"],
            ["platform.org_products.org_id", "platform.org_products.product"],
            ondelete="CASCADE",
        ),
        schema="platform",
    )


def downgrade() -> None:
    op.drop_table("candidate_steps", schema="platform")
