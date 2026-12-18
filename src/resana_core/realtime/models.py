"""Tables of the realtime module: sessions, participants and transcripts."""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from resana_core.db import Base, jsonb_dict, jsonb_list


class RealtimeSession(Base):
    __tablename__ = "realtime_sessions"
    __table_args__ = (
        Index("ix_realtime_sessions_org_product", "org_id", "product", "created_at"),
        Index(
            "ix_realtime_sessions_open",
            "status",
            "expires_at",
            postgresql_where=text("status IN ('created', 'live')"),
        ),
        UniqueConstraint("room_name", name="uq_realtime_sessions_room_name"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    org_id: Mapped[str] = mapped_column(String(40))
    product: Mapped[str] = mapped_column(String(40))
    kind: Mapped[str] = mapped_column(String(20))
    subject_ref: Mapped[str] = mapped_column(String(200))
    title: Mapped[str | None] = mapped_column(String(200))
    locale: Mapped[str] = mapped_column(String(5), default="fa")
    status: Mapped[str] = mapped_column(String(20), default="created")
    end_reason: Mapped[str | None] = mapped_column(String(30))
    room_name: Mapped[str] = mapped_column(String(80))
    room_sid: Mapped[str | None] = mapped_column(String(80))
    created_by: Mapped[dict[str, Any]] = jsonb_dict()
    max_duration_seconds: Mapped[int] = mapped_column(Integer)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    agent_mode: Mapped[str] = mapped_column(String(20), default="none")
    agent_status: Mapped[str] = mapped_column(String(20), default="none")
    agent_dispatch_id: Mapped[str | None] = mapped_column(String(80))
    script: Mapped[dict[str, Any]] = jsonb_dict()
    display: Mapped[dict[str, Any]] = jsonb_dict()
    recording_mode: Mapped[str] = mapped_column(String(20), default="off")
    recording_status: Mapped[str] = mapped_column(String(30), default="off")
    recording_egress_id: Mapped[str | None] = mapped_column(String(80))
    recording_file_id: Mapped[str | None] = mapped_column(String(40))
    recording_path: Mapped[str | None] = mapped_column(Text)
    recording_retain_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    transcript_status: Mapped[str] = mapped_column(String(20), default="none")
    usage_recorded: Mapped[bool] = mapped_column(Boolean, default=False)


class RealtimeParticipant(Base):
    __tablename__ = "realtime_participants"
    __table_args__ = (
        UniqueConstraint("session_id", "identity", name="uq_realtime_participants_identity"),
        Index("ix_realtime_participants_session", "session_id"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("realtime_sessions.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(20))
    identity: Mapped[str] = mapped_column(String(80))
    user_id: Mapped[str | None] = mapped_column(String(40))
    display_name: Mapped[str] = mapped_column(String(120))
    contact_hash: Mapped[str | None] = mapped_column(String(64))
    external_ref: Mapped[str | None] = mapped_column(String(200))
    consents: Mapped[dict[str, Any]] = jsonb_dict()
    join_code_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    join_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    join_uses: Mapped[int] = mapped_column(Integer, default=0)
    joined_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    left_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    present: Mapped[bool] = mapped_column(Boolean, default=False)
    seconds_present: Mapped[int] = mapped_column(BigInteger, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class RealtimeTranscript(Base):
    __tablename__ = "realtime_transcripts"

    session_id: Mapped[str] = mapped_column(
        ForeignKey("realtime_sessions.id", ondelete="CASCADE"), primary_key=True
    )
    language: Mapped[str] = mapped_column(String(5))
    source: Mapped[str] = mapped_column(String(20))
    outcome: Mapped[str | None] = mapped_column(String(30))
    segments: Mapped[list[dict[str, Any]]] = jsonb_list()
    summary: Mapped[dict[str, Any]] = jsonb_dict()
    summary_generated_by: Mapped[str] = mapped_column(String(10))
    agent: Mapped[dict[str, Any]] = jsonb_dict()
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    retain_until: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(Text)


__all__ = ["RealtimeParticipant", "RealtimeSession", "RealtimeTranscript"]
