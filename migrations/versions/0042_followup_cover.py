"""Time-bounded substitutes for assigned recruiting follow-ups."""

import sqlalchemy as sa
from alembic import op

revision = "0042"
down_revision = "0041"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "candidate_steps",
        sa.Column(
            "cover_user_id", sa.String(40), sa.ForeignKey("platform.users.id", ondelete="SET NULL")
        ),
        schema="platform",
    )
    op.add_column(
        "candidate_steps", sa.Column("cover_until", sa.DateTime(timezone=True)), schema="platform"
    )
    op.create_index(
        "ix_candidate_steps_cover_user",
        "candidate_steps",
        ["org_id", "cover_user_id"],
        schema="platform",
        postgresql_where=sa.text("cover_user_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_candidate_steps_cover_user", table_name="candidate_steps", schema="platform")
    op.drop_column("candidate_steps", "cover_until", schema="platform")
    op.drop_column("candidate_steps", "cover_user_id", schema="platform")
