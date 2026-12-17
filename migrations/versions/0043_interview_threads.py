"""Versioned interview notices for scoped, order-independent conversation history."""

import sqlalchemy as sa
from alembic import op

revision = "0043"
down_revision = "0042"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for column in (
        sa.Column("thread_ref", sa.String(64)),
        sa.Column("thread_version", sa.Integer()),
        sa.Column("superseded_at", sa.DateTime(timezone=True)),
    ):
        op.add_column("notifications", column, schema="platform")
    op.create_index(
        "uq_notification_thread_version",
        "notifications",
        ["user_id", "org_id", "product", "thread_ref", "thread_version"],
        unique=True,
        schema="platform",
        postgresql_where=sa.text("thread_ref IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_notification_thread_version", table_name="notifications", schema="platform")
    for name in ("superseded_at", "thread_version", "thread_ref"):
        op.drop_column("notifications", name, schema="platform")
