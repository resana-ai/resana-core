"""Core's realtime Platform API end to end against real Postgres, Mailpit and livekit-server:
products create sessions, people join through links and LiveKit, LiveKit's signed webhooks drive
the session, the agent's session-bound token posts the report, and the reaper closes rooms."""

import asyncio
import json
import secrets
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import asyncpg
import httpx
import pytest
from livekit import api as lk
from livekit import rtc

from resana_core.realtime.config import RealtimeSettings

from .conftest import Core, LiveKit, Mailpit

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

SCRIPT = {
    "intro": "This short call covers two questions about the warehouse job.",
    "questions": [
        {"id": "shift", "text": "Can you work night shifts?", "type": "yes_no"},
        {"id": "years", "text": "How many years have you driven a forklift?", "type": "number"},
    ],
}


@dataclass(frozen=True, slots=True)
class Tenant:
    org_id: str
    token: str


def _signed_up_org(core: Core, mailpit: Mailpit, org_name: str) -> str:
    """Sign a person up through Core's web pages (code by e-mail) and create an organisation."""
    email = f"owner-{secrets.token_hex(4)}@example.test"
    with httpx.Client(base_url=core.url, timeout=20, follow_redirects=False) as web:
        web.get("/signup")
        csrf = web.cookies["resana_csrf"]
        page = web.post(
            "/signup",
            data={
                "name": "Realtime Owner",
                "email": email,
                "password": secrets.token_urlsafe(16),
                "csrf": csrf,
                "accept": "yes",
            },
        )
        assert page.status_code == 200, page.text[:500]
        code = mailpit.code_for(email)
        verified = web.post(
            "/signin/code/verify",
            data={"email": email, "code": code, "csrf": csrf, "purpose": "verify"},
        )
        assert verified.status_code in (302, 303), verified.text[:500]
        created = web.post("/orgs/new", data={"name": org_name, "csrf": csrf})
        assert created.status_code in (302, 303), created.text[:500]
        location = created.headers["location"]
        org_id = location.split("/orgs/", 1)[1].split("?", 1)[0].split("/", 1)[0]
        for product in ("fori", "kadr"):
            installed = web.post(
                f"/orgs/{org_id}/products/{product}",
                data={"csrf": web.cookies["resana_csrf"], "action": "install"},
            )
            assert installed.is_redirect, installed.text[:240]
    return org_id


def _service_token(core: Core, client_id: str, secret: str) -> str:
    response = httpx.post(
        f"{core.url}/oauth/token",
        data={"grant_type": "client_credentials", "client_id": client_id, "client_secret": secret},
        timeout=20,
    )
    assert response.status_code == 200, response.text
    return str(response.json()["access_token"])


@pytest.fixture(scope="session")
def tenant(core: Core, mailpit: Mailpit) -> Tenant:
    org_id = _signed_up_org(core, mailpit, "Warehouse Co")
    return Tenant(org_id, _service_token(core, core.client_id, core.client_secret))


@pytest.fixture
async def http(core: Core) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(base_url=core.url, timeout=30) as client:
        yield client


@pytest.fixture
async def livekit_api(livekit: LiveKit) -> AsyncIterator[lk.LiveKitAPI]:
    client = lk.LiveKitAPI(livekit.http_url, livekit.api_key, livekit.api_secret)
    try:
        yield client
    finally:
        await client.aclose()


def _h(tenant: Tenant, **extra: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {tenant.token}",
        "X-Resana-Org": tenant.org_id,
        "Idempotency-Key": secrets.token_hex(12),
        **extra,
    }


async def _eventually[T](
    probe: Callable[[], Awaitable[T]], check: Callable[[T], bool], *, within: float = 20
) -> T:
    deadline = time.monotonic() + within
    value = await probe()
    while not check(value):
        if time.monotonic() > deadline:
            raise AssertionError(f"condition not met in {within}s; last value: {value!r}")
        await asyncio.sleep(0.4)
        value = await probe()
    return value


async def _events(core: Core, session_id: str) -> list[str]:
    dsn = core.database_url.replace("postgresql+asyncpg://", "postgresql://")
    conn = await asyncpg.connect(dsn)
    try:
        rows = await conn.fetch(
            "SELECT payload->>'type' AS type FROM platform.outbox WHERE key = $1 ORDER BY id",
            session_id,
        )
    finally:
        await conn.close()
    return [r["type"] for r in rows]


async def _usage(core: Core, org_id: str, unit: str) -> int:
    dsn = core.database_url.replace("postgresql+asyncpg://", "postgresql://")
    conn = await asyncpg.connect(dsn)
    try:
        value = await conn.fetchval(
            "SELECT COALESCE(SUM(quantity), 0) FROM platform.usage_records "
            "WHERE org_id = $1 AND unit = $2",
            org_id,
            unit,
        )
    finally:
        await conn.close()
    return int(value)


async def _voice_dispatches(livekit_api: lk.LiveKitAPI, room: str) -> list[lk.AgentDispatch]:
    """Explicit dispatches of the voice agent (LiveKit also lists its implicit default one)."""
    agent = RealtimeSettings().agent_name
    return [
        d for d in await livekit_api.agent_dispatch.list_dispatch(room) if d.agent_name == agent
    ]


async def _connect(url: str, token: str) -> rtc.Room:
    room = rtc.Room()
    await room.connect(url, token)
    return room


async def _publish_microphone(room: rtc.Room) -> rtc.AudioSource:
    source = rtc.AudioSource(48000, 1)
    track = rtc.LocalAudioTrack.create_audio_track("microphone", source)
    await room.local_participant.publish_track(
        track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
    )
    return source


async def test_voice_screening_from_link_to_transcript(
    core: Core, tenant: Tenant, http: httpx.AsyncClient, livekit_api: lk.LiveKitAPI
) -> None:
    key = secrets.token_hex(8)
    body = {
        "kind": "voice_screening",
        "subject_ref": f"fori:application:{secrets.token_hex(4)}",
        "locale": "en",
        "participants": [
            {"role": "candidate", "display_name": "Sara", "contact": "sara@example.test"}
        ],
        "script": SCRIPT,
        "display": {"title": "Forklift driver"},
    }
    created = await http.post(
        "/platform/v1/realtime/sessions", json=body, headers=_h(tenant, **{"Idempotency-Key": key})
    )
    assert created.status_code == 201, created.text
    s = created.json()
    replay = await http.post(
        "/platform/v1/realtime/sessions", json=body, headers=_h(tenant, **{"Idempotency-Key": key})
    )
    assert replay.json()["id"] == s["id"]
    assert replay.headers["Idempotent-Replayed"] == "true"
    assert s["status"] == "created"
    assert s["agent"] == {"mode": "screening", "status": "none"}
    candidate = s["participants"][0]

    # no AI consent yet: no token
    refused = await http.post(
        f"/platform/v1/realtime/sessions/{s['id']}/tokens",
        json={"participant_id": candidate["id"]},
        headers=_h(tenant),
    )
    assert refused.status_code == 409
    assert refused.json()["code"] == "CORE_CONSENT_REQUIRED"

    link = await http.post(
        f"/platform/v1/realtime/sessions/{s['id']}/tokens",
        json={"participant_id": candidate["id"], "delivery": "link"},
        headers=_h(tenant),
    )
    assert link.status_code == 201, link.text
    code = link.json()["join_code"]
    assert link.json()["join_url"].endswith(code)

    preview = await http.post("/platform/v1/realtime/join/preview", json={"code": code})
    assert preview.status_code == 200, preview.text
    consents = preview.json()["consents"]
    assert consents["required"] == ["ai_processing"]
    assert set(consents["texts"]["ai_processing"]) == {"fa", "en"}
    assert preview.json()["session"]["ai_assistant"] is True

    declined = await http.post(
        "/platform/v1/realtime/join", json={"code": code, "consents": {"ai_processing": False}}
    )
    assert declined.status_code == 409
    assert declined.json()["code"] == "CORE_CONSENT_REQUIRED"

    joined = await http.post(
        "/platform/v1/realtime/join", json={"code": code, "consents": {"ai_processing": True}}
    )
    assert joined.status_code == 200, joined.text
    join = joined.json()

    # Core created the room and explicitly dispatched the voice agent with the script
    rooms = await livekit_api.room.list_rooms(lk.ListRoomsRequest(names=[s["livekit"]["room"]]))
    assert [r.name for r in rooms.rooms] == [s["livekit"]["room"]]
    dispatches = await _voice_dispatches(livekit_api, s["livekit"]["room"])
    assert len(dispatches) == 1
    metadata = json.loads(dispatches[0].metadata)
    assert metadata["session_id"] == s["id"]
    assert metadata["script"]["questions"][0]["id"] == "shift"
    assert metadata["locale"] == "en"
    agent_token = metadata["core_token"]

    room = await _connect(join["url"], join["token"])
    try:
        await _publish_microphone(room)
        info = await _eventually(
            lambda: livekit_api.room.list_participants(
                lk.ListParticipantsRequest(room=s["livekit"]["room"])
            ),
            lambda r: len(r.participants) == 1,
        )
        permission = info.participants[0].permission
        assert list(permission.can_publish_sources) == [lk.TrackSource.MICROPHONE]
        assert not permission.can_publish_data
        assert info.participants[0].attributes["resana.consent.ai_processing"] == "true"

        live = await _eventually(
            lambda: http.get(f"/platform/v1/realtime/sessions/{s['id']}", headers=_h(tenant)),
            lambda r: r.json()["status"] == "live" and r.json()["participants"][0]["present"],
        )
        assert live.json()["started_at"]
        # A dispatch can use chat for this room. Empty input checks authorization and
        # validation without transmitting any interview content to a model.
        agent_headers = {"Authorization": f"Bearer {agent_token}"}
        chat = "/platform/v1/ai/chat/completions"
        validated = await http.post(chat, json={}, headers=agent_headers)
        assert validated.status_code == 422, validated.text
        assert "messages" in validated.json()["detail"]
        wrong_org = await http.post(chat, json={"org_id": "foreign"}, headers=agent_headers)
        assert wrong_org.status_code == 403
        unrelated = await http.get("/platform/v1/ai/openai/v1/models", headers=agent_headers)
        assert unrelated.status_code == 403
    finally:
        await room.disconnect()

    await _eventually(
        lambda: http.get(f"/platform/v1/realtime/sessions/{s['id']}", headers=_h(tenant)),
        lambda r: not r.json()["participants"][0]["present"],
    )
    ended = await http.post(
        f"/platform/v1/realtime/sessions/{s['id']}/end",
        json={"reason": "completed"},
        headers=_h(tenant),
    )
    assert ended.status_code == 200, ended.text
    assert ended.json()["status"] == "ended"
    assert ended.json()["room_closed"] is True
    rooms = await livekit_api.room.list_rooms(lk.ListRoomsRequest(names=[s["livekit"]["room"]]))
    assert not rooms.rooms
    assert await _usage(core, tenant.org_id, "realtime_minutes") >= 1

    late = await http.post(
        f"/platform/v1/realtime/sessions/{s['id']}/tokens",
        json={"participant_id": candidate["id"]},
        headers=_h(tenant),
    )
    closed_chat = await http.post(chat, json={}, headers=agent_headers)
    assert closed_chat.status_code == 403
    assert late.status_code == 409
    assert late.json()["code"] == "CORE_SESSION_CLOSED"

    # the agent reports with the token Core put in the dispatch, never with the product's
    report = {
        "outcome": "completed",
        "language": "en",
        "segments": [
            {"speaker": "agent", "text": "Can you work night shifts?", "question_id": "shift"},
            {"speaker": "candidate", "text": "Yes, I can work nights.", "question_id": "shift"},
            {"speaker": "agent", "text": "How many years have you driven a forklift?"},
            {"speaker": "candidate", "text": "About four years.", "question_id": "years"},
        ],
        "summary": {
            "answers": [
                {
                    "question_id": "shift",
                    "status": "answered",
                    "answer": "yes",
                    "evidence": ["I can work nights", "I love night shifts"],
                },
                {
                    "question_id": "years",
                    "status": "answered",
                    "answer": 4,
                    "evidence": ["About four years"],
                },
            ],
            "recommendation": "hire",
        },
        "summary_generated_by": "llm",
        "agent": {"worker": "integration"},
    }
    url = f"/platform/v1/realtime/sessions/{s['id']}/agent-report"
    report_key = secrets.token_hex(8)

    def as_(token: str, idem: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}", "Idempotency-Key": idem}

    wrong = await http.post(url, json=report, headers=as_(tenant.token, report_key))
    assert wrong.status_code == 403, wrong.text
    accepted = await http.post(url, json=report, headers=as_(agent_token, report_key))
    assert accepted.status_code == 202, accepted.text
    retried = await http.post(url, json=report, headers=as_(agent_token, report_key))
    assert retried.status_code == 202
    assert retried.headers["Idempotent-Replayed"] == "true"
    second = await http.post(url, json=report, headers=as_(agent_token, secrets.token_hex(8)))
    assert second.status_code == 409

    transcript = await http.get(
        f"/platform/v1/realtime/sessions/{s['id']}/transcript", headers=_h(tenant)
    )
    assert transcript.status_code == 200, transcript.text
    t = transcript.json()
    assert t["status"] == "ready"
    assert "recommendation" not in t["summary"]
    assert t["summary"]["answers"][0]["evidence"] == ["I can work nights"]
    assert len(t["segments"]) == 4

    events = await _events(core, s["id"])
    assert events.index("core.realtime.session_started") < events.index(
        "core.realtime.session_ended"
    )
    assert "core.realtime.transcript_ready" in events

    # the agent's token is bound to this session and cannot act as the product
    other = await http.get("/platform/v1/realtime/sessions", headers=_h(tenant))
    assert other.status_code == 200
    as_agent = await http.get(
        "/platform/v1/realtime/sessions",
        headers={"Authorization": f"Bearer {agent_token}", "X-Resana-Org": tenant.org_id},
    )
    assert as_agent.status_code == 403


async def test_interview_staff_and_candidate_with_least_privilege(
    core: Core, tenant: Tenant, http: httpx.AsyncClient, livekit_api: lk.LiveKitAPI
) -> None:
    created = await http.post(
        "/platform/v1/realtime/sessions",
        json={
            "kind": "interview",
            "subject_ref": f"kadr:interview:{secrets.token_hex(4)}",
            "locale": "fa",
            "participants": [
                {"role": "interviewer", "display_name": "Reza"},
                {"role": "observer", "display_name": "Mina"},
                {"role": "candidate", "display_name": "Sara"},
            ],
        },
        headers=_h(tenant),
    )
    assert created.status_code == 201, created.text
    s = created.json()
    assert s["agent"]["mode"] == "none"
    by_role = {p["role"]: p for p in s["participants"]}

    tokens = {}
    for role in ("interviewer", "observer"):
        issued = await http.post(
            f"/platform/v1/realtime/sessions/{s['id']}/tokens",
            json={"participant_id": by_role[role]["id"]},
            headers=_h(tenant),
        )
        assert issued.status_code == 201, issued.text
        tokens[role] = issued.json()
    link = await http.post(
        f"/platform/v1/realtime/sessions/{s['id']}/tokens",
        json={"participant_id": by_role["candidate"]["id"], "delivery": "link"},
        headers=_h(tenant),
    )
    preview = await http.post(
        "/platform/v1/realtime/join/preview", json={"code": link.json()["join_code"]}
    )
    assert preview.json()["consents"]["required"] == []
    joined = await http.post(
        "/platform/v1/realtime/join", json={"code": link.json()["join_code"], "consents": {}}
    )
    assert joined.status_code == 200, joined.text
    tokens["candidate"] = joined.json()
    # interviews have no AI listener: nothing is dispatched
    assert await _voice_dispatches(livekit_api, s["livekit"]["room"]) == []

    rooms = [await _connect(t["url"], t["token"]) for t in tokens.values()]
    try:
        listed = await _eventually(
            lambda: livekit_api.room.list_participants(
                lk.ListParticipantsRequest(room=s["livekit"]["room"])
            ),
            lambda r: len(r.participants) == 3,
        )
        perms = {p.attributes["resana.role"]: p.permission for p in listed.participants}
        assert not perms["observer"].can_publish
        assert perms["observer"].can_subscribe
        assert lk.TrackSource.SCREEN_SHARE in perms["interviewer"].can_publish_sources
        assert lk.TrackSource.CAMERA in perms["candidate"].can_publish_sources
        await _eventually(
            lambda: http.get(f"/platform/v1/realtime/sessions/{s['id']}", headers=_h(tenant)),
            lambda r: sum(p["present"] for p in r.json()["participants"]) == 3,
        )
    finally:
        for room in rooms:
            await room.disconnect()

    # another product sees nothing of Fori's sessions
    kadr = _service_token(core, "kadr-realtime", core.env["CORE_CLIENT_SECRET_KADR_REALTIME"])
    foreign = await http.get(
        f"/platform/v1/realtime/sessions/{s['id']}",
        headers={"Authorization": f"Bearer {kadr}", "X-Resana-Org": tenant.org_id},
    )
    assert foreign.status_code == 404


async def test_requests_that_break_the_rules_are_refused(
    tenant: Tenant, http: httpx.AsyncClient
) -> None:
    def screening(**overrides: Any) -> dict[str, Any]:
        return {
            "kind": "voice_screening",
            "subject_ref": "fori:application:rules",
            "locale": "en",
            "participants": [{"role": "candidate", "display_name": "Sara"}],
            "script": SCRIPT,
            **overrides,
        }

    url = "/platform/v1/realtime/sessions"
    sensitive = await http.post(
        url,
        json=screening(script={"questions": [{"id": "age", "text": "How old are you?"}]}),
        headers=_h(tenant),
    )
    assert sensitive.status_code == 422
    assert sensitive.json()["code"] == "CORE_SENSITIVE_QUESTION"
    two = await http.post(
        url,
        json=screening(
            participants=[
                {"role": "candidate", "display_name": "A"},
                {"role": "candidate", "display_name": "B"},
            ]
        ),
        headers=_h(tenant),
    )
    assert two.status_code == 422
    recording = await http.post(url, json=screening(recording="audio"), headers=_h(tenant))
    assert recording.status_code == 409
    assert recording.json()["code"] == "CORE_RECORDING_UNAVAILABLE"
    no_script = await http.post(url, json=screening(script=None), headers=_h(tenant))
    assert no_script.status_code == 422
    unauthenticated = await http.post(url, json=screening())
    assert unauthenticated.status_code == 401


async def test_webhooks_need_livekits_signature(http: httpx.AsyncClient, livekit: LiveKit) -> None:
    body = json.dumps({"event": "room_finished", "room": {"name": "anything"}}).encode()
    missing = await http.post("/platform/v1/realtime/livekit/webhook", content=body)
    assert missing.status_code == 401
    foreign = lk.AccessToken(livekit.api_key, secrets.token_urlsafe(32)).with_sha256("x").to_jwt()
    forged = await http.post(
        "/platform/v1/realtime/livekit/webhook",
        content=body,
        headers={"Authorization": foreign, "Content-Type": "application/webhook+json"},
    )
    assert forged.status_code == 401
    assert forged.json()["code"] == "CORE_INVALID_SIGNATURE"


async def test_rooms_closed_in_livekit_end_the_session(
    core: Core, tenant: Tenant, http: httpx.AsyncClient, livekit_api: lk.LiveKitAPI
) -> None:
    created = await http.post(
        "/platform/v1/realtime/sessions",
        json={
            "kind": "call",
            "subject_ref": "fori:call:closed",
            "participants": [{"role": "host", "display_name": "Reza"}],
        },
        headers=_h(tenant),
    )
    s = created.json()
    issued = await http.post(
        f"/platform/v1/realtime/sessions/{s['id']}/tokens",
        json={"participant_id": s["participants"][0]["id"]},
        headers=_h(tenant),
    )
    room = await _connect(issued.json()["url"], issued.json()["token"])
    try:
        await _eventually(
            lambda: http.get(f"/platform/v1/realtime/sessions/{s['id']}", headers=_h(tenant)),
            lambda r: r.json()["status"] == "live",
        )
        await livekit_api.room.delete_room(lk.DeleteRoomRequest(room=s["livekit"]["room"]))
        done = await _eventually(
            lambda: http.get(f"/platform/v1/realtime/sessions/{s['id']}", headers=_h(tenant)),
            lambda r: r.json()["status"] == "ended",
        )
        assert done.json()["end_reason"] == "room_closed"
        assert done.json()["duration_seconds"] >= 0
    finally:
        await room.disconnect()
    assert "core.realtime.session_ended" in await _events(core, s["id"])


async def test_reaper_enforces_time_limits_and_expiry(
    core: Core, tenant: Tenant, http: httpx.AsyncClient, livekit_api: lk.LiveKitAPI
) -> None:
    limited = await http.post(
        "/platform/v1/realtime/sessions",
        json={
            "kind": "call",
            "subject_ref": "fori:call:limit",
            "participants": [{"role": "host", "display_name": "Reza"}],
            "max_duration_seconds": int(core.env["CORE_REALTIME__MIN_DURATION_SECONDS"]),
        },
        headers=_h(tenant),
    )
    assert limited.status_code == 201, limited.text
    s = limited.json()
    issued = await http.post(
        f"/platform/v1/realtime/sessions/{s['id']}/tokens",
        json={"participant_id": s["participants"][0]["id"]},
        headers=_h(tenant),
    )
    room = await _connect(issued.json()["url"], issued.json()["token"])
    try:
        done = await _eventually(
            lambda: http.get(f"/platform/v1/realtime/sessions/{s['id']}", headers=_h(tenant)),
            lambda r: r.json()["status"] == "ended",
            within=40,
        )
        assert done.json()["end_reason"] == "time_limit"
        rooms = await _eventually(
            lambda: livekit_api.room.list_rooms(lk.ListRoomsRequest(names=[s["livekit"]["room"]])),
            lambda r: not r.rooms,
        )
        assert not rooms.rooms
    finally:
        await room.disconnect()

    soon = datetime.now(UTC) + timedelta(seconds=3)
    expiring = await http.post(
        "/platform/v1/realtime/sessions",
        json={
            "kind": "call",
            "subject_ref": "fori:call:expiry",
            "participants": [{"role": "host", "display_name": "Reza"}],
            "expires_at": soon.isoformat(),
        },
        headers=_h(tenant),
    )
    e = expiring.json()
    gone = await _eventually(
        lambda: http.get(f"/platform/v1/realtime/sessions/{e['id']}", headers=_h(tenant)),
        lambda r: r.json()["status"] == "expired",
        within=20,
    )
    assert gone.json()["end_reason"] == "expired"
