"""Buttons in a person's chat; a product's own shared bot, which belongs to no organization; the
files an update named; and updates that are on their way to a product."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None

S = "platform"
SHARED = ("connections", "messenger_updates", "messenger_chats")
DUE = "ix_messenger_updates_due"


def _due(states: str) -> None:
    op.drop_index(DUE, table_name="messenger_updates", schema=S)
    op.create_index(
        DUE,
        "messenger_updates",
        ["next_attempt_at"],
        schema=S,
        postgresql_where=sa.text(f"status IN ({states})"),
    )


def upgrade() -> None:
    moment = sa.DateTime(timezone=True)
    op.create_table(
        "chat_actions",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("group_id", sa.String(40), nullable=False),
        sa.Column("user_id", sa.String(40), nullable=False),
        sa.Column("place", sa.String(60), nullable=False),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("target", sa.String(80), nullable=False),
        sa.Column("choice", sa.String(30), nullable=False),
        sa.Column("data", JSONB, server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("created_at", moment, nullable=False),
        sa.Column("expires_at", moment, nullable=False),
        sa.Column("used_at", moment),
        schema=S,
    )
    for name in ("group_id", "user_id"):
        op.create_index(f"ix_chat_actions_{name}", "chat_actions", [name], schema=S)
    for name in SHARED:
        op.alter_column(name, "org_id", nullable=True, schema=S)
    op.add_column(
        "messenger_updates",
        sa.Column("files", JSONB, server_default=sa.text("'{}'::jsonb"), nullable=False),
        schema=S,
    )
    _due("'pending', 'sending', 'retrying'")


def downgrade() -> None:
    op.execute(f"UPDATE {S}.messenger_updates SET status = 'retrying' WHERE status = 'sending'")
    _due("'pending', 'retrying'")
    op.drop_column("messenger_updates", "files", schema=S)
    for name in reversed(SHARED):
        op.execute(f"DELETE FROM {S}.{name} WHERE org_id IS NULL")
        op.alter_column(name, "org_id", nullable=False, schema=S)
    op.drop_table("chat_actions", schema=S)
