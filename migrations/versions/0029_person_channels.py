"""Which notices reach a person's own Telegram and Bale chat or phone, and whether that chat still takes messages."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None

S = "platform"
MOMENTS = ("blocked_at", "last_sent_at")


def upgrade() -> None:
    op.add_column(
        "notification_preferences",
        sa.Column("chat_kinds", JSONB, server_default=sa.text("'{}'::jsonb"), nullable=False),
        schema=S,
    )
    for name in MOMENTS:
        op.add_column("person_chats", sa.Column(name, sa.DateTime(timezone=True)), schema=S)


def downgrade() -> None:
    for name in MOMENTS:
        op.drop_column("person_chats", name, schema=S)
    op.drop_column("notification_preferences", "chat_kinds", schema=S)
