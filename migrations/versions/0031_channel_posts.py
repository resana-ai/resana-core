"""Posts to a company channel that a rule makes: queued, sent once, and kept with their outcome.
What a text message cost, as its provider says."""

import sqlalchemy as sa
from alembic import op

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None

S = "platform"
DUE = "ix_external_posts_due"


def upgrade() -> None:
    op.add_column("messages", sa.Column("cost", sa.Float()), schema=S)
    op.add_column(
        "external_posts",
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        schema=S,
    )
    op.add_column(
        "external_posts", sa.Column("next_attempt_at", sa.DateTime(timezone=True)), schema=S
    )
    op.add_column("external_posts", sa.Column("error", sa.Text()), schema=S)
    op.add_column("external_posts", sa.Column("source", sa.String(80)), schema=S)
    op.create_index(
        DUE,
        "external_posts",
        ["next_attempt_at"],
        schema=S,
        postgresql_where=sa.text("status IN ('queued', 'sending')"),
    )


def downgrade() -> None:
    op.execute(f"DELETE FROM {S}.external_posts WHERE status IN ('queued', 'sending', 'unknown')")
    op.drop_index(DUE, table_name="external_posts", schema=S)
    for name in ("source", "error", "next_attempt_at", "attempts"):
        op.drop_column("external_posts", name, schema=S)
    op.drop_column("messages", "cost", schema=S)
