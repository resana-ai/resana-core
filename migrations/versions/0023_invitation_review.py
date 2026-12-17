"""Track recruiter ownership and responses without copying candidate contact data."""

import sqlalchemy as sa
from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "candidate_steps",
        sa.Column(
            "assignee", sa.String(40), sa.ForeignKey("platform.users.id", ondelete="SET NULL")
        ),
        schema="platform",
    )
    op.add_column(
        "candidate_steps", sa.Column("reviewed_at", sa.DateTime(timezone=True)), schema="platform"
    )
    op.add_column(
        "candidate_steps", sa.Column("due_at", sa.DateTime(timezone=True)), schema="platform"
    )
    op.add_column(
        "candidate_steps",
        sa.Column("revision", sa.Integer, server_default="0", nullable=False),
        schema="platform",
    )
    op.create_index(
        "ix_candidate_steps_org_expiry",
        "candidate_steps",
        ["org_id", "expires_at"],
        schema="platform",
    )


def downgrade() -> None:
    op.drop_index("ix_candidate_steps_org_expiry", table_name="candidate_steps", schema="platform")
    for column in ("revision", "due_at", "reviewed_at", "assignee"):
        op.drop_column("candidate_steps", column, schema="platform")
