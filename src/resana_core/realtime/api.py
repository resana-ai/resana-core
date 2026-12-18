"""Platform API of the realtime module: `/platform/v1/realtime/*`."""

from datetime import datetime
from typing import Annotated, Any, Literal

import jwt
from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from resana_core import audit
from resana_core.deps import Authed, Caller, Db, IdemHeader, OrgHeader, Rt, idempotent, org_scope
from resana_core.errors import ProblemError, invalid, not_found
from resana_core.realtime import service
from resana_core.realtime.livekit import WebhookRejectedError, verify_webhook
from resana_core.realtime.models import RealtimeParticipant, RealtimeSession, RealtimeTranscript

router = APIRouter(prefix="/platform/v1/realtime", tags=["realtime"])

READ_SCOPES = frozenset({"core.realtime:read", "core.realtime:write"})
WRITE_SCOPES = frozenset({"core.realtime:write"})
AGENT_SCOPE = "core.realtime:agent"


# ------------------------------------------------------------------ schemas


class ConsentGrantsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recording: str | None = Field(default=None, description="id of a live Core grant")
    ai_processing: str | None = Field(default=None, description="id of a live Core grant")


class ParticipantIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["candidate", "host", "interviewer", "observer"]
    display_name: str = Field(min_length=1, max_length=120)
    user_id: str | None = Field(default=None, max_length=40)
    contact: str | None = Field(
        default=None,
        max_length=320,
        description="email or mobile; only its keyed hash is kept, to bind consent grants",
    )
    external_ref: str | None = Field(default=None, max_length=200)
    consent_grants: ConsentGrantsIn | None = None

    def spec(self) -> service.ParticipantSpec:
        grants = self.consent_grants.model_dump(exclude_none=True) if self.consent_grants else {}
        return service.ParticipantSpec(
            role=self.role,
            display_name=self.display_name,
            user_id=self.user_id,
            contact=self.contact,
            external_ref=self.external_ref,
            consent_grants=grants,
        )


class DisplayIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=120)
    org_name: str | None = Field(default=None, max_length=120)


class SessionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["voice_screening", "interview", "call"]
    subject_ref: str = Field(
        min_length=1,
        max_length=200,
        description="the product's reference, e.g. fori:application:app_123",
    )
    title: str | None = Field(default=None, max_length=200)
    locale: Literal["fa", "en"] = "fa"
    participants: list[ParticipantIn] = Field(min_length=1, max_length=20)
    script: dict[str, Any] | None = None
    display: DisplayIn | None = None
    recording: Literal["off", "audio", "audio_video"] = "off"
    ai_notes: bool = False
    max_duration_seconds: int | None = Field(default=None, ge=1)
    expires_at: datetime | None = None


class TokenIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    participant_id: str | None = None
    participant: ParticipantIn | None = None
    delivery: Literal["token", "link"] = "token"
    expires_in_minutes: int | None = Field(default=None, ge=5)
    join_url_template: str | None = Field(default=None, max_length=500)


class EndIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: Literal["ended_by_host", "cancelled", "completed"] | None = None


class JoinPreviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=16, max_length=80)


class JoinIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=16, max_length=80)
    consents: dict[Literal["recording", "ai_processing"], bool] = Field(default_factory=dict)
    display_name: str | None = Field(default=None, max_length=120)


class SegmentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    speaker: Literal["agent", "candidate", "participant", "host", "interviewer"]
    participant_id: str | None = Field(default=None, max_length=40)
    text: str = Field(max_length=8000)
    start_ms: int | None = Field(default=None, ge=0)
    end_ms: int | None = Field(default=None, ge=0)
    question_id: str | None = Field(default=None, max_length=64)
    interrupted: bool = False


class ReportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome: Literal[
        "completed", "no_response", "dropped", "time_limit", "no_show", "ended_by_host", "error"
    ]
    language: Literal["fa", "en"]
    segments: list[SegmentIn] = Field(max_length=5000)
    summary: dict[str, Any] = Field(default_factory=dict)
    summary_generated_by: Literal["llm", "rules"]
    agent: dict[str, Any] = Field(default_factory=dict)


# ------------------------------------------------------------------ helpers


def _actor(who: Caller, *, write: bool) -> service.Actor:
    allowed = WRITE_SCOPES if write else READ_SCOPES
    if not who.scopes & allowed:
        raise ProblemError(
            403, "insufficient_scope", f"this needs one of the scopes {sorted(allowed)}"
        )
    if who.kind == "service":
        if not who.product:
            raise ProblemError(403, "forbidden", "realtime sessions belong to a product")
        if AGENT_SCOPE in who.scopes:
            raise ProblemError(403, "forbidden", "agent tokens only post reports")
        return service.Actor("service", who.sub, who.product, None)
    return service.Actor(who.kind, who.sub, who.product, who.user.id if who.user else None)


async def _scoped(
    session: Db, who: Caller, org: str | None, session_id: str, *, write: bool, lock: bool = False
) -> tuple[service.Actor, RealtimeSession, RealtimeParticipant | None]:
    actor = _actor(who, write=write)
    org_id = await org_scope(session, who, org)
    s = await service.load_session(session, session_id, lock=lock)
    if actor.kind == "service":
        service.authorize(s, actor, org_id)
        return actor, s, None
    me = await service.authorize_user(session, s, actor, org_id)
    return actor, s, me


async def _view(session: Db, rt: Rt, s: RealtimeSession) -> dict[str, Any]:
    return service.session_view(
        s, await service.participants_of(session, s.id), rt.settings.realtime
    )


# ------------------------------------------------------------------ sessions


@router.post("/sessions", status_code=201)
async def create_session(
    request: Request,
    body: SessionIn,
    who: Authed,
    session: Db,
    rt: Rt,
    org: OrgHeader,
    key: IdemHeader,
) -> JSONResponse:
    """Create a voice screening, an interview room or a call for a product's subject."""
    actor = _actor(who, write=True)
    if actor.kind != "service":
        raise ProblemError(403, "forbidden", "products create realtime sessions")
    org_id = await org_scope(session, who, org)

    async def compute() -> dict[str, Any]:
        s, participants = await service.create_session(
            session,
            rt,
            actor=actor,
            org_id=org_id,
            product=actor.product or "",
            kind=body.kind,
            subject_ref=body.subject_ref,
            title=body.title,
            locale=body.locale,
            participants=[p.spec() for p in body.participants],
            script=body.script,
            display=body.display.model_dump(exclude_none=True) if body.display else {},
            recording=body.recording,
            ai_notes=body.ai_notes,
            max_duration_seconds=body.max_duration_seconds,
            expires_at=body.expires_at,
        )
        return service.session_view(s, participants, rt.settings.realtime)

    return await idempotent(
        session,
        request=request,
        who=who,
        scope=f"realtime:{actor.product}:{org_id}",
        key=key,
        status_code=201,
        compute=compute,
    )


@router.get("/sessions")
async def list_sessions(
    who: Authed,
    session: Db,
    rt: Rt,
    org: OrgHeader,
    subject_ref: str | None = None,
    status: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
) -> dict[str, Any]:
    actor = _actor(who, write=False)
    if actor.kind != "service":
        raise ProblemError(403, "forbidden", "products list realtime sessions")
    org_id = await org_scope(session, who, org)
    query = (
        select(RealtimeSession)
        .where(RealtimeSession.org_id == org_id, RealtimeSession.product == actor.product)
        .order_by(RealtimeSession.created_at.desc())
        .limit(limit)
    )
    if subject_ref:
        query = query.where(RealtimeSession.subject_ref == subject_ref)
    if status:
        query = query.where(RealtimeSession.status == status)
    rows = (await session.scalars(query)).all()
    return {"items": [await _view(session, rt, s) for s in rows]}


@router.get("/sessions/{session_id}")
async def get_session(
    session_id: str, who: Authed, session: Db, rt: Rt, org: OrgHeader
) -> dict[str, Any]:
    _, s, _ = await _scoped(session, who, org, session_id, write=False)
    return await _view(session, rt, s)


@router.post("/sessions/{session_id}/tokens", status_code=201)
async def issue_token(
    session_id: str, body: TokenIn, who: Authed, session: Db, rt: Rt, org: OrgHeader
) -> dict[str, Any]:
    """A LiveKit token for a participant, or a short-lived join link for someone without an
    account (only its hash is stored)."""
    actor, s, me = await _scoped(session, who, org, session_id, write=True, lock=True)
    if (body.participant_id is None) == (body.participant is None):
        raise invalid("name either participant_id or a new participant", field="participant_id")
    if me is not None:
        if body.participant is not None or body.participant_id != me.id or body.delivery != "token":
            raise ProblemError(403, "forbidden", "a person can only get their own token")
        participant = me
    elif body.participant is not None:
        if s.kind == "voice_screening":
            raise invalid("a voice screening has exactly one candidate", field="participant")
        participant = await service.add_participant(session, s, body.participant.spec())
        await audit.record(
            session,
            org_id=s.org_id,
            product=s.product,
            actor=actor.as_dict(),
            action="realtime.participant.added",
            subject=s.id,
            meta={"participant_id": participant.id, "role": participant.role},
        )
    else:
        found = await session.get(RealtimeParticipant, body.participant_id)
        if found is None or found.session_id != s.id:
            raise not_found("participant")
        participant = found
    if body.delivery == "link":
        return await service.issue_link(
            session,
            rt,
            s,
            participant,
            actor=actor,
            ttl_minutes=body.expires_in_minutes,
            url_template=body.join_url_template,
        )
    return await service.issue_token(session, rt, s, participant, actor=actor)


@router.post("/sessions/{session_id}/end")
async def end_session(
    session_id: str, who: Authed, session: Db, rt: Rt, org: OrgHeader, body: EndIn | None = None
) -> dict[str, Any]:
    actor, s, me = await _scoped(session, who, org, session_id, write=True, lock=True)
    if me is not None and me.role not in ("host", "interviewer"):
        raise ProblemError(403, "forbidden", "only a host can end the session")
    room_closed = await service.end_session(
        session, rt, s, actor=actor, reason=body.reason if body else None
    )
    return {**await _view(session, rt, s), "room_closed": room_closed}


@router.get("/sessions/{session_id}/transcript")
async def get_transcript(
    session_id: str, who: Authed, session: Db, rt: Rt, org: OrgHeader
) -> dict[str, Any]:
    """Transcript and the agent's summary with quoted evidence. Reads are audited."""
    actor, s, _ = await _scoped(session, who, org, session_id, write=False)
    if actor.kind != "service":
        raise ProblemError(403, "forbidden", "transcripts are read by the product")
    transcript = await session.get(RealtimeTranscript, s.id)
    await audit.record(
        session,
        org_id=s.org_id,
        product=s.product,
        actor=actor.as_dict(),
        action="realtime.transcript.read",
        subject=s.id,
    )
    return service.transcript_view(s, transcript)


@router.post("/sessions/{session_id}/agent-report", status_code=202)
async def agent_report(
    session_id: str,
    body: ReportIn,
    request: Request,
    session: Db,
    rt: Rt,
    key: IdemHeader,
) -> JSONResponse:
    """The voice agent's transcript and summary, with the session-bound token Core gave it."""
    header = request.headers.get("authorization", "")
    try:
        claims = await rt.keys.verify(header[7:].strip(), audience="resana")
    except jwt.PyJWTError as exc:
        raise ProblemError(401, "invalid_token", "the agent token is invalid or expired") from exc
    scopes = set(str(claims.get("scope") or "").split())
    if claims.get("realtime_session") != session_id or AGENT_SCOPE not in scopes:
        raise ProblemError(403, "forbidden", "this token cannot report on this session")
    s = await service.load_session(session, session_id, lock=True)

    async def compute() -> dict[str, Any]:
        t = await service.accept_report(
            session,
            rt,
            s,
            outcome=body.outcome,
            language=body.language,
            segments=[seg.model_dump(exclude_none=True) for seg in body.segments],
            summary=body.summary,
            generated_by=body.summary_generated_by,
            agent=body.agent,
        )
        return {"session_id": s.id, "transcript": "ready", "note": t.note}

    return await idempotent(
        session,
        request=request,
        who=Caller(
            kind="service",
            sub=str(claims["sub"]),
            client_id="realtime",
            product=s.product,
            scopes=frozenset(scopes),
            claims=claims,
        ),
        scope=f"realtime-report:{session_id}",
        key=key,
        status_code=202,
        compute=compute,
    )


# ------------------------------------------------------------------ join links (public)


async def _limit(rt: Rt, request: Request, code: str) -> None:
    # uvicorn resolves X-Forwarded-For from trusted proxies into request.client
    ip = request.client.host if request.client else "unknown"
    cfg = rt.settings.realtime
    for bucket, limit in (
        (f"rtjoin:ip:{ip}", cfg.join_attempts_per_ip),
        (f"rtjoin:code:{code[:12]}", cfg.join_attempts_per_code),
    ):
        allowed, retry = await rt.limiter.hit(
            bucket, limit=limit, window_seconds=cfg.join_attempts_window_seconds
        )
        if not allowed:
            raise ProblemError(429, "rate_limited", "too many attempts", retry_after=retry)


@router.post("/join/preview")
async def preview_join(
    body: JoinPreviewIn, request: Request, session: Db, rt: Rt
) -> dict[str, Any]:
    """What a join page shows before connecting: the session, the consents to ask for and
    their texts. No account needed; the code is the credential."""
    await _limit(rt, request, body.code)
    return await service.preview_link(session, rt, body.code)


@router.post("/join")
async def join(body: JoinIn, request: Request, session: Db, rt: Rt) -> dict[str, Any]:
    """Record the person's consent answers and return a LiveKit token for the room."""
    await _limit(rt, request, body.code)
    return await service.redeem_link(
        session,
        rt,
        body.code,
        consents={str(k): v for k, v in body.consents.items()},
        display_name=body.display_name,
    )


# ------------------------------------------------------------------ LiveKit webhooks


@router.post("/livekit/webhook")
async def livekit_webhook(
    request: Request,
    rt: Rt,
    authorization: Annotated[str, Header()] = "",
) -> dict[str, str]:
    body = await request.body()
    try:
        event = verify_webhook(rt.settings.realtime, body, authorization)
    except WebhookRejectedError as exc:
        raise ProblemError(401, "invalid_signature", str(exc)) from exc
    handled = await service.handle_webhook(rt, event)
    return {"status": "ok", "handled": handled}
