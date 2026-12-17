"""Opt-in notification routing with revocable destinations and minimal receipts."""

import sqlalchemy as sa
from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def common() -> list[sa.Column]:
    return [
        sa.Column(
            "org_id",
            sa.String(40),
            sa.ForeignKey("platform.orgs.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("target", sa.String(48), primary_key=True),
        sa.Column("revision", sa.Integer, nullable=False),
        sa.Column("binding", sa.String(64), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "alert_routes",
        *common(),
        sa.Column("events", sa.ARRAY(sa.Text), nullable=False),
        sa.Column("enabled", sa.Boolean, nullable=False),
        sa.Column("configured_at", sa.DateTime(timezone=True), nullable=False),
        schema="platform",
    )
    op.create_table(
        "alert_deliveries",
        *common(),
        sa.Column("event_id", sa.String(80), primary_key=True),
        sa.Column("event", sa.String(140), nullable=False),
        sa.Column("status", sa.String(15), nullable=False),
        sa.Column("attempts", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False),
        schema="platform",
    )
    op.create_index(
        "ix_alert_due", "alert_deliveries", ["status", "next_attempt_at"], schema="platform"
    )
    op.create_index(
        "ix_alert_history", "alert_deliveries", ["org_id", "created_at"], schema="platform"
    )


def downgrade() -> None:
    op.drop_table("alert_deliveries", schema="platform")
    op.drop_table("alert_routes", schema="platform")
