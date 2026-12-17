"""The step an applicant sees next, approvals only their person sees, and job search: what the public sources answered last, boards, saved searches and linked chats."""

from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None

S = "platform"
PRIVATE = (("approvals", "subject_only"), ("agent_runs", "private"))
TABLES = ("person_chats", "saved_searches", "job_boards", "job_feeds")


def ident(name: str = "id", size: int = 40, **kw: Any) -> sa.Column[Any]:
    return sa.Column(name, sa.String(size), nullable=kw.pop("nullable", False), **kw)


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
    op.add_column("market_applications", obj("step"), schema=S)
    for name, column in PRIVATE:
        op.add_column(
            name,
            sa.Column(column, sa.Boolean(), server_default=sa.false(), nullable=False),
            schema=S,
        )
    table(
        "job_feeds",
        ident("source", 30, primary_key=True),
        ident("key", 600, primary_key=True),
        ident("state", 20),
        arr("items"),
        ident("name", 140, nullable=True),
        ident("etag", 300, nullable=True),
        sa.Column("failures", sa.Integer(), nullable=False),
        sa.Column("took_ms", sa.Integer()),
        when("fetched_at", nullable=True),
        when("next_at"),
    )
    index("ix_job_feeds_next_at", "job_feeds", ["next_at"])
    table(
        "job_boards",
        ident(primary_key=True),
        ident("user_id"),
        ident("source", 30),
        ident("key", 600),
        ident("address", 600),
        when("created_at"),
        sa.UniqueConstraint("user_id", "source", "key"),
    )
    index("ix_job_boards_user_id", "job_boards", ["user_id"])
    table(
        "saved_searches",
        ident(primary_key=True),
        ident("user_id"),
        ident("name", 120),
        obj("query"),
        arr("channels"),
        obj("schedule"),
        obj("seen"),
        flag("enabled"),
        when("next_at", nullable=True),
        when("last_at", nullable=True),
        sa.Column("last_new", sa.Integer()),
        sa.Column("last_error", sa.Text()),
        *stamps(),
    )
    index("ix_saved_searches_user_id", "saved_searches", ["user_id"])
    index("ix_saved_searches_due", "saved_searches", ["next_at"], "next_at IS NOT NULL")
    table(
        "person_chats",
        ident("user_id", primary_key=True),
        ident("provider", 12, primary_key=True),
        ident("chat_id", 40, nullable=True),
        ident("code_hash", 64, nullable=True),
        when("code_expires_at", nullable=True),
        when("linked_at", nullable=True),
    )
    index("ix_person_chats_code_hash", "person_chats", ["code_hash"])


def downgrade() -> None:
    for name in TABLES:
        op.drop_table(name, schema=S)
    op.drop_column("market_applications", "step", schema=S)
    for name, column in PRIVATE:
        op.drop_column(name, column, schema=S)
