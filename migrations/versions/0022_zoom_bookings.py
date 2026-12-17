"""Store Zoom booking ownership before issuing a provider write."""

import sqlalchemy as sa
from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "zoom_bookings",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("org_id", sa.String(40), nullable=False),
        sa.Column("product", sa.String(40), nullable=False),
        sa.Column(
            "user_id",
            sa.String(40),
            sa.ForeignKey("platform.users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("owner_hash", sa.String(64), nullable=False),
        sa.Column("key_hash", sa.String(64), unique=True),
        sa.Column("times_hash", sa.String(64)),
        sa.Column("marker", sa.String(32), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("sealed", sa.Text()),
        sa.ForeignKeyConstraint(
            ["org_id", "product"],
            ["platform.org_products.org_id", "platform.org_products.product"],
            ondelete="CASCADE",
        ),
        schema="platform",
    )


def downgrade() -> None:
    op.drop_table("zoom_bookings", schema="platform")
