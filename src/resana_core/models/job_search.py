"""Job search over public sources: what Core read last (a cache, not a store of record), the
boards people follow, their saved searches and the chats they linked for alerts."""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from resana_core.db import Base, Timestamps, jsonb_dict, jsonb_list

Moment = DateTime(timezone=True)


class JobFeed(Base):
    """The last answer of one source. ``key`` is empty for a feed, the search words for a source
    asked per search, and the board or page for an employer's own board."""

    __tablename__ = "job_feeds"
    __table_args__ = (Index("ix_job_feeds_next_at", "next_at"),)

    source: Mapped[str] = mapped_column(String(30), primary_key=True)
    key: Mapped[str] = mapped_column(String(600), primary_key=True)
    state: Mapped[str] = mapped_column(String(20), default="waiting")
    items: Mapped[list[dict[str, Any]]] = jsonb_list()
    name: Mapped[str | None] = mapped_column(String(140))
    etag: Mapped[str | None] = mapped_column(String(300))
    failures: Mapped[int] = mapped_column(Integer, default=0)
    took_ms: Mapped[int | None] = mapped_column(Integer)
    fetched_at: Mapped[datetime | None] = mapped_column(Moment)  # the last complete answer
    next_at: Mapped[datetime] = mapped_column(Moment)  # not asked again before this


class JobBoard(Base):
    """An employer's board a person added to their own search."""

    __tablename__ = "job_boards"
    __table_args__ = (UniqueConstraint("user_id", "source", "key"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(40), index=True)
    source: Mapped[str] = mapped_column(String(30))
    key: Mapped[str] = mapped_column(String(600))
    address: Mapped[str] = mapped_column(String(600))
    created_at: Mapped[datetime] = mapped_column(Moment)


class ImportedJob(Timestamps, Base):
    """A job a person brought in from a post, a page or a text and checked. Only they see it: the
    text and the contact details in it are somebody else's words. ``key`` is one post or text."""

    __tablename__ = "imported_jobs"
    __table_args__ = (UniqueConstraint("user_id", "key", name="uq_imported_jobs_key"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(40))
    key: Mapped[str] = mapped_column(String(64))
    draft: Mapped[dict[str, Any]] = jsonb_dict()
    origin: Mapped[dict[str, Any]] = jsonb_dict()


class JobChannel(Base):
    """A Telegram or Bale channel whose owner lets its job posts be shown. A code posted there
    proves the right to post; only its hash is kept."""

    __tablename__ = "job_channels"
    __table_args__ = (
        Index(
            "uq_job_channels_active", "provider", "chat_id", unique=True,
            postgresql_where=text("state = 'active'"),
        ),
    )  # fmt: skip

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(40), index=True)
    provider: Mapped[str] = mapped_column(String(12))
    state: Mapped[str] = mapped_column(String(12))  # waiting, active, ended, private or taken
    chat_id: Mapped[str | None] = mapped_column(String(40))
    title: Mapped[str | None] = mapped_column(String(140))
    username: Mapped[str | None] = mapped_column(String(40))
    code_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    code_expires_at: Mapped[datetime | None] = mapped_column(Moment)
    connected_at: Mapped[datetime | None] = mapped_column(Moment)
    created_at: Mapped[datetime] = mapped_column(Moment, server_default=func.now())


class ChannelJob(Base):
    """A job read from one post of a connected channel, without contact details."""

    __tablename__ = "channel_jobs"
    __table_args__ = (Index("ix_channel_jobs_posted_at", "posted_at"),)

    channel_id: Mapped[str] = mapped_column(
        ForeignKey("platform.job_channels.id", ondelete="CASCADE"), primary_key=True
    )
    message_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    item: Mapped[dict[str, Any]] = jsonb_dict()
    posted_at: Mapped[datetime] = mapped_column(Moment)
    said_at: Mapped[datetime] = mapped_column(Moment)  # of the last edit that was read
    ended_at: Mapped[datetime | None] = mapped_column(Moment)
    stopped: Mapped[bool] = mapped_column(Boolean, default=False)  # the owner ended it


class SavedSearch(Timestamps, Base):
    __tablename__ = "saved_searches"
    __table_args__ = (
        Index("ix_saved_searches_due", "next_at", postgresql_where=text("next_at IS NOT NULL")),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(40), index=True)
    name: Mapped[str] = mapped_column(String(120))
    query: Mapped[dict[str, Any]] = jsonb_dict()
    channels: Mapped[list[str]] = jsonb_list()
    schedule: Mapped[dict[str, Any]] = jsonb_dict()  # empty: as soon as something new is found
    seen: Mapped[dict[str, list[str]]] = jsonb_dict()  # per source; a source not here is new
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    next_at: Mapped[datetime | None] = mapped_column(Moment)
    last_at: Mapped[datetime | None] = mapped_column(Moment)
    last_new: Mapped[int | None] = mapped_column(Integer)
    last_error: Mapped[str | None] = mapped_column(Text)


class PersonChat(Base):
    """A person's private chat with Core's own bot. The code they send proves it is theirs; only
    its hash is kept, and it ends after a few minutes."""

    __tablename__ = "person_chats"

    user_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    provider: Mapped[str] = mapped_column(String(12), primary_key=True)
    chat_id: Mapped[str | None] = mapped_column(String(40))
    code_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    code_expires_at: Mapped[datetime | None] = mapped_column(Moment)
    linked_at: Mapped[datetime | None] = mapped_column(Moment)
    blocked_at: Mapped[datetime | None] = mapped_column(Moment)  # the person stopped the bot there
    last_sent_at: Mapped[datetime | None] = mapped_column(Moment)
