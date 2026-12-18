"""Realtime sessions: creation, tokens and join links, consent, LiveKit webhooks, agent
reports, recordings, metering and retention."""

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

import structlog
from livekit import api as lk
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core import audit, outbox
from resana_core.crypto import contact_hash, random_token, token_hash
from resana_core.errors import ProblemError, conflict, invalid, not_found
from resana_core.kit.ids import new_id
from resana_core.models import Grant, Org, ProcessedEvent, StoredFile
from resana_core.realtime import rules
from resana_core.realtime.config import RealtimeSettings
from resana_core.realtime.livekit import (
    ATTR_AI,
    ATTR_PARTICIPANT,
    ATTR_RECORDING,
    ATTR_ROLE,
    LiveKitGateway,
    RealtimeUnavailableError,
    S3Target,
    participant_token,
)
from resana_core.realtime.models import RealtimeParticipant, RealtimeSession, RealtimeTranscript
from resana_core.runtime import Runtime
from resana_core.services import billing, consent, files

log = structlog.get_logger(__name__)

PRODUCT = "platform"
GRANT_PURPOSES = {"recording": "realtime_recording", "ai_processing": "realtime_ai_processing"}
UNIT_MINUTES = "realtime_minutes"
UNIT_RECORDING_MINUTES = "realtime_recording_minutes"
FORBIDDEN_SUMMARY_KEYS = frozenset(
    {
        "decision",
        "recommendation",
        "recommend",
        "hire",
        "reject",
        "verdict",
        "score",
        "rating",
        "fit",
        "pass",
        "fail",
        "ranking",
    }
)


@lru_cache(maxsize=2)
def _locale(locale: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(
        (Path(__file__).parent / "locales" / f"{locale}.json").read_text(encoding="utf-8")
    )
    return data


@lru_cache(maxsize=1)
def consent_version() -> str:
    """Identifies the consent wording people agreed to; changes whenever the copy changes."""
    texts = json.dumps([_locale(lc)["consent"] for lc in ("fa", "en")], sort_keys=True)
    return "realtime-" + hashlib.sha256(texts.encode()).hexdigest()[:12]


def consent_texts(retention_days: int) -> dict[str, dict[str, str]]:
    """The consent wording a join page must show, in both languages (locales/*.json)."""
    return {
        kind: {
            locale: str(_locale(locale)["consent"][kind]).replace("{days}", str(retention_days))
            for locale in ("fa", "en")
        }
        for kind in rules.CONSENTS
    }


@dataclass(slots=True)
class Actor:
    """Who acts, for audit and authorization."""

    kind: str
    id: str
    product: str | None
    user_id: str | None

    def as_dict(self) -> dict[str, str]:
        return {"type": self.kind, "id": self.id}


def _now() -> datetime:
    return datetime.now(UTC)


def cfg_of(rt: Runtime) -> RealtimeSettings:
    return rt.settings.realtime


def gateway(rt: Runtime) -> LiveKitGateway:
    if rt.realtime is None or not cfg_of(rt).enabled:
        raise ProblemError(
            503,
            "realtime_unavailable",
            "realtime voice and video are not configured on this Core",
            retry_after=60,
        )
    return rt.realtime


def _unavailable(exc: RealtimeUnavailableError) -> ProblemError:
    log.warning("realtime.livekit_unavailable", error=str(exc))
    return ProblemError(
        503, "realtime_unavailable", "the media server is not reachable right now", retry_after=15
    )


# ------------------------------------------------------------------ views


def participant_view(p: RealtimeParticipant) -> dict[str, Any]:
    return {
        "id": p.id,
        "role": p.role,
        "display_name": p.display_name,
        "user_id": p.user_id,
        "external_ref": p.external_ref,
        "consents": {
            kind: {
                "granted": bool(entry.get("granted")),
                "at": entry.get("at"),
                "method": entry.get("method"),
                "grant_id": entry.get("grant_id"),
            }
            for kind, entry in (p.consents or {}).items()
            if isinstance(entry, dict)
        },
        "joined_at": p.joined_at.isoformat() if p.joined_at else None,
        "left_at": p.left_at.isoformat() if p.left_at else None,
        "present": p.present,
        "join_link": {
            "expires_at": p.join_expires_at.isoformat() if p.join_expires_at else None,
            "uses": p.join_uses,
        }
        if p.join_code_hash
        else None,
    }


def session_view(
    s: RealtimeSession, participants: list[RealtimeParticipant], cfg: RealtimeSettings
) -> dict[str, Any]:
    return {
        "id": s.id,
        "org_id": s.org_id,
        "product": s.product,
        "kind": s.kind,
        "subject_ref": s.subject_ref,
        "title": s.title,
        "locale": s.locale,
        "status": s.status,
        "end_reason": s.end_reason,
        "created_at": s.created_at.isoformat(),
        "expires_at": s.expires_at.isoformat(),
        "started_at": s.started_at.isoformat() if s.started_at else None,
        "ended_at": s.ended_at.isoformat() if s.ended_at else None,
        "max_duration_seconds": s.max_duration_seconds,
        "duration_seconds": rules.duration_seconds(s.started_at, s.ended_at),
        "agent": {"mode": s.agent_mode, "status": s.agent_status},
        "recording": {
            "mode": s.recording_mode,
            "status": s.recording_status,
            "file_id": s.recording_file_id,
            "retain_until": s.recording_retain_until.isoformat()
            if s.recording_retain_until
            else None,
        },
        "transcript": {"status": s.transcript_status},
        "participants": [participant_view(p) for p in participants],
        "livekit": {"room": s.room_name, "url": cfg.public_url},
    }


async def participants_of(db: AsyncSession, session_id: str) -> list[RealtimeParticipant]:
    rows = await db.scalars(
        select(RealtimeParticipant)
        .where(RealtimeParticipant.session_id == session_id)
        .order_by(RealtimeParticipant.created_at, RealtimeParticipant.id)
    )
    return list(rows.all())


# ------------------------------------------------------------------ consent


async def _grant(
    db: AsyncSession, s: RealtimeSession, p: RealtimeParticipant, kind: str
) -> str | None:
    """A Core consent grant for the person: by account, or by the contact hash the product gave
    (the contact itself is never stored here)."""
    if not p.user_id and not p.contact_hash:
        return None
    grant = Grant(
        id=new_id("grt"),
        subject_type="user" if p.user_id else "contact",
        user_id=p.user_id,
        contact_hash=None if p.user_id else p.contact_hash,
        org_id=s.org_id,
        product=s.product,
        purpose=GRANT_PURPOSES[kind],
        resource=f"realtime_session:{s.id}",
        scope=[],
        created_at=_now(),
    )
    db.add(grant)
    await db.flush()
    await outbox.emit(
        db,
        "core.consent.granted",
        key=grant.id,
        org_id=s.org_id,
        data={
            "grant_id": grant.id,
            "purpose": grant.purpose,
            "product": s.product,
            "resource": grant.resource,
        },
    )
    return grant.id


async def _record_consent(
    db: AsyncSession,
    s: RealtimeSession,
    p: RealtimeParticipant,
    kind: str,
    *,
    granted: bool,
    method: str,
) -> None:
    entry: dict[str, Any] = {
        "granted": granted,
        "at": _now().isoformat(),
        "method": method,
        "version": consent_version(),
    }
    previous = (p.consents or {}).get(kind)
    if granted:
        grant_id = await _grant(db, s, p, kind)
        if grant_id:
            entry["grant_id"] = grant_id
    elif isinstance(previous, dict) and previous.get("grant_id"):
        revoked = await consent.check(db, str(previous["grant_id"]))
        if revoked is not None:
            await consent.revoke(db, revoked)
    p.consents = {**(p.consents or {}), kind: entry}
    await audit.record(
        db,
        org_id=s.org_id,
        product=s.product,
        actor={"type": "participant", "id": p.id},
        action="realtime.consent.recorded",
        subject=s.id,
        meta={
            "consent": kind,
            "granted": granted,
            "method": method,
            "grant_id": entry.get("grant_id"),
        },
    )


async def _attested_grant(db: AsyncSession, s: RealtimeSession, kind: str, grant_id: str) -> str:
    """A product attests consent it collected itself by naming a live Core grant."""
    grant = await consent.check(db, grant_id)
    if grant is None or grant.org_id != s.org_id or grant.product != s.product:
        raise invalid(f"consent grant {grant_id} is not valid for this session", field="consents")
    if grant.purpose != GRANT_PURPOSES[kind]:
        raise invalid(
            f"grant {grant_id} has purpose {grant.purpose}, expected {GRANT_PURPOSES[kind]}",
            field="consents",
        )
    return grant.id


# ------------------------------------------------------------------ create


@dataclass(slots=True)
class ParticipantSpec:
    role: str
    display_name: str
    user_id: str | None = None
    contact: str | None = None
    external_ref: str | None = None
    consent_grants: dict[str, str] | None = None


async def add_participant(
    db: AsyncSession, s: RealtimeSession, spec: ParticipantSpec
) -> RealtimeParticipant:
    if spec.role not in rules.ROLES[s.kind]:
        raise invalid(
            f"role {spec.role} is not allowed in a {s.kind} session; "
            f"use one of {sorted(rules.ROLES[s.kind])}",
            field="participants",
        )
    participant_id = new_id("rtp")
    p = RealtimeParticipant(
        id=participant_id,
        session_id=s.id,
        role=spec.role,
        identity=participant_id,
        user_id=spec.user_id,
        display_name=spec.display_name.strip()[:120] or spec.role,
        contact_hash=contact_hash(spec.contact) if spec.contact else None,
        external_ref=spec.external_ref,
        consents={},
        created_at=_now(),
    )
    db.add(p)
    await db.flush()
    for kind, grant_id in (spec.consent_grants or {}).items():
        if kind not in rules.CONSENTS:
            raise invalid(f"unknown consent {kind}", field="consents")
        checked = await _attested_grant(db, s, kind, grant_id)
        p.consents = {
            **p.consents,
            kind: {
                "granted": True,
                "at": _now().isoformat(),
                "method": "product_grant",
                "grant_id": checked,
                "version": consent_version(),
            },
        }
    return p


async def check_quota(db: AsyncSession, *, org_id: str, product: str) -> None:
    cap = await billing.unit_cap(db, org_id, product, UNIT_MINUTES)
    if cap is None:
        return
    used = (await billing.usage(db, org_id, product)).get(UNIT_MINUTES, 0)
    if used >= cap:
        raise ProblemError(
            402,
            "quota_exceeded",
            f"the monthly {UNIT_MINUTES} quota of this plan is used up",
            unit=UNIT_MINUTES,
            limit=cap,
            used=used,
        )


async def create_session(
    db: AsyncSession,
    rt: Runtime,
    *,
    actor: Actor,
    org_id: str,
    product: str,
    kind: str,
    subject_ref: str,
    title: str | None,
    locale: str,
    participants: list[ParticipantSpec],
    script: dict[str, Any] | None,
    display: dict[str, Any],
    recording: str,
    ai_notes: bool,
    max_duration_seconds: int | None,
    expires_at: datetime | None,
) -> tuple[RealtimeSession, list[RealtimeParticipant]]:
    cfg = cfg_of(rt)
    gateway(rt)
    if kind not in rules.KINDS:
        raise invalid(f"kind must be one of {list(rules.KINDS)}", field="kind")
    if recording != "off" and not cfg.recording_enabled:
        raise ProblemError(
            409, "recording_unavailable", "recording is not enabled on this Core", field="recording"
        )
    if recording == "audio_video" and kind == "voice_screening":
        raise invalid("a voice screening can only be recorded as audio", field="recording")
    if kind == "voice_screening":
        if ai_notes:
            raise invalid("ai_notes is for interviews and calls", field="ai_notes")
        candidates = [p for p in participants if p.role == "candidate"]
        if len(participants) != 1 or len(candidates) != 1:
            raise invalid("a voice screening has exactly one candidate", field="participants")
    elif not participants:
        raise invalid("declare at least one participant", field="participants")
    try:
        normalized_script = rules.validate_script(script, kind=kind, locale=locale)
    except ValueError as exc:
        code = "sensitive_question" if "protected attribute" in str(exc) else "validation_error"
        raise ProblemError(422, code, str(exc).split("\n")[0], field="script") from exc
    floor, ceiling = cfg.min_duration_seconds, cfg.max_duration_ceiling_seconds
    duration = max_duration_seconds or cfg.default_duration(kind)
    if not floor <= duration <= ceiling:
        raise invalid(
            f"max_duration_seconds must be between {floor} and {ceiling}",
            field="max_duration_seconds",
        )
    now = _now()
    window_end = expires_at or now + timedelta(days=cfg.session_window_days)
    if window_end <= now or window_end > now + timedelta(days=cfg.session_window_max_days):
        raise invalid(
            f"expires_at must be in the next {cfg.session_window_max_days} days",
            field="expires_at",
        )
    await check_quota(db, org_id=org_id, product=product)

    session_id = new_id("rts")
    s = RealtimeSession(
        id=session_id,
        org_id=org_id,
        product=product,
        kind=kind,
        subject_ref=subject_ref,
        title=title,
        locale=locale,
        status="created",
        room_name=f"{product}-{kind.replace('_', '-')}-{session_id.split('_', 1)[1].lower()}",
        created_by=actor.as_dict(),
        max_duration_seconds=duration,
        expires_at=window_end,
        created_at=now,
        agent_mode="screening" if kind == "voice_screening" else ("notes" if ai_notes else "none"),
        agent_status="none",
        script=normalized_script,
        display={k: v for k, v in display.items() if k in ("title", "org_name")},
        recording_mode=recording,
        recording_status="waiting" if recording != "off" else "off",
        transcript_status="none",
    )
    db.add(s)
    await db.flush()
    rows = [await add_participant(db, s, spec) for spec in participants]
    await db.flush()
    await audit.record(
        db,
        org_id=org_id,
        product=product,
        actor=actor.as_dict(),
        action="realtime.session.created",
        subject=s.id,
        meta={
            "kind": kind,
            "subject_ref": subject_ref,
            "participants": len(rows),
            "recording": recording,
            "agent_mode": s.agent_mode,
        },
    )
    return s, rows


# ------------------------------------------------------------------ access


async def load_session(db: AsyncSession, session_id: str, *, lock: bool = False) -> RealtimeSession:
    query = select(RealtimeSession).where(RealtimeSession.id == session_id)
    if lock:
        query = query.with_for_update()
    s = await db.scalar(query)
    if s is None:
        raise not_found("realtime session")
    return s


def authorize(s: RealtimeSession, actor: Actor, org_id: str) -> None:
    """Products see their own sessions in the caller's org; anyone else nothing."""
    if s.org_id != org_id:
        raise not_found("realtime session")
    if actor.kind == "service":
        if actor.product != s.product:
            raise not_found("realtime session")
        return
    raise not_found("realtime session")


async def authorize_user(
    db: AsyncSession, s: RealtimeSession, actor: Actor, org_id: str
) -> RealtimeParticipant:
    """A signed-in person sees a session only as one of its participants."""
    if s.org_id != org_id or actor.user_id is None:
        raise not_found("realtime session")
    p = await db.scalar(
        select(RealtimeParticipant).where(
            RealtimeParticipant.session_id == s.id, RealtimeParticipant.user_id == actor.user_id
        )
    )
    if p is None:
        raise not_found("realtime session")
    return p


# ------------------------------------------------------------------ agent


async def agent_token(rt: Runtime, s: RealtimeSession) -> str:
    """A Core token bound to one session: the agent can call the AI endpoint for the session's
    org and product and post the session's report, nothing else."""
    cfg = cfg_of(rt)
    ttl = s.max_duration_seconds + cfg.end_grace_seconds + cfg.transcript_wait_minutes * 60
    return await rt.keys.sign(
        {
            "sub": cfg.agent_name,
            "aud": ["resana"],
            "azp": cfg.agent_name,
            "client_id": cfg.agent_name,
            "resana_actor": "service",
            "token_type": "service",
            "product": s.product,
            "org": s.org_id,
            "scope": cfg.agent_scopes,
            "realtime_session": s.id,
            "jti": new_id("rt"),
        },
        ttl,
    )


async def dispatch_metadata(db: AsyncSession, rt: Runtime, s: RealtimeSession) -> dict[str, Any]:
    org = await db.get(Org, s.org_id)
    org_name = (s.display or {}).get("org_name") or (
        (org.name if s.locale == "fa" else (org.name_en or org.name)) if org else None
    )
    return {
        "v": 1,
        "session_id": s.id,
        "org_id": s.org_id,
        "product": s.product,
        "kind": s.kind,
        "mode": s.agent_mode,
        "locale": s.locale,
        "recording": s.recording_mode != "off",
        "max_duration_seconds": s.max_duration_seconds,
        "script": s.script,
        "display": {"title": (s.display or {}).get("title") or s.title, "org_name": org_name},
        "core_token": await agent_token(rt, s),
    }


async def _prepare_room(db: AsyncSession, rt: Runtime, s: RealtimeSession) -> None:
    """Create the room and dispatch the agent the first time someone is let in."""
    gw = gateway(rt)
    declared = len(await participants_of(db, s.id))
    try:
        if not s.room_sid:
            s.room_sid = await gw.ensure_room(
                s.room_name,
                max_participants=rules.max_participants(s.kind, declared),
                metadata={"session_id": s.id, "kind": s.kind, "product": s.product},
            )
        if s.agent_mode != "none" and s.agent_status == "none":
            s.agent_dispatch_id = await gw.dispatch_agent(
                s.room_name, await dispatch_metadata(db, rt, s)
            )
            s.agent_status = "dispatched"
            if s.transcript_status == "none":
                s.transcript_status = "pending"
    except RealtimeUnavailableError as exc:
        raise _unavailable(exc) from exc


def _attributes(p: RealtimeParticipant) -> dict[str, str]:
    return {
        ATTR_ROLE: p.role,
        ATTR_PARTICIPANT: p.id,
        ATTR_AI: "true" if rules.consented(p.consents, "ai_processing") else "false",
        ATTR_RECORDING: "true" if rules.consented(p.consents, "recording") else "false",
    }


def _livekit_token(cfg: RealtimeSettings, s: RealtimeSession, p: RealtimeParticipant) -> str:
    try:
        return participant_token(
            cfg,
            room=s.room_name,
            identity=p.identity,
            name=p.display_name,
            grant=rules.grant_for(s.kind, p.role),
            attributes=_attributes(p),
        )
    except RealtimeUnavailableError as exc:
        raise _unavailable(exc) from exc


def _ensure_joinable(s: RealtimeSession, p: RealtimeParticipant) -> None:
    if not rules.is_open(s.status):
        raise ProblemError(
            409, "session_closed", f"the session is {s.status}", session_status=s.status
        )
    if s.expires_at < _now() and s.status == "created":
        raise ProblemError(
            409, "session_closed", "the session has expired", session_status="expired"
        )
    missing = rules.missing_consents(s.kind, s.agent_mode, p.role, p.consents)
    if missing:
        raise ProblemError(
            409,
            "consent_required",
            f"{p.role} needs to consent to {', '.join(missing)} before joining",
            consents=missing,
        )


# ------------------------------------------------------------------ tokens and links


async def issue_token(
    db: AsyncSession,
    rt: Runtime,
    s: RealtimeSession,
    p: RealtimeParticipant,
    *,
    actor: Actor,
) -> dict[str, Any]:
    cfg = cfg_of(rt)
    _ensure_joinable(s, p)
    await _prepare_room(db, rt, s)
    token = _livekit_token(cfg, s, p)
    await audit.record(
        db,
        org_id=s.org_id,
        product=s.product,
        actor=actor.as_dict(),
        action="realtime.token.issued",
        subject=s.id,
        meta={"participant_id": p.id, "role": p.role},
    )
    return {
        "participant_id": p.id,
        "url": cfg.public_url,
        "room": s.room_name,
        "token": token,
        "expires_at": (_now() + timedelta(seconds=cfg.livekit_token_ttl_seconds)).isoformat(),
    }


_TEMPLATE_RE = re.compile(r"^https?://[^\s{}]+\{code\}[^\s{}]*$")


async def issue_link(
    db: AsyncSession,
    rt: Runtime,
    s: RealtimeSession,
    p: RealtimeParticipant,
    *,
    actor: Actor,
    ttl_minutes: int | None,
    url_template: str | None,
) -> dict[str, Any]:
    """A join link for someone without an account. Only the code's hash is stored; a new link
    replaces the previous one."""
    cfg = cfg_of(rt)
    if not rules.is_open(s.status):
        raise ProblemError(
            409, "session_closed", f"the session is {s.status}", session_status=s.status
        )
    ttl = ttl_minutes or cfg.join_link_ttl_minutes
    if not 5 <= ttl <= cfg.join_link_max_ttl_minutes:
        raise invalid(
            f"expires_in_minutes must be between 5 and {cfg.join_link_max_ttl_minutes}",
            field="expires_in_minutes",
        )
    template = url_template or cfg.join_url_template
    if template and not _TEMPLATE_RE.match(template):
        raise invalid(
            "join_url_template must be an http(s) URL containing {code}", field="join_url_template"
        )
    code = random_token(24)
    p.join_code_hash = token_hash(code)
    p.join_expires_at = min(_now() + timedelta(minutes=ttl), s.expires_at)
    p.join_uses = 0
    await audit.record(
        db,
        org_id=s.org_id,
        product=s.product,
        actor=actor.as_dict(),
        action="realtime.join_link.issued",
        subject=s.id,
        meta={"participant_id": p.id, "role": p.role, "expires_at": p.join_expires_at.isoformat()},
    )
    return {
        "participant_id": p.id,
        "join_code": code,
        "join_url": template.replace("{code}", code) if template else None,
        "expires_at": p.join_expires_at.isoformat(),
        "max_uses": cfg.join_link_max_uses,
    }


async def _by_code(
    db: AsyncSession, code: str, *, lock: bool
) -> tuple[RealtimeSession, RealtimeParticipant]:
    query = select(RealtimeParticipant).where(
        RealtimeParticipant.join_code_hash == token_hash(code)
    )
    if lock:
        query = query.with_for_update()
    p = await db.scalar(query)
    if p is None or p.join_expires_at is None or p.join_expires_at < _now():
        raise ProblemError(404, "join_link_invalid", "this link is not valid or has expired")
    s = await load_session(db, p.session_id, lock=lock)
    return s, p


async def preview_link(db: AsyncSession, rt: Runtime, code: str) -> dict[str, Any]:
    """What the join page shows before anyone connects: who invites, what kind of session,
    the consents to ask for — no personal data of others."""
    cfg = cfg_of(rt)
    s, p = await _by_code(db, code, lock=False)
    org = await db.get(Org, s.org_id)
    needed: list[str] = list(rules.join_requirements(s.kind, s.agent_mode, p.role))
    optional: list[str] = []
    if s.agent_mode != "none" and "ai_processing" not in needed:
        optional.append("ai_processing")
    if s.recording_mode != "off":
        optional.append("recording")
    texts = consent_texts(cfg.recording_retention_days)
    return {
        "session": {
            "kind": s.kind,
            "status": s.status,
            "locale": s.locale,
            "title": (s.display or {}).get("title") or s.title,
            "org_name": (s.display or {}).get("org_name") or (org.name if org else None),
            "ai_assistant": s.agent_mode == "screening",
            "ai_notes": s.agent_mode == "notes",
            "recording": s.recording_mode,
            "max_duration_seconds": s.max_duration_seconds,
        },
        "participant": {"role": p.role, "display_name": p.display_name},
        "consents": {
            "required": needed,
            "optional": optional,
            "given": {k: rules.consented(p.consents, k) for k in rules.CONSENTS if k in p.consents},
            "texts": {k: texts[k] for k in [*needed, *optional]},
            "version": consent_version(),
        },
        "expires_at": p.join_expires_at.isoformat() if p.join_expires_at else None,
    }


async def redeem_link(
    db: AsyncSession,
    rt: Runtime,
    code: str,
    *,
    consents: dict[str, bool],
    display_name: str | None,
) -> dict[str, Any]:
    cfg = cfg_of(rt)
    s, p = await _by_code(db, code, lock=True)
    if p.join_uses >= cfg.join_link_max_uses:
        raise ProblemError(
            409, "join_link_used", "this link was used too many times; ask for a new one"
        )
    for kind, granted in consents.items():
        if kind not in rules.CONSENTS:
            raise invalid(f"unknown consent {kind}", field="consents")
        current = (p.consents or {}).get(kind)
        if isinstance(current, dict) and bool(current.get("granted")) == granted:
            continue
        await _record_consent(db, s, p, kind, granted=granted, method="join_page")
    if display_name and p.role == "candidate":
        p.display_name = display_name.strip()[:120] or p.display_name
    p.join_uses += 1
    result = await issue_token(db, rt, s, p, actor=Actor("participant", p.id, s.product, p.user_id))
    return {
        **result,
        "session": {"id": s.id, "kind": s.kind, "locale": s.locale},
        "recording": s.recording_mode != "off" and rules.consented(p.consents, "recording"),
    }


# ------------------------------------------------------------------ end


async def _metering(db: AsyncSession, s: RealtimeSession) -> None:
    if s.usage_recorded:
        return
    minutes = rules.billable_minutes(rules.duration_seconds(s.started_at, s.ended_at))
    if minutes:
        await billing.record_usage(
            db,
            org_id=s.org_id,
            product=s.product,
            unit=UNIT_MINUTES,
            quantity=minutes,
            key=f"realtime:{s.id}:minutes",
        )
    s.usage_recorded = True


async def _close(
    db: AsyncSession, s: RealtimeSession, event: str, reason: str, *, at: datetime | None = None
) -> bool:
    """Apply a closing event; emits `core.realtime.session_ended` once."""
    before = s.status
    after = rules.transition(before, event)
    if after == before:
        return False
    now = at or _now()
    s.status = after
    s.end_reason = reason
    s.ended_at = now
    if after == "ended":
        await _metering(db, s)
        if s.agent_mode != "none" and s.transcript_status == "none":
            s.transcript_status = "failed"
    else:
        s.usage_recorded = True
        if s.transcript_status == "pending":
            s.transcript_status = "none"
    for p in await participants_of(db, s.id):
        if p.present:
            p.present = False
            p.left_at = now
            if p.joined_at:
                p.seconds_present += int((now - p.joined_at).total_seconds())
        p.join_code_hash = None
    await outbox.emit(
        db,
        "core.realtime.session_ended",
        key=s.id,
        org_id=s.org_id,
        data={
            "session_id": s.id,
            "product": s.product,
            "kind": s.kind,
            "subject_ref": s.subject_ref,
            "status": s.status,
            "end_reason": reason,
            "started_at": s.started_at.isoformat() if s.started_at else None,
            "ended_at": now.isoformat(),
            "duration_seconds": rules.duration_seconds(s.started_at, now),
            "recording": s.recording_status,
            "transcript": s.transcript_status,
        },
    )
    await audit.record(
        db,
        org_id=s.org_id,
        product=s.product,
        actor={"type": "system", "id": "realtime"},
        action="realtime.session.ended",
        subject=s.id,
        meta={"status": s.status, "reason": reason},
    )
    return True


async def end_session(
    db: AsyncSession, rt: Runtime, s: RealtimeSession, *, actor: Actor, reason: str | None
) -> bool:
    if not rules.is_open(s.status):
        return False
    await _close(db, s, "end", reason or ("ended_by_host" if s.status == "live" else "cancelled"))
    await audit.record(
        db,
        org_id=s.org_id,
        product=s.product,
        actor=actor.as_dict(),
        action="realtime.session.end_requested",
        subject=s.id,
        meta={"reason": reason},
    )
    if s.room_sid and rt.realtime is not None:
        try:
            await rt.realtime.delete_room(s.room_name)
        except RealtimeUnavailableError as exc:
            # the reaper deletes the room of an ended session once LiveKit answers again
            log.warning("realtime.room_delete_deferred", session_id=s.id, error=str(exc))
            return False
    return True


# ------------------------------------------------------------------ webhooks


async def _first_time(db: AsyncSession, event_id: str) -> bool:
    if not event_id:
        return True
    inserted = await db.execute(
        insert(ProcessedEvent)
        .values(consumer="livekit-webhook", event_id=event_id[:80], processed_at=_now())
        .on_conflict_do_nothing()
        .returning(ProcessedEvent.event_id)
    )
    return inserted.first() is not None


def _participant_kind(info: lk.ParticipantInfo) -> str:
    if info.kind == lk.ParticipantInfo.Kind.AGENT:
        return "agent"
    if info.kind == lk.ParticipantInfo.Kind.EGRESS:
        return "egress"
    return "standard"


def _at(event: lk.WebhookEvent) -> datetime:
    return datetime.fromtimestamp(event.created_at, UTC) if event.created_at else _now()


async def handle_webhook(rt: Runtime, event: lk.WebhookEvent) -> str:
    """Apply one verified LiveKit webhook. Duplicates (same event id) are ignored."""
    room_name = event.room.name or event.egress_info.room_name
    async with rt.sessionmaker() as db, db.begin():
        if not await _first_time(db, event.id):
            return "duplicate"
        s = await db.scalar(
            select(RealtimeSession).where(RealtimeSession.room_name == room_name).with_for_update()
        )
        if s is None:
            log.info("realtime.webhook_unknown_room", event=event.event, room=room_name)
            return "ignored"
        kind = event.event
        if kind == "room_started":
            s.room_sid = event.room.sid or s.room_sid
        elif kind == "participant_joined":
            await _on_joined(db, rt, s, event)
        elif kind in ("participant_left", "participant_connection_aborted"):
            await _on_left(db, rt, s, event)
        elif kind == "room_finished":
            transcript = await db.get(RealtimeTranscript, s.id)
            reason = (
                transcript.outcome if transcript and transcript.outcome else None
            ) or "room_closed"
            await _close(db, s, "room_finished", reason, at=_at(event))
        elif kind in ("egress_started", "egress_updated"):
            if (
                event.egress_info.egress_id == s.recording_egress_id
                and s.recording_status == "starting"
            ):
                s.recording_status = "active"
        elif kind == "egress_ended":
            await _on_egress_ended(db, rt, s, event.egress_info)
        return kind


async def _present(db: AsyncSession, s: RealtimeSession) -> list[rules.Presence]:
    return [
        rules.Presence(
            role=p.role,
            recording_consent=rules.consented(p.consents, "recording"),
            ai_consent=rules.consented(p.consents, "ai_processing"),
        )
        for p in await participants_of(db, s.id)
        if p.present
    ]


async def _on_joined(
    db: AsyncSession, rt: Runtime, s: RealtimeSession, event: lk.WebhookEvent
) -> None:
    info = event.participant
    if _participant_kind(info) == "agent":
        s.agent_status = "joined"
        return
    if _participant_kind(info) == "egress":
        return
    p = await db.scalar(
        select(RealtimeParticipant).where(
            RealtimeParticipant.session_id == s.id, RealtimeParticipant.identity == info.identity
        )
    )
    if p is None:
        log.warning("realtime.unknown_participant", session_id=s.id, identity=info.identity)
        return
    now = _at(event)
    p.present = True
    p.joined_at = p.joined_at or now
    p.left_at = None
    if s.status == "created":
        s.status = rules.transition(s.status, "joined")
        s.started_at = now
        await outbox.emit(
            db,
            "core.realtime.session_started",
            key=s.id,
            org_id=s.org_id,
            data={
                "session_id": s.id,
                "product": s.product,
                "kind": s.kind,
                "subject_ref": s.subject_ref,
                "started_at": now.isoformat(),
            },
        )
    await _apply_recording_policy(db, rt, s)


async def _on_left(
    db: AsyncSession, rt: Runtime, s: RealtimeSession, event: lk.WebhookEvent
) -> None:
    info = event.participant
    if _participant_kind(info) == "agent":
        s.agent_status = "left"
        return
    p = await db.scalar(
        select(RealtimeParticipant).where(
            RealtimeParticipant.session_id == s.id, RealtimeParticipant.identity == info.identity
        )
    )
    if p is None or not p.present:
        return
    now = _at(event)
    p.present = False
    p.left_at = now
    if p.joined_at:
        p.seconds_present += max(int((now - p.joined_at).total_seconds()), 0)


def _s3_target(rt: Runtime) -> S3Target | None:
    settings = rt.settings
    if settings.storage_backend != "s3" or not settings.s3_access_key or not settings.s3_secret_key:
        return None
    return S3Target(
        bucket=settings.s3_bucket,
        region=settings.s3_region,
        endpoint=cfg_of(rt).egress_s3_endpoint or settings.s3_endpoint,
        access_key=settings.s3_access_key.get_secret_value(),
        secret_key=settings.s3_secret_key.get_secret_value(),
    )


async def _apply_recording_policy(db: AsyncSession, rt: Runtime, s: RealtimeSession) -> None:
    """Start recording once everyone present consented; stop it the moment someone who did not
    consent is in the room. A stopped recording is not restarted."""
    if s.recording_mode == "off" or rt.realtime is None:
        return
    allowed = rules.recording_allowed(s.recording_mode, await _present(db, s))
    if allowed and s.recording_status == "waiting":
        target = _s3_target(rt)
        if target is None:
            s.recording_status = "failed"
            log.error("realtime.recording_without_s3", session_id=s.id)
            return
        file_id = new_id("file")
        extension = "ogg" if s.recording_mode == "audio" else "mp4"
        path = f"realtime/{s.org_id}/{_now():%Y/%m}/{file_id}"
        try:
            s.recording_egress_id = await rt.realtime.start_recording(
                s.room_name,
                audio_only=s.recording_mode == "audio",
                filepath=f"{path}.{extension}",
                s3=target,
            )
        except RealtimeUnavailableError as exc:
            log.warning("realtime.recording_start_failed", session_id=s.id, error=str(exc))
            s.recording_status = "failed"
            return
        s.recording_file_id = file_id
        s.recording_path = f"{path}.{extension}"
        s.recording_status = "starting"
        await audit.record(
            db,
            org_id=s.org_id,
            product=s.product,
            actor={"type": "system", "id": "realtime"},
            action="realtime.recording.started",
            subject=s.id,
            meta={"egress_id": s.recording_egress_id, "mode": s.recording_mode},
        )
    elif not allowed and s.recording_status in ("starting", "active") and s.recording_egress_id:
        try:
            await rt.realtime.stop_recording(s.recording_egress_id)
        except RealtimeUnavailableError:
            log.exception("realtime.recording_stop_failed", session_id=s.id)
        s.recording_status = "stopped"
        await audit.record(
            db,
            org_id=s.org_id,
            product=s.product,
            actor={"type": "system", "id": "realtime"},
            action="realtime.recording.stopped",
            subject=s.id,
            meta={"reason": "consent_missing"},
        )


async def _on_egress_ended(
    db: AsyncSession, rt: Runtime, s: RealtimeSession, info: lk.EgressInfo
) -> None:
    if info.egress_id != s.recording_egress_id or not s.recording_file_id:
        return
    results = list(info.file_results)
    if info.status != lk.EgressStatus.EGRESS_COMPLETE or not results:
        s.recording_status = "failed"
        log.warning("realtime.recording_failed", session_id=s.id, error=info.error)
        return
    result = results[0]
    retain_until = _now() + timedelta(days=cfg_of(rt).recording_retention_days)
    path = s.recording_path or str(result.filename)
    audio = s.recording_mode == "audio"
    db.add(
        StoredFile(
            id=s.recording_file_id,
            org_id=s.org_id,
            product=s.product,
            owner_user_id=None,
            name=f"{s.room_name}.{'ogg' if audio else 'mp4'}",
            declared_type="audio/ogg" if audio else "video/mp4",
            content_type="audio/ogg" if audio else "video/mp4",
            declared_size=int(result.size),
            size=int(result.size),
            storage_key=path,
            scan_status="not_scanned",
            created_at=_now(),
            uploaded_at=_now(),
            upload_expires_at=_now(),
            retain_until=retain_until,
        )
    )
    s.recording_status = "ready" if s.recording_status != "stopped" else "stopped"
    s.recording_retain_until = retain_until
    minutes = rules.billable_minutes(int(result.duration // 1_000_000_000))
    if minutes:
        await billing.record_usage(
            db,
            org_id=s.org_id,
            product=s.product,
            unit=UNIT_RECORDING_MINUTES,
            quantity=minutes,
            key=f"realtime:{s.id}:recording",
        )


# ------------------------------------------------------------------ agent report


def _quote_ok(quote: str, corpus: str) -> bool:
    folded = rules.fold(quote).strip(" .,!?؟،«»\"'")
    return len(folded) >= 2 and folded in corpus


def sanitize_summary(summary: Any, corpus: str) -> tuple[Any, int]:
    """Keep only quotes that literally occur in the transcript and drop anything shaped like a
    decision: the model suggests, people decide. Returns the summary and how many quotes went."""
    dropped = 0

    def walk(value: Any) -> Any:
        nonlocal dropped
        if isinstance(value, dict):
            out: dict[str, Any] = {}
            for key, inner in value.items():
                if str(key).lower() in FORBIDDEN_SUMMARY_KEYS:
                    dropped += 1
                    continue
                if key == "evidence" and isinstance(inner, list):
                    kept = [q for q in inner if isinstance(q, str) and _quote_ok(q, corpus)]
                    dropped += len(inner) - len(kept)
                    out[key] = kept
                else:
                    out[key] = walk(inner)
            if "evidence" in out and not out["evidence"] and out.get("status") == "answered":
                out["status"] = "unclear"
            return out
        if isinstance(value, list):
            return [walk(v) for v in value]
        return value

    return walk(summary), dropped


async def accept_report(
    db: AsyncSession,
    rt: Runtime,
    s: RealtimeSession,
    *,
    outcome: str,
    language: str,
    segments: list[dict[str, Any]],
    summary: dict[str, Any],
    generated_by: str,
    agent: dict[str, Any],
) -> RealtimeTranscript:
    if s.agent_mode == "none":
        raise conflict("this session has no agent")
    existing = await db.get(RealtimeTranscript, s.id)
    if existing is not None:
        raise conflict("the report of this session was already received")
    if outcome not in rules.END_REASONS:
        raise invalid(f"unknown outcome {outcome}", field="outcome")
    speakers_quoted = (
        ("candidate",)
        if s.agent_mode == "screening"
        else ("participant", "candidate", "host", "interviewer")
    )
    corpus = rules.fold(
        "\n".join(
            str(seg.get("text", "")) for seg in segments if seg.get("speaker") in speakers_quoted
        )
    )
    clean, dropped = sanitize_summary(summary, corpus)
    now = _now()
    transcript = RealtimeTranscript(
        session_id=s.id,
        language=language,
        source="agent" if s.agent_mode == "screening" else "notes",
        outcome=outcome,
        segments=segments,
        summary=clean if isinstance(clean, dict) else {},
        summary_generated_by=generated_by,
        agent=agent,
        received_at=now,
        retain_until=now + timedelta(days=cfg_of(rt).transcript_retention_days),
        note=f"{dropped} unsupported quotes or decision fields removed" if dropped else None,
    )
    db.add(transcript)
    s.transcript_status = "ready"
    await outbox.emit(
        db,
        "core.realtime.transcript_ready",
        key=s.id,
        org_id=s.org_id,
        data={
            "session_id": s.id,
            "product": s.product,
            "kind": s.kind,
            "subject_ref": s.subject_ref,
            "outcome": outcome,
            "segments": len(segments),
            "summary_generated_by": generated_by,
        },
    )
    await audit.record(
        db,
        org_id=s.org_id,
        product=s.product,
        actor={"type": "agent", "id": cfg_of(rt).agent_name},
        action="realtime.transcript.received",
        subject=s.id,
        meta={"outcome": outcome, "segments": len(segments), "removed": dropped},
    )
    return transcript


def transcript_view(s: RealtimeSession, t: RealtimeTranscript | None) -> dict[str, Any]:
    if t is None or t.purged_at is not None:
        return {"session_id": s.id, "status": s.transcript_status, "segments": [], "summary": None}
    return {
        "session_id": s.id,
        "status": s.transcript_status,
        "language": t.language,
        "source": t.source,
        "outcome": t.outcome,
        "segments": t.segments,
        "summary": t.summary,
        "summary_generated_by": t.summary_generated_by,
        "received_at": t.received_at.isoformat(),
        "retain_until": t.retain_until.isoformat(),
        "note": t.note,
    }


# ------------------------------------------------------------------ reaper


async def tick(rt: Runtime) -> int:
    """Enforce time limits and expiry, reconcile rooms LiveKit already closed, give up on
    missing transcripts and apply retention. Safe to run in several workers at once."""
    if not cfg_of(rt).enabled:
        return 0
    moved = 0
    moved += await _reap_time_limits(rt)
    moved += await _reap_expired(rt)
    moved += await _reconcile_rooms(rt)
    moved += await _reap_transcripts(rt)
    moved += await _reap_retention(rt)
    return moved


async def _reap_time_limits(rt: Runtime) -> int:
    cfg = cfg_of(rt)
    now = _now()
    rooms: list[str] = []
    async with rt.sessionmaker() as db, db.begin():
        rows = (
            await db.scalars(
                select(RealtimeSession)
                .where(RealtimeSession.status == "live")
                .order_by(RealtimeSession.started_at)
                .limit(200)
                .with_for_update(skip_locked=True)
            )
        ).all()
        for s in rows:
            if (
                s.started_at
                and rules.deadline(s.started_at, s.max_duration_seconds, cfg.end_grace_seconds)
                < now
            ):
                await _close(db, s, "time_limit", "time_limit")
                rooms.append(s.room_name)
    await _delete_rooms(rt, rooms)
    return len(rooms)


async def _reap_expired(rt: Runtime) -> int:
    now = _now()
    async with rt.sessionmaker() as db, db.begin():
        rows = (
            await db.scalars(
                select(RealtimeSession)
                .where(RealtimeSession.status == "created", RealtimeSession.expires_at < now)
                .limit(200)
                .with_for_update(skip_locked=True)
            )
        ).all()
        for s in rows:
            await _close(db, s, "expire", "expired")
    rooms = [s.room_name for s in rows if s.room_sid]
    await _delete_rooms(rt, rooms)
    return len(rows)


async def _delete_rooms(rt: Runtime, rooms: list[str]) -> None:
    if rt.realtime is None:
        return
    for name in rooms:
        try:
            await rt.realtime.delete_room(name)
        except RealtimeUnavailableError as exc:
            log.warning("realtime.room_delete_failed", room=name, error=str(exc))


async def _reconcile_rooms(rt: Runtime) -> int:
    """A missed `room_finished` (LiveKit restarted, webhook lost) must not leave a session live
    forever: rooms LiveKit no longer has are closed here."""
    if rt.realtime is None:
        return 0
    now = _now()
    async with rt.sessionmaker() as db:
        candidates = (
            await db.scalars(
                select(RealtimeSession.room_name).where(
                    RealtimeSession.status == "live",
                    RealtimeSession.started_at < now - timedelta(minutes=2),
                )
            )
        ).all()
    if not candidates:
        return 0
    try:
        alive = await rt.realtime.live_rooms(list(candidates))
    except RealtimeUnavailableError:
        return 0
    gone = [name for name in candidates if name not in alive]
    closed = 0
    for name in gone:
        async with rt.sessionmaker() as db, db.begin():
            s = await db.scalar(
                select(RealtimeSession)
                .where(RealtimeSession.room_name == name)
                .with_for_update(skip_locked=True)
            )
            if s is None or s.status != "live":
                continue
            transcript = await db.get(RealtimeTranscript, s.id)
            reason = (
                transcript.outcome if transcript and transcript.outcome else None
            ) or "room_closed"
            closed += int(await _close(db, s, "room_finished", reason))
    return closed


async def _reap_transcripts(rt: Runtime) -> int:
    cutoff = _now() - timedelta(minutes=cfg_of(rt).transcript_wait_minutes)
    async with rt.sessionmaker() as db, db.begin():
        rows = (
            await db.scalars(
                select(RealtimeSession)
                .where(
                    RealtimeSession.transcript_status == "pending",
                    RealtimeSession.ended_at < cutoff,
                )
                .limit(200)
                .with_for_update(skip_locked=True)
            )
        ).all()
        for s in rows:
            s.transcript_status = "failed"
            log.warning("realtime.transcript_missing", session_id=s.id)
    return len(rows)


async def _reap_retention(rt: Runtime) -> int:
    now = _now()
    count = 0
    async with rt.sessionmaker() as db, db.begin():
        sessions = (
            await db.scalars(
                select(RealtimeSession)
                .where(
                    RealtimeSession.recording_retain_until < now,
                    RealtimeSession.recording_status.in_(("ready", "stopped")),
                )
                .limit(100)
                .with_for_update(skip_locked=True)
            )
        ).all()
        for s in sessions:
            stored = await db.get(StoredFile, s.recording_file_id) if s.recording_file_id else None
            if stored is not None:
                await files.delete(db, rt, stored)
            s.recording_status = "deleted"
            count += 1
            await audit.record(
                db,
                org_id=s.org_id,
                product=s.product,
                actor={"type": "system", "id": "realtime"},
                action="realtime.recording.deleted",
                subject=s.id,
                meta={"reason": "retention"},
            )
        transcripts = (
            await db.scalars(
                select(RealtimeTranscript)
                .where(
                    RealtimeTranscript.retain_until < now, RealtimeTranscript.purged_at.is_(None)
                )
                .limit(200)
                .with_for_update(skip_locked=True)
            )
        ).all()
        for t in transcripts:
            t.segments = []
            t.summary = {}
            t.purged_at = now
            owner = await db.get(RealtimeSession, t.session_id)
            if owner is not None:
                owner.transcript_status = "purged"
            count += 1
    return count


__all__ = [
    "Actor",
    "ParticipantSpec",
    "accept_report",
    "add_participant",
    "authorize",
    "authorize_user",
    "consent_texts",
    "create_session",
    "end_session",
    "handle_webhook",
    "issue_link",
    "issue_token",
    "load_session",
    "participants_of",
    "preview_link",
    "redeem_link",
    "sanitize_summary",
    "session_view",
    "tick",
    "transcript_view",
]
