"""Create channel storage on both variants of the December 0037 development schema."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0039"
down_revision = "0038"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # An earlier development database already at 0037 contains only imported_jobs.
    # A later build created both channel tables under that same revision. Preserve them.
    ctx = op.get_context()
    tables = (
        set() if ctx.as_sql else set(sa.inspect(op.get_bind()).get_table_names(schema="platform"))
    )
    if "job_channels" not in tables:
        op.create_table(
            "job_channels",
            sa.Column("id", sa.String(40), primary_key=True),
            sa.Column("user_id", sa.String(40), nullable=False, index=True),
            sa.Column("provider", sa.String(12), nullable=False),
            sa.Column("state", sa.String(12), nullable=False),
            sa.Column("chat_id", sa.String(40)),
            sa.Column("title", sa.String(140)),
            sa.Column("username", sa.String(40)),
            sa.Column("code_hash", sa.String(64), index=True),
            sa.Column("code_expires_at", sa.DateTime(timezone=True)),
            sa.Column("connected_at", sa.DateTime(timezone=True)),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            schema="platform",
        )
        op.create_index(
            "uq_job_channels_active", "job_channels", ["provider", "chat_id"], unique=True,
            postgresql_where=sa.text("state = 'active'"), schema="platform",
        )  # fmt: skip
    if "channel_jobs" not in tables:
        op.create_table(
            "channel_jobs",
            sa.Column(
                "channel_id",
                sa.String(40),
                sa.ForeignKey("platform.job_channels.id", ondelete="CASCADE"),
                primary_key=True,
            ),
            sa.Column("message_id", sa.String(40), primary_key=True),
            sa.Column(
                "item", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
            ),
            sa.Column("posted_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("said_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("ended_at", sa.DateTime(timezone=True)),
            sa.Column("stopped", sa.Boolean(), nullable=False, server_default=sa.false()),
            schema="platform",
        )
        op.create_index(
            "ix_channel_jobs_posted_at", "channel_jobs", ["posted_at"], schema="platform"
        )


def downgrade() -> None:
    # Some installations were already writing to these tables under 0037.
    # Never erase historical or newly received messages during a rollback.
    op.execute("""
        LOCK TABLE platform.job_channels, platform.channel_jobs IN ACCESS EXCLUSIVE MODE;
    """)
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM platform.job_channels)
               OR EXISTS (SELECT FROM platform.channel_jobs) THEN
                RAISE EXCEPTION 'Channel data present. Back up and relocate both channel tables before downgrading 0039.';
            END IF;
        END $$;
    """)
    op.drop_table("channel_jobs", schema="platform")
    op.drop_table("job_channels", schema="platform")
