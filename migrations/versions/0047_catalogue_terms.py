"""Persist the commercial terms used to quote and settle product purchases."""

import sqlalchemy as sa
from alembic import op

revision = "0047"
down_revision = "0046"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("plans", sa.Column("min_seats", sa.Integer()), schema="platform")
    op.add_column("plans", sa.Column("checkout_item", sa.String(80)), schema="platform")
    op.add_column(
        "plans",
        sa.Column("price_once_irr", sa.BigInteger(), nullable=False, server_default="0"),
        schema="platform",
    )
    for table in ("subscriptions", "payments"):
        op.add_column(table, sa.Column("seats", sa.Integer()), schema="platform")


def downgrade() -> None:
    for table in ("subscriptions", "payments"):
        op.drop_column(table, "seats", schema="platform")
    for name in ("min_seats", "checkout_item", "price_once_irr"):
        op.drop_column("plans", name, schema="platform")
