"""One-level task delegation for the hiring workspace."""

import sqlalchemy as sa
from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "agent_runs", sa.Column("parent_run_id", sa.String(40), nullable=True), schema="platform"
    )
    op.create_index("ix_agent_runs_parent", "agent_runs", ["parent_run_id"], schema="platform")


def downgrade() -> None:
    op.drop_index("ix_agent_runs_parent", table_name="agent_runs", schema="platform")
    op.drop_column("agent_runs", "parent_run_id", schema="platform")
