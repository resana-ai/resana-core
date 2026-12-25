"""One job application, approved or rejected with a button in the person's own chat. Jooya is a
small server here that checks Core's token as Jooya does; the messengers are the stand-in."""

import asyncio
import json
import secrets
from collections.abc import AsyncIterator
from typing import Any

import jwt
import pytest
from harness import Core, Person, StandIn, link_chat, sign_up
from sqlalchemy import select

from resana_core.kit.events import CloudEvent
from resana_core.models import AuditEvent, ChatAction, Notification, User
from resana_core.services import chat_approvals, comms, person_chats
from resana_core.workers import events

pytestmark = pytest.mark.integration


class Jooya:
    """The two addresses Core calls. ``version`` is what the application says now."""

    def __init__(self, core: Core) -> None:
        self.core = core
        self.version = "v1"
        self.owner = ""
        self.documents = [{"en": "Résumé: Product designer, version 3"}, {"en": "Letter"}]
        self.choices = ["approve", "reject"]
        self.decided: list[dict[str, Any]] = []
        self.used: set[str] = set()
        self.tokens: list[str] = []
        self.down = False

    async def answer(self, method: str, path: str, token: str) -> tuple[int, dict[str, Any]]:
        if self.down:
            return 503, {}
        claims = await self.core.rt.keys.verify(token, audience="jooya")
        self.tokens.append(token)
        approval = path.split("/")[-2]
        if method == "GET":
            assert claims["token_type"] == "exchanged"
            assert claims["scope"] == "jooya.approvals:read"
            if claims["sub"] != self.owner:
                return 404, {"type": "https://jooya/not-found"}
            return 200, {
                "approval_id": approval, "status": "pending", "confirm": self.version,
                "line": {"en": "Send your application to Nik Co", "fa": "ارسال درخواست به نیک"},
                "company_name": "Nik Co", "job_title": "Product designer",
                "text": "THE WHOLE LETTER, 0912 345 6789", "documents": self.documents,
                "chat_choices": self.choices, "review_url": "http://localhost:3340/approvals/" + approval,
            }  # fmt: skip
        assert claims["token_type"] == "chat_decision"
        assert claims["exp"] - claims["iat"] <= 120
        assert not {"scope", "act", "org_id"} & set(claims)
        assert claims["approval_id"] == approval
        if claims["jti"] in self.used:
            return 409, {"type": "https://jooya/button-used"}
        self.used.add(claims["jti"])
        if claims["version"] != self.version:
            return 409, {"type": "https://jooya/text-changed"}
        self.decided.append(claims)
        return 200, {"status": "submitted" if claims["decision"] == "approved" else "cancelled"}

    async def serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = (await reader.readuntil(b"\r\n\r\n")).decode()
        method, path, _ = head.split("\r\n")[0].split()
        token = head.lower().index("authorization: bearer ") + len("authorization: bearer ")
        status, body = await self.answer(method, path, head[token:].split("\r\n")[0])
        data = json.dumps(body).encode()
        writer.write(
            f"HTTP/1.1 {status} X\r\nContent-Length: {len(data)}\r\nConnection: close\r\n\r\n".encode()
            + data
        )
        await writer.drain()
        writer.close()


@pytest.fixture
async def jooya(core: Core, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Jooya]:
    monkeypatch.setattr(core.rt.settings, "quiet_hours", None)
    stub = Jooya(core)
    server = await asyncio.start_server(stub.serve, "127.0.0.1", 0)
    registry = await core.rt.registry()
    monkeypatch.setattr(
        registry.products["jooya"],
        "api_url",
        f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}",
    )
    monkeypatch.setattr(core.rt, "_registry_loaded", float("inf"))  # keep this copy for the test
    async with server:
        yield stub


async def _settle(core: Core) -> None:
    for _ in range(6):
        if not await comms.dispatch_due(core.rt):
            return


async def _waits(core: Core, person: Person) -> str:
    approval = secrets.token_hex(16)
    data = {"application_id": "a", "user_id": person.user_id, "requires_approval": True,
            "approval_id": approval, "channel": "resana_apply", "job_ref": {}}  # fmt: skip
    event = CloudEvent(
        source="jooya/api", type=chat_approvals.WAITS, subject="application/a", data=data
    )
    await events.handle(core.rt, "jooya.application", event)
    await events.handle(core.rt, "jooya.application", event)  # the bus may repeat it
    await _settle(core)
    return approval


async def _press(
    core: Core, bots: StandIn, chat: int, data: str, sender: int | None = None
) -> None:
    await bots.post("telegram", {"callback_query": {
        "id": secrets.token_hex(6), "data": data,
        "from": {"id": sender or chat, "is_bot": False, "first_name": "Sara"},
        "message": {"message_id": 1, "chat": {"id": chat, "type": "private"}},
    }})  # fmt: skip
    await person_chats.poll(core.rt)
    await _settle(core)


async def _last(bots: StandIn, chat: int) -> tuple[str, dict[str, str]]:
    message = (await bots.sent("telegram", chat))[-1]
    rows = (message.get("reply_markup") or {}).get("inline_keyboard") or []
    return message["text"], {b["text"]: b["callback_data"] for row in rows for b in row}


async def _person(core: Core, bots: StandIn, jooya: Jooya, chat: int) -> Person:
    person = await sign_up(core, f"Applicant {chat}")
    await link_chat(core, bots, person, "telegram", chat)
    jooya.owner = person.user_id
    return person


async def _audited(core: Core, person: Person, action: str) -> list[dict[str, Any]]:
    async with core.rt.sessionmaker() as session:
        rows = await session.scalars(
            select(AuditEvent).where(AuditEvent.action == action).order_by(AuditEvent.id)
        )
        return [r.meta for r in rows if r.actor.get("id") == person.user_id]


async def test_approve_sends_the_version_that_was_shown_once(
    core: Core, bots: StandIn, jooya: Jooya
) -> None:
    person = await _person(core, bots, jooya, 801)
    approval = await _waits(core, person)
    sent = await bots.sent("telegram", 801)
    text, buttons = await _last(bots, 801)
    assert sum("Nik Co" in m["text"] for m in sent) == 1  # the repeated event told them once
    for shown in ("Nik Co", "Product designer", "version 3", "Letter", "/open"):
        assert shown in text
    assert "WHOLE LETTER" not in text
    assert "0912" not in text
    assert set(buttons) == {"Approve", "Reject"}

    await _press(core, bots, 801, buttons["Approve"])
    assert jooya.decided == []  # asked once more first
    question, sure = await _last(bots, 801)
    assert "Nik Co" in question
    await _press(core, bots, 801, sure["Yes, send it"])
    [claims] = jooya.decided
    assert (claims["sub"], claims["approval_id"]) == (person.user_id, approval)
    assert (claims["version"], claims["decision"], claims["via"]) == ("v1", "approved", "telegram")
    assert "was sent" in (await _last(bots, 801))[0]

    for old in (buttons["Approve"], buttons["Reject"], sure["Yes, send it"], sure["Not now"]):
        await _press(core, bots, 801, old)
        assert "no longer works" in (await _last(bots, 801))[0]
    assert len(jooya.decided) == 1
    assert [m["outcome"] for m in await _audited(core, person, "chat.application_approved")] == [
        "submitted"
    ]
    pressed = [m["outcome"] for m in await _audited(core, person, "chat.button_pressed")]
    assert pressed == ["taken", "taken", *["button_gone"] * 4]
    async with core.rt.sessionmaker() as session:
        notes = list(await session.scalars(
            select(Notification.title).where(Notification.user_id == person.user_id)
        ))  # fmt: skip
    assert any("was sent" in n for n in notes)


async def test_reject_and_a_changed_application(core: Core, bots: StandIn, jooya: Jooya) -> None:
    person = await _person(core, bots, jooya, 802)
    await _waits(core, person)
    await _press(core, bots, 802, (await _last(bots, 802))[1]["Reject"])
    assert [c["decision"] for c in jooya.decided] == ["rejected"]
    assert "Nothing will be sent" in (await _last(bots, 802))[0]

    await _waits(core, person)
    await _press(core, bots, 802, (await _last(bots, 802))[1]["Approve"])
    jooya.version = "v2"  # the letter changed after it was shown
    await _press(core, bots, 802, (await _last(bots, 802))[1]["Yes, send it"])
    assert len(jooya.decided) == 1
    assert "has changed" in (await _last(bots, 802))[0]
    assert (await _audited(core, person, "chat.application_approved"))[-1][
        "outcome"
    ] == "refused:text-changed"


async def test_only_the_persons_own_linked_chat_can_press(
    core: Core, bots: StandIn, jooya: Jooya
) -> None:
    other = await _person(core, bots, jooya, 804)
    person = await _person(core, bots, jooya, 803)
    await _waits(core, person)
    approve = (await _last(bots, 803))[1]["Reject"]
    await _press(core, bots, 804, approve)  # forwarded to somebody else's linked chat
    assert (await _audited(core, other, "chat.button_pressed"))[-1]["outcome"] == "button_gone"
    await _press(core, bots, 805, approve)  # a chat nobody linked
    await _press(core, bots, 803, approve, sender=804)  # another account inside this chat
    assert jooya.decided == []

    await bots.says("telegram", 803, "/stop")  # unlinked: the old buttons are dead
    await person_chats.poll(core.rt)
    await _press(core, bots, 803, approve)
    assert jooya.decided == []
    await link_chat(core, bots, other, "telegram", 803)  # the chat now speaks for another account
    await _press(core, bots, 803, approve)
    assert jooya.decided == []


async def test_a_removed_account_and_an_old_button_do_nothing(
    core: Core, bots: StandIn, jooya: Jooya
) -> None:
    person = await _person(core, bots, jooya, 806)
    await _waits(core, person)
    first = (await _last(bots, 806))[1]["Reject"]
    await _waits(core, person)
    second = (await _last(bots, 806))[1]["Reject"]
    async with core.rt.sessionmaker() as session, session.begin():
        row = await session.get_one(ChatAction, first.removeprefix("r:"))
        row.expires_at = row.created_at
    await _press(core, bots, 806, first)
    async with core.rt.sessionmaker() as session, session.begin():
        user = await session.get_one(User, person.user_id)
        user.disabled_at = user.created_at
    await _press(core, bots, 806, second)
    assert jooya.decided == []


async def test_what_was_not_named_is_not_approved_and_silence_is_said(
    core: Core, bots: StandIn, jooya: Jooya
) -> None:
    person = await _person(core, bots, jooya, 807)
    jooya.documents = []
    await _waits(core, person)
    _, buttons = await _last(bots, 807)
    assert set(buttons) == {"Reject"}
    jooya.down = True
    await _press(core, bots, 807, buttons["Reject"])
    assert "did not answer" in (await _last(bots, 807))[0]
    await _waits(core, person)  # Jooya is down: the notice comes without buttons
    text, buttons = await _last(bots, 807)
    assert "waits for your approval" in text
    assert buttons == {}


async def test_the_press_token_opens_nothing_else(core: Core, bots: StandIn, jooya: Jooya) -> None:
    person = await _person(core, bots, jooya, 808)
    await _waits(core, person)
    await _press(core, bots, 808, (await _last(bots, 808))[1]["Reject"])
    token = jooya.tokens[-1]
    assert jwt.decode(token, options={"verify_signature": False})["token_type"] == "chat_decision"
    bearer = {"Authorization": f"Bearer {token}"}
    assert (await core.http.get("/oauth/userinfo", headers=bearer)).status_code == 401
    assert (await core.http.get("/platform/v1/me", headers=bearer)).status_code == 401
    assert (await core.http.post("/mcp", headers=bearer, json={})).status_code == 401
    exchanged = await core.http.post(
        "/oauth/token",
        data={
            "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
            "subject_token": token,
            "audience": "jooya",
        },
        auth=("testprod-api", "dev-secret"),
    )
    assert exchanged.status_code == 400, exchanged.text
