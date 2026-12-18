"""Pure rules of the realtime module: session states, roles, grants, consent and scripts.

Nothing here touches the database or LiveKit, so every rule is unit-tested directly.
"""

import json
import math
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Status = Literal["created", "live", "ended", "cancelled", "expired"]
TERMINAL: frozenset[str] = frozenset({"ended", "cancelled", "expired"})
Event = Literal["joined", "end", "room_finished", "time_limit", "expire"]

KINDS = ("voice_screening", "interview", "call")
ROLES: dict[str, frozenset[str]] = {
    "voice_screening": frozenset({"candidate"}),
    "interview": frozenset({"host", "interviewer", "candidate", "observer"}),
    "call": frozenset({"host", "candidate"}),
}
STAFF_ROLES = frozenset({"host", "interviewer", "observer"})
CONSENTS = ("recording", "ai_processing")
END_REASONS = frozenset(
    {
        "completed",
        "ended_by_host",
        "ended_by_agent",
        "time_limit",
        "no_response",
        "dropped",
        "no_show",
        "room_closed",
        "cancelled",
        "expired",
        "error",
    }
)


class TransitionError(ValueError):
    def __init__(self, status: str, event: str) -> None:
        super().__init__(f"a {status} session cannot take {event}")
        self.status = status
        self.event = event


_TRANSITIONS: dict[tuple[str, str], str] = {
    ("created", "joined"): "live",
    ("live", "joined"): "live",
    ("created", "end"): "cancelled",
    ("live", "end"): "ended",
    ("live", "room_finished"): "ended",
    ("live", "time_limit"): "ended",
    ("created", "time_limit"): "expired",
    ("created", "expire"): "expired",
}


def transition(status: str, event: str) -> str:
    """Next status for `event`; terminal states absorb late webhooks without changing."""
    if status in TERMINAL:
        return status
    if (status, event) == ("created", "room_finished"):
        # the room emptied before anyone joined (an agent alone, a failed connect): the join
        # link stays valid until the session expires
        return status
    nxt = _TRANSITIONS.get((status, event))
    if nxt is None:
        raise TransitionError(status, event)
    return nxt


def is_open(status: str) -> bool:
    return status not in TERMINAL


def duration_seconds(started_at: datetime | None, ended_at: datetime | None) -> int:
    """Whole seconds, rounded up: a person who was let in is billed at least a second."""
    if started_at is None or ended_at is None or ended_at <= started_at:
        return 0
    return math.ceil((ended_at - started_at).total_seconds())


def billable_minutes(seconds: int) -> int:
    """Whole minutes, rounded up; a session nobody joined costs nothing."""
    return 0 if seconds <= 0 else -(-seconds // 60)


def deadline(started_at: datetime, max_duration_seconds: int, grace_seconds: int) -> datetime:
    return started_at + timedelta(seconds=max_duration_seconds + grace_seconds)


# ---------------------------------------------------------------- grants


@dataclass(frozen=True, slots=True)
class Grant:
    can_publish: bool
    sources: tuple[str, ...]
    can_subscribe: bool
    can_publish_data: bool
    hidden: bool = False


_AV = ("camera", "microphone", "screen_share", "screen_share_audio")


def grant_for(kind: str, role: str) -> Grant:
    """Least privilege per kind and role: a screening candidate only speaks, observers only
    watch, and nobody can rename themselves or publish data they do not need."""
    if role not in ROLES.get(kind, frozenset()):
        raise ValueError(f"role {role} is not allowed in a {kind} session")
    if kind == "voice_screening":
        return Grant(True, ("microphone",), True, False)
    if role == "observer":
        return Grant(False, (), True, False)
    if kind == "call":
        return Grant(True, ("camera", "microphone"), True, True)
    return Grant(True, _AV, True, True)


def max_participants(kind: str, declared: int) -> int:
    # people + the agent + one egress recorder
    if kind == "voice_screening":
        return 3
    return max(declared, 2) + 2


# ---------------------------------------------------------------- consent


@dataclass(frozen=True, slots=True)
class Presence:
    role: str
    recording_consent: bool
    ai_consent: bool


def consented(consents: dict[str, Any], kind: str) -> bool:
    entry = consents.get(kind)
    return bool(isinstance(entry, dict) and entry.get("granted") and not entry.get("revoked_at"))


def join_requirements(session_kind: str, agent_mode: str, role: str) -> tuple[str, ...]:
    """Consents a participant must have before Core issues a token."""
    if session_kind == "voice_screening" and role == "candidate":
        # the assistant is an AI that listens, transcribes and summarises: no consent, no call
        return ("ai_processing",)
    return ()


def missing_consents(
    session_kind: str, agent_mode: str, role: str, consents: dict[str, Any]
) -> list[str]:
    return [
        c for c in join_requirements(session_kind, agent_mode, role) if not consented(consents, c)
    ]


def recording_allowed(recording_mode: str, present: list[Presence]) -> bool:
    """Record only when asked for and every person in the room said yes. Agents and the
    recorder are not people; an empty room is never recorded."""
    if recording_mode == "off":
        return False
    people = [p for p in present if p.role != "agent"]
    return bool(people) and all(p.recording_consent for p in people)


def transcribable(agent_mode: str, presence: Presence) -> bool:
    return agent_mode != "none" and presence.ai_consent


# ---------------------------------------------------------------- scripts

_DATA = Path(__file__).parent / "data"


@lru_cache(maxsize=1)
def _protected_patterns() -> re.Pattern[str]:
    raw = json.loads((_DATA / "protected_attributes.json").read_text(encoding="utf-8"))
    parts = [f"(?:{p})" for p in raw["en"]] + [f"(?:(?<!\\w){p})" for p in raw["fa"]]
    return re.compile("|".join(parts), re.IGNORECASE)


_FA_FOLD = str.maketrans({"ي": "ی", "ك": "ک", "\u200c": " ", "ۀ": "ه", "ة": "ه"})


def fold(text: str) -> str:
    """Normalise Persian/Arabic letters, digits and spaces for matching."""
    text = unicodedata.normalize("NFKC", text).translate(_FA_FOLD)
    return re.sub(r"\s+", " ", text).strip().lower()


def sensitive_topic(text: str) -> bool:
    return _protected_patterns().search(fold(text)) is not None


class ScriptQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.:-]+$")
    text: str = Field(min_length=3, max_length=300)
    type: Literal["yes_no", "choice", "number", "text"] = "text"
    options: list[str] = Field(default_factory=list, max_length=8)
    required: bool = True
    followup: bool = True

    @field_validator("options")
    @classmethod
    def _options(cls, value: list[str]) -> list[str]:
        cleaned = [v.strip() for v in value if v.strip()]
        if any(len(v) > 80 for v in cleaned):
            raise ValueError("options are at most 80 characters")
        return cleaned

    @model_validator(mode="after")
    def _shape(self) -> ScriptQuestion:
        if self.type == "choice" and len(self.options) < 2:
            raise ValueError("a choice question needs at least two options")
        if self.type != "choice" and self.options:
            raise ValueError("only choice questions have options")
        return self


class Script(BaseModel):
    """What the product asks in a voice screening. The agent reads these questions as they are,
    in order; it may add one clarifying question per answer and never decides anything."""

    model_config = ConfigDict(extra="forbid")

    language: Literal["fa", "en"] | None = None
    intro: str | None = Field(default=None, max_length=400)
    questions: list[ScriptQuestion] = Field(min_length=1, max_length=10)
    closing: str | None = Field(default=None, max_length=400)

    @model_validator(mode="after")
    def _unique_and_fair(self) -> Script:
        ids = [q.id for q in self.questions]
        if len(set(ids)) != len(ids):
            raise ValueError("question ids must be unique")
        for text in [*(q.text for q in self.questions), self.intro or "", self.closing or ""]:
            if text and sensitive_topic(text):
                raise ValueError(f"the script asks about a protected attribute: {text[:60]}")
        return self


def validate_script(raw: dict[str, Any] | None, *, kind: str, locale: str) -> dict[str, Any]:
    """The script a voice screening needs (or an empty dict for other kinds)."""
    if kind != "voice_screening":
        if raw:
            raise ValueError("only voice_screening sessions take a script")
        return {}
    if not raw:
        raise ValueError("a voice_screening session needs a script with questions")
    script = Script.model_validate(raw)
    data = script.model_dump()
    data["language"] = script.language or ("fa" if locale == "fa" else "en")
    return data


__all__ = [
    "CONSENTS",
    "END_REASONS",
    "KINDS",
    "ROLES",
    "STAFF_ROLES",
    "TERMINAL",
    "Grant",
    "Presence",
    "Script",
    "ScriptQuestion",
    "TransitionError",
    "billable_minutes",
    "consented",
    "deadline",
    "duration_seconds",
    "fold",
    "grant_for",
    "is_open",
    "join_requirements",
    "max_participants",
    "missing_consents",
    "recording_allowed",
    "sensitive_topic",
    "transcribable",
    "transition",
    "validate_script",
]
