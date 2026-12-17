"""Realtime voice and video: LiveKit sessions, their participants and agent transcripts."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "realtime_0001"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "realtime_sessions",
        sa.Column("id", sa.String(length=40), nullable=False),
        sa.Column("org_id", sa.String(length=40), nullable=False),
        sa.Column("product", sa.String(length=40), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("subject_ref", sa.String(length=200), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=True),
        sa.Column("locale", sa.String(length=5), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("end_reason", sa.String(length=30), nullable=True),
        sa.Column("room_name", sa.String(length=80), nullable=False),
        sa.Column("room_sid", sa.String(length=80), nullable=True),
        sa.Column(
            "created_by",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("max_duration_seconds", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("agent_mode", sa.String(length=20), nullable=False),
        sa.Column("agent_status", sa.String(length=20), nullable=False),
        sa.Column("agent_dispatch_id", sa.String(length=80), nullable=True),
        sa.Column(
            "script",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "display",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("recording_mode", sa.String(length=20), nullable=False),
        sa.Column("recording_status", sa.String(length=30), nullable=False),
        sa.Column("recording_egress_id", sa.String(length=80), nullable=True),
        sa.Column("recording_file_id", sa.String(length=40), nullable=True),
        sa.Column("recording_path", sa.Text(), nullable=True),
        sa.Column("recording_retain_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("transcript_status", sa.String(length=20), nullable=False),
        sa.Column("usage_recorded", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_realtime_sessions")),
        sa.UniqueConstraint("room_name", name="uq_realtime_sessions_room_name"),
        schema="platform",
    )
    op.create_index(
        "ix_realtime_sessions_open",
        "realtime_sessions",
        ["status", "expires_at"],
        unique=False,
        schema="platform",
        postgresql_where=sa.text("status IN ('created', 'live')"),
    )
    op.create_index(
        "ix_realtime_sessions_org_product",
        "realtime_sessions",
        ["org_id", "product", "created_at"],
        unique=False,
        schema="platform",
    )
    op.create_table(
        "realtime_participants",
        sa.Column("id", sa.String(length=40), nullable=False),
        sa.Column("session_id", sa.String(length=40), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("identity", sa.String(length=80), nullable=False),
        sa.Column("user_id", sa.String(length=40), nullable=True),
        sa.Column("display_name", sa.String(length=120), nullable=False),
        sa.Column("contact_hash", sa.String(length=64), nullable=True),
        sa.Column("external_ref", sa.String(length=200), nullable=True),
        sa.Column(
            "consents",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("join_code_hash", sa.String(length=64), nullable=True),
        sa.Column("join_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("join_uses", sa.Integer(), nullable=False),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("left_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("present", sa.Boolean(), nullable=False),
        sa.Column("seconds_present", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["platform.realtime_sessions.id"],
            name=op.f("fk_realtime_participants_session_id_realtime_sessions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_realtime_participants")),
        sa.UniqueConstraint("join_code_hash", name=op.f("uq_realtime_participants_join_code_hash")),
        sa.UniqueConstraint("session_id", "identity", name="uq_realtime_participants_identity"),
        schema="platform",
    )
    op.create_index(
        "ix_realtime_participants_session",
        "realtime_participants",
        ["session_id"],
        unique=False,
        schema="platform",
    )
    op.create_table(
        "realtime_transcripts",
        sa.Column("session_id", sa.String(length=40), nullable=False),
        sa.Column("language", sa.String(length=5), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("outcome", sa.String(length=30), nullable=True),
        sa.Column(
            "segments",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "summary",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("summary_generated_by", sa.String(length=10), nullable=False),
        sa.Column(
            "agent",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("retain_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("purged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["platform.realtime_sessions.id"],
            name=op.f("fk_realtime_transcripts_session_id_realtime_sessions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("session_id", name=op.f("pk_realtime_transcripts")),
        schema="platform",
    )


def downgrade() -> None:
    op.drop_table("realtime_transcripts", schema="platform")
    op.drop_index(
        "ix_realtime_participants_session", table_name="realtime_participants", schema="platform"
    )
    op.drop_table("realtime_participants", schema="platform")
    op.drop_index(
        "ix_realtime_sessions_org_product", table_name="realtime_sessions", schema="platform"
    )
    op.drop_index(
        "ix_realtime_sessions_open",
        table_name="realtime_sessions",
        schema="platform",
        postgresql_where=sa.text("status IN ('created', 'live')"),
    )
    op.drop_table("realtime_sessions", schema="platform")
