"""What an org sets up for itself: AI guide, automations, own agents, briefs, home, prompts, keys."""

from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None

S = "platform"
TABLES = (
    "api_keys",
    "saved_prompt_versions",
    "saved_prompts",
    "briefs",
    "brief_plans",
    "home_layouts",
    "org_agents",
    "automation_runs",
    "automations",
    "ai_guides",
    "org_events",
)


def ident(name: str = "id", size: int = 40, **kw: Any) -> sa.Column[Any]:
    return sa.Column(name, sa.String(size), nullable=kw.pop("nullable", False), **kw)


def org(primary: bool = False) -> sa.Column[Any]:
    return sa.Column(
        "org_id",
        sa.String(40),
        sa.ForeignKey(f"{S}.orgs.id", ondelete="CASCADE"),
        nullable=False,
        primary_key=primary,
    )


def when(name: str, nullable: bool = False) -> sa.Column[Any]:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def stamps() -> list[sa.Column[Any]]:
    return [
        sa.Column(n, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)
        for n in ("created_at", "updated_at")
    ]


def obj(name: str) -> sa.Column[Any]:
    return sa.Column(name, JSONB, server_default=sa.text("'{}'::jsonb"), nullable=False)


def arr(name: str) -> sa.Column[Any]:
    return sa.Column(name, JSONB, server_default=sa.text("'[]'::jsonb"), nullable=False)


def flag(name: str) -> sa.Column[Any]:
    return sa.Column(name, sa.Boolean(), nullable=False)


def table(name: str, *items: Any) -> None:
    op.create_table(name, *items, schema=S)


def index(name: str, on: str, columns: list[str], where: str | None = None) -> None:
    op.create_index(name, on, columns, schema=S, postgresql_where=sa.text(where) if where else None)


def upgrade() -> None:
    table(
        "org_events",
        ident(size=80, primary_key=True),
        org(),
        ident("type", 140),
        ident("subject", 200, nullable=True),
        obj("data"),
        when("at"),
    )
    index("ix_org_events_org_type_at", "org_events", ["org_id", "type", "at"])
    index("ix_org_events_at", "org_events", ["at"])
    table(
        "ai_guides",
        org(True),
        sa.Column("version", sa.Integer(), primary_key=True, autoincrement=False),
        obj("body"),
        ident("created_by", nullable=True),
        when("created_at"),
    )
    table(
        "automations",
        ident(primary_key=True),
        org(),
        ident("owner_id"),
        ident("name", 160),
        obj("spec"),
        ident("event", 140, nullable=True),
        sa.Column("sentence", sa.Text()),
        ident("status", 12),
        ident("paused_reason", 200, nullable=True),
        sa.Column("max_per_day", sa.Integer(), nullable=False),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        when("next_run_at", True),
        *stamps(),
    )
    index("ix_automations_org_id", "automations", ["org_id"])
    index("ix_automations_due", "automations", ["next_run_at"], "status = 'active'")
    table(
        "automation_runs",
        ident(primary_key=True),
        sa.Column(
            "automation_id",
            sa.String(40),
            sa.ForeignKey(f"{S}.automations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        ident("org_id"),
        ident("event_id", 80),
        obj("facts"),
        ident("status", 12),
        arr("results"),
        when("at"),
        sa.UniqueConstraint(
            "automation_id", "event_id", name="uq_automation_runs_automation_id_event_id"
        ),
    )
    index("ix_automation_runs_org_at", "automation_runs", ["org_id", "at"])
    table(
        "org_agents",
        ident(primary_key=True),
        org(),
        ident("owner_id"),
        ident("name", 120),
        ident("purpose", 300),
        sa.Column("instructions", sa.Text(), nullable=False),
        arr("tools"),
        ident("autonomy", 30),
        obj("limits"),
        obj("schedule"),
        sa.Column("task", sa.Text()),
        flag("shared"),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        ident("status", 12),
        ident("paused_reason", 200, nullable=True),
        when("next_run_at", True),
        *stamps(),
    )
    index("ix_org_agents_org_id", "org_agents", ["org_id"])
    index("ix_org_agents_due", "org_agents", ["next_run_at"], "status = 'active'")
    table(
        "home_layouts",
        ident("user_id", primary_key=True),
        org(True),
        arr("cards"),
        when("updated_at"),
    )
    table(
        "brief_plans",
        ident("user_id", primary_key=True),
        org(True),
        flag("enabled"),
        obj("schedule"),
        arr("sections"),
        flag("email"),
        flag("use_ai"),
        when("next_at", True),
        when("updated_at"),
    )
    index("ix_brief_plans_due", "brief_plans", ["next_at"], "enabled")
    table(
        "briefs",
        ident(primary_key=True),
        ident("user_id"),
        org(),
        ident("slot"),
        when("since"),
        arr("facts"),
        sa.Column("summary", sa.Text()),
        ident("model", 120, nullable=True),
        when("created_at"),
        sa.UniqueConstraint("user_id", "org_id", "slot", name="uq_briefs_user_id_org_id_slot"),
    )
    index("ix_briefs_user_at", "briefs", ["user_id", "created_at"])
    table(
        "saved_prompts",
        ident(primary_key=True),
        org(),
        ident("owner_id"),
        flag("shared"),
        ident("title", 160),
        ident("agent", 80),
        sa.Column("version", sa.Integer(), nullable=False),
        *stamps(),
    )
    index("ix_saved_prompts_org_id", "saved_prompts", ["org_id"])
    table(
        "saved_prompt_versions",
        sa.Column(
            "prompt_id",
            sa.String(40),
            sa.ForeignKey(f"{S}.saved_prompts.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("version", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("text", sa.Text(), nullable=False),
        ident("note", 200, nullable=True),
        ident("created_by", nullable=True),
        when("created_at"),
    )
    table(
        "api_keys",
        ident(primary_key=True),
        ident("user_id"),
        org(),
        ident("name", 120),
        ident("hint", 20),
        ident("token_hash", 64),
        arr("scopes"),
        when("created_at"),
        when("expires_at", True),
        when("last_used_at", True),
        when("revoked_at", True),
        sa.UniqueConstraint("token_hash", name="uq_api_keys_token_hash"),
    )
    index("ix_api_keys_user_id", "api_keys", ["user_id"])
    index("ix_api_keys_org_id", "api_keys", ["org_id"])
    # the notice rules a person sets: which kinds wait for a summary, and when it goes out
    op.add_column("notification_preferences", arr("digest_kinds"), schema=S)
    op.add_column(
        "notification_preferences",
        sa.Column("digest_at", sa.String(5), server_default="08:00", nullable=False),
        schema=S,
    )
    op.add_column("notification_preferences", when("next_digest_at", True), schema=S)
    op.add_column(
        "notifications",
        sa.Column("in_digest", sa.Boolean(), server_default=sa.false(), nullable=False),
        schema=S,
    )


def downgrade() -> None:
    op.drop_column("notifications", "in_digest", schema=S)
    for column in ("next_digest_at", "digest_at", "digest_kinds"):
        op.drop_column("notification_preferences", column, schema=S)
    for name in TABLES:
        op.drop_table(name, schema=S)
