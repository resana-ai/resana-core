"""What an organization and its people set up for themselves: the AI guide, automations, their own
agents, briefs, the home page, saved prompts and personal API keys."""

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
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from resana_core.db import Base, Timestamps, jsonb_dict, jsonb_list

Moment = DateTime(timezone=True)


class OrgEvent(Base):
    """An event of the org as Core received it (events carry no personal data), kept for
    ``CORE_ORG_EVENT_DAYS`` so an automation can be tried on what really happened."""

    __tablename__ = "org_events"
    __table_args__ = (Index("ix_org_events_org_type_at", "org_id", "type", "at"),)

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("orgs.id", ondelete="CASCADE"))
    type: Mapped[str] = mapped_column(String(140))
    subject: Mapped[str | None] = mapped_column(String(200))
    data: Mapped[dict[str, Any]] = jsonb_dict()
    at: Mapped[datetime] = mapped_column(Moment, index=True)


class AiGuide(Base):
    """One version of an org's instructions for every AI answer; the newest version counts."""

    __tablename__ = "ai_guides"

    org_id: Mapped[str] = mapped_column(ForeignKey("orgs.id", ondelete="CASCADE"), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    body: Mapped[dict[str, Any]] = jsonb_dict()
    created_by: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(Moment)


class Automation(Timestamps, Base):
    __tablename__ = "automations"
    __table_args__ = (
        Index("ix_automations_due", "next_run_at", postgresql_where=text("status = 'active'")),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("orgs.id", ondelete="CASCADE"), index=True)
    owner_id: Mapped[str] = mapped_column(String(40))  # its agents act for this person
    name: Mapped[str] = mapped_column(String(160))
    spec: Mapped[dict[str, Any]] = jsonb_dict()  # trigger, conditions, ask_first, actions
    event: Mapped[str | None] = mapped_column(String(140))
    sentence: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(12), default="paused")
    paused_reason: Mapped[str | None] = mapped_column(String(200))
    max_per_day: Mapped[int] = mapped_column(Integer, default=50)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    next_run_at: Mapped[datetime | None] = mapped_column(Moment)


class AutomationRun(Base):
    __tablename__ = "automation_runs"
    __table_args__ = (
        UniqueConstraint("automation_id", "event_id"),
        Index("ix_automation_runs_org_at", "org_id", "at"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    automation_id: Mapped[str] = mapped_column(ForeignKey("automations.id", ondelete="CASCADE"))
    org_id: Mapped[str] = mapped_column(String(40))
    event_id: Mapped[str] = mapped_column(String(80))
    facts: Mapped[dict[str, Any]] = jsonb_dict()
    status: Mapped[str] = mapped_column(String(12))  # done waiting failed skipped refused
    results: Mapped[list[dict[str, Any]]] = jsonb_list()
    at: Mapped[datetime] = mapped_column(Moment)


class OrgAgent(Timestamps, Base):
    """An agent an org defined: Core runs it as ``org.<id>`` for the person who starts it."""

    __tablename__ = "org_agents"
    __table_args__ = (
        Index("ix_org_agents_due", "next_run_at", postgresql_where=text("status = 'active'")),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("orgs.id", ondelete="CASCADE"), index=True)
    owner_id: Mapped[str] = mapped_column(String(40))  # scheduled runs act for this person
    name: Mapped[str] = mapped_column(String(120))
    purpose: Mapped[str] = mapped_column(String(300), default="")
    instructions: Mapped[str] = mapped_column(Text)
    tools: Mapped[list[str]] = jsonb_list()
    autonomy: Mapped[str] = mapped_column(String(30), default="act_with_approval")
    limits: Mapped[dict[str, int]] = jsonb_dict()
    schedule: Mapped[dict[str, Any]] = jsonb_dict()  # empty: only when a person starts it
    task: Mapped[str | None] = mapped_column(Text)  # what a scheduled run is asked to do
    shared: Mapped[bool] = mapped_column(Boolean, default=True)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(12), default="active")
    paused_reason: Mapped[str | None] = mapped_column(String(200))
    next_run_at: Mapped[datetime | None] = mapped_column(Moment)


class HomeLayout(Base):
    __tablename__ = "home_layouts"

    user_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("orgs.id", ondelete="CASCADE"), primary_key=True)
    cards: Mapped[list[str]] = jsonb_list()
    updated_at: Mapped[datetime] = mapped_column(Moment)


class BriefPlan(Base):
    __tablename__ = "brief_plans"
    __table_args__ = (Index("ix_brief_plans_due", "next_at", postgresql_where=text("enabled")),)

    user_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("orgs.id", ondelete="CASCADE"), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    schedule: Mapped[dict[str, Any]] = jsonb_dict()
    sections: Mapped[list[str]] = jsonb_list()
    email: Mapped[bool] = mapped_column(Boolean, default=True)
    use_ai: Mapped[bool] = mapped_column(Boolean, default=True)
    next_at: Mapped[datetime | None] = mapped_column(Moment)
    updated_at: Mapped[datetime] = mapped_column(Moment)


class Brief(Base):
    __tablename__ = "briefs"
    __table_args__ = (
        UniqueConstraint("user_id", "org_id", "slot"),
        Index("ix_briefs_user_at", "user_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(40))
    org_id: Mapped[str] = mapped_column(ForeignKey("orgs.id", ondelete="CASCADE"))
    slot: Mapped[str] = mapped_column(String(40))  # one brief per slot, whoever asks for it
    since: Mapped[datetime] = mapped_column(Moment)
    facts: Mapped[list[dict[str, Any]]] = jsonb_list()
    summary: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(String(120))  # who wrote the summary
    created_at: Mapped[datetime] = mapped_column(Moment)


class SavedPrompt(Timestamps, Base):
    __tablename__ = "saved_prompts"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("orgs.id", ondelete="CASCADE"), index=True)
    owner_id: Mapped[str] = mapped_column(String(40))
    shared: Mapped[bool] = mapped_column(Boolean, default=False)
    title: Mapped[str] = mapped_column(String(160))
    agent: Mapped[str] = mapped_column(String(80))
    version: Mapped[int] = mapped_column(Integer, default=1)  # the version in use


class SavedPromptVersion(Base):
    __tablename__ = "saved_prompt_versions"

    prompt_id: Mapped[str] = mapped_column(
        ForeignKey("saved_prompts.id", ondelete="CASCADE"), primary_key=True
    )
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    text: Mapped[str] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(String(200))
    created_by: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(Moment)


class ApiKey(Base):
    """A person's key for one org. Only its hash is stored; it can do what its scopes name and
    never more than the person."""

    __tablename__ = "api_keys"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(40), index=True)
    org_id: Mapped[str] = mapped_column(ForeignKey("orgs.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    hint: Mapped[str] = mapped_column(String(20))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    scopes: Mapped[list[str]] = jsonb_list()
    created_at: Mapped[datetime] = mapped_column(Moment)
    expires_at: Mapped[datetime | None] = mapped_column(Moment)
    last_used_at: Mapped[datetime | None] = mapped_column(Moment)
    revoked_at: Mapped[datetime | None] = mapped_column(Moment)
