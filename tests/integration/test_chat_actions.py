"""Buttons, commands and questions in a linked chat, and a product's shared bot. The messengers
are the stand-in Bot API: nothing here says that the real ones were reached."""

import asyncio
import base64
import secrets
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from harness import Core, Person, StandIn, link_chat, new_org, service, sign_up
from pydantic import SecretStr
from sqlalchemy import select

from resana_core.agents import approvals
from resana_core.errors import ProblemError
from resana_core.models import AgentRun, Approval, ChatAction, Connection, Membership, SavedSearch
from resana_core.services import bot_updates, chat_actions, comms, org_agents, person_chats

pytestmark = pytest.mark.integration
V1 = "/platform/v1"


@pytest.fixture(autouse=True)
def awake(core: Core, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(core.rt.settings, "quiet_hours", None)


async def _settle(core: Core) -> None:
    for _ in range(6):
        if not await comms.dispatch_due(core.rt):
            return


async def _approval(core: Core, person: Person, action_class: str, title: str, **more: Any) -> str:
    async with core.rt.sessionmaker() as session, session.begin():
        row, _ = await approvals.create(
            session,
            core.rt.settings,
            approvals.ApprovalRequest(
                org_id=person.org_id or "", product="kadr", action="kadr.offer.send",
                title=title, tool_class=action_class, requested_by="agent:kadr", **more,
            ),
        )  # fmt: skip
        await approvals.notify_deciders(session, core.rt, row)
    await _settle(core)
    return row.id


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


def _buttons(message: dict[str, Any]) -> dict[str, str]:
    rows = (message.get("reply_markup") or {}).get("inline_keyboard") or []
    return {b["text"]: b["callback_data"] for row in rows for b in row}


async def _status(core: Core, approval_id: str) -> tuple[str, str | None]:
    async with core.rt.sessionmaker() as session:
        row = await session.get_one(Approval, approval_id)
        return row.status, row.decided_via


async def test_an_approval_is_decided_in_the_chat_and_an_outward_one_asks_twice(
    core: Core, bots: StandIn
) -> None:
    person = await sign_up(core, "Chat Decider")
    await new_org(core, person, "Chat Decider Co")
    await link_chat(core, bots, person, "telegram", 601)
    inside = await _approval(core, person, "write", "Move Sara to interview")
    shown = _buttons((await bots.sent("telegram", 601))[-1])
    assert set(shown) == {"Approve", "Reject"}
    await _press(core, bots, 601, shown["Approve"])
    assert await _status(core, inside) == ("approved", "chat:telegram")
    await _press(core, bots, 601, shown["Reject"])  # its neighbour ended with it
    assert "no longer works" in (await bots.sent("telegram", 601))[-1]["text"]
    assert (await _status(core, inside))[0] == "approved"

    outside = await _approval(core, person, "outward", "Send the offer to Sara")
    await _press(core, bots, 601, _buttons((await bots.sent("telegram", 601))[-1])["Approve"])
    assert (await _status(core, outside))[0] == "pending"
    again = (await bots.sent("telegram", 601))[-1]
    assert "Are you sure" in again["text"]
    await _press(core, bots, 601, _buttons(again)["Yes, approve"])
    assert (await _status(core, outside))[0] == "approved"


async def test_what_cannot_be_decided_unread_has_no_approve_button(
    core: Core, bots: StandIn
) -> None:
    person = await sign_up(core, "Careful Decider")
    await new_org(core, person, "Careful Co")
    await link_chat(core, bots, person, "telegram", 602)
    await _approval(core, person, "critical", "Delete the job")
    assert _buttons((await bots.sent("telegram", 602))[-1]) == {}
    await _approval(core, person, "outward", "Offer of 80,000,000 for Sara")
    assert set(_buttons((await bots.sent("telegram", 602))[-1])) == {"Reject"}
    subject = f"user:{person.user_id}"
    await _approval(core, person, "write", "A health note", subject=subject, subject_only=True)
    private = (await bots.sent("telegram", 602))[-1]
    assert _buttons(private) == {}
    assert "health" not in private["text"]


async def test_a_button_works_only_for_its_person_where_it_was_shown(
    core: Core, bots: StandIn
) -> None:
    person = await sign_up(core, "Button Owner")
    org = await new_org(core, person, "Button Co")
    other = await sign_up(core, "Button Stranger")
    await link_chat(core, bots, person, "telegram", 603)
    await link_chat(core, bots, other, "telegram", 604)
    approval = await _approval(core, person, "write", "Archive an old job")
    data = _buttons((await bots.sent("telegram", 603))[-1])["Approve"]
    await _press(core, bots, 604, data)  # another person's chat
    await _press(core, bots, 603, data, sender=604)  # a press that is not the chat's own person
    assert (await _status(core, approval))[0] == "pending"
    async with core.rt.sessionmaker() as session:
        with pytest.raises(ProblemError):  # on a page of Core, not in the chat it was made for
            await chat_actions.press(session, core.rt, data, person.user_id)
    async with core.rt.sessionmaker() as session, session.begin():
        row = await session.get_one(ChatAction, data.removeprefix(chat_actions.PREFIX))
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    await _press(core, bots, 603, data)
    assert (await _status(core, approval))[0] == "pending"

    # the right is checked when the button is pressed, not when it was made
    await _approval(core, person, "write", "Archive another job")
    data = _buttons((await bots.sent("telegram", 603))[-1])["Approve"]
    async with core.rt.sessionmaker() as session, session.begin():
        member = await session.get_one(Membership, (org, person.user_id))
        await session.delete(member)
    await _press(core, bots, 603, data)
    async with core.rt.sessionmaker() as session:
        latest = await session.scalar(
            select(Approval.status)
            .where(Approval.org_id == org)
            .order_by(Approval.created_at.desc())
        )
    assert latest == "pending"


async def test_commands_answer_with_the_persons_own_work(core: Core, bots: StandIn) -> None:
    person = await sign_up(core, "Command Reader")
    await new_org(core, person, "Command Co")
    await link_chat(core, bots, person, "telegram", 605)
    await _approval(core, person, "write", "Move Sara to interview")
    search = f"srch_{secrets.token_hex(6)}"
    async with core.rt.sessionmaker() as session, session.begin():
        session.add(SavedSearch(
            id=search, user_id=person.user_id, name="Backend in Tehran", query={"q": "backend"},
            channels=["in_app"], schedule={}, seen={}, enabled=True, last_new=3,
        ))  # fmt: skip

    async def ask(text: str) -> dict[str, Any]:
        await bots.says("telegram", 605, text)
        await person_chats.poll(core.rt)
        await _settle(core)
        return (await bots.sent("telegram", 605))[-1]

    assert "Command Co" in (await ask("/today"))["text"]
    assert "/account/applications" in (await ask("/applications"))["text"]
    assert "/account/calendar" in (await ask("/interviews"))["text"]
    assert "#chats" in (await ask("/link"))["text"]
    assert "/today" in (await ask("/nonsense"))["text"]
    jobs = await ask("/jobs")
    assert "3 new" in jobs["text"]
    await _press(core, bots, 605, _buttons(jobs)["Pause: Backend in Tehran"])
    async with core.rt.sessionmaker() as session:
        assert (await session.get_one(SavedSearch, search)).enabled is False
    await ask("/stop")
    assert "To link this chat" in (await ask("/today"))["text"]  # nothing for an unlinked chat


async def test_a_question_starts_a_run_that_only_reads_without_approval(
    core: Core, bots: StandIn
) -> None:
    person = await sign_up(core, "Question Asker")
    org = await new_org(core, person, "Question Co")
    await link_chat(core, bots, person, "telegram", 606)
    await bots.says("telegram", 606, "Who applied this week?")
    await person_chats.poll(core.rt)
    await _settle(core)
    assert "Started" in (await bots.sent("telegram", 606))[-1]["text"]
    async with core.rt.sessionmaker() as session, session.begin():
        run = await session.scalar(select(AgentRun).where(AgentRun.org_id == org))
        assert run
        assert (run.on_behalf_of, run.autonomy, run.kind) == (
            person.user_id,
            "suggest",
            "chat:telegram",
        )
        run.status, run.output = "succeeded", {"answer": "Sara, 0912 345 6789"}
        await org_agents.announce(session, core.rt, run.id)
    await _settle(core)
    last = (await bots.sent("telegram", 606))[-1]["text"]
    assert "Your answer is ready" in last
    assert "0912" not in last

    await new_org(core, person, "Second Question Co")
    await bots.says("telegram", 606, "And last week?")
    await person_chats.poll(core.rt)
    await _settle(core)
    assert set(_buttons((await bots.sent("telegram", 606))[-1])) == {
        "Question Co",
        "Second Question Co",
    }


# ---- a product's shared bot ---------------------------------------------------------------------------

Hook = Callable[[dict[str, Any]], Awaitable[int]]


@asynccontextmanager
async def hook(answer: Hook) -> AsyncIterator[str]:
    """A product's hook on this machine, which may call Core before it answers."""

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = (await reader.readuntil(b"\r\n\r\n")).decode().lower()
        size = int(head.split("content-length:")[1].split("\r\n")[0])
        status = await answer(httpx.Response(200, content=await reader.readexactly(size)).json())
        writer.write(
            f"HTTP/1.1 {status} X\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode()
        )
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    async with server:
        yield f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/hook"


PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF"


async def test_a_products_shared_bot_is_answered_from_inside_its_hook(
    core: Core, bots: StandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    token, bot = f"{secrets.randbelow(10**9)}:shared", "bot:testprod:telegram"
    monkeypatch.setattr(core.rt.settings, "bot_tokens", {
        **core.rt.settings.bot_tokens, "testprod:telegram": SecretStr(token),
    })  # fmt: skip
    owner = await sign_up(core, "Shared Bot Owner")
    org = await new_org(core, owner, "Shared Bot Co")
    without = await new_org(core, owner, "Not Installed Co", install=False)
    mine, kadr = await service(core, "testprod-api"), await service(core, "kadr", org)
    seen: list[dict[str, Any]] = []

    async def reply(path: str, who: dict[str, str], body: dict[str, Any]) -> httpx.Response:
        key = {"Idempotency-Key": secrets.token_hex(8)}
        return await core.http.post(
            f"{V1}/connectors/{bot}/{path}", headers={**who, **key}, json=body
        )

    async def answer(delivery: dict[str, Any]) -> int:
        seen.append(delivery)
        body = {"update_id": delivery["update_id"], "text": "Got it"}
        return 200 if (await reply("replies", mine, body)).status_code == 202 else 500

    made = await bots.http.post(f"{bots.base}/_file", json={
        "provider": "telegram", "token": token, "name": "cv.pdf",
        "base64": base64.b64encode(PDF).decode(),
    })  # fmt: skip
    file_id = made.json()["file_id"]
    shared = StandIn(bots.base, bots.http, token)
    async with hook(answer) as url:
        monkeypatch.setattr(
            bot_updates, "hook_url", lambda p: url if p is not None and p.id == "testprod" else None
        )
        await shared.post("telegram", {"message": {
            "message_id": 5, "chat": {"id": 701, "type": "private"},
            "from": {"id": 701, "is_bot": False, "first_name": "Sara"},
            "document": {"file_id": file_id, "file_name": "cv.pdf"},
        }})  # fmt: skip
        await bot_updates.poll(core.rt)
        for _ in range(5):
            if not await bot_updates.dispatch_due(core.rt):
                break
        await _settle(core)
        [delivery] = [d for d in seen if d.get("connection_id") == bot]
        assert delivery["org_id"] is None
        assert [m["text"] for m in await shared.sent("telegram", 701)] == ["Got it"]

        # only chats of its own bot, only its own product
        assert (await reply("replies", mine, {"chat_id": 702, "text": "hi"})).status_code == 403
        assert (await reply("replies", kadr, {"chat_id": 701, "text": "hi"})).status_code == 404

        # the file: for a company that has the product, once, never named by chance
        at = {"update_id": delivery["update_id"], "file_id": file_id}
        assert (await reply("files", mine, at)).status_code == 422
        assert (await reply("files", mine, {**at, "org_id": without})).status_code in (403, 404)
        assert (await reply("files", kadr, {**at, "org_id": org})).status_code == 404
        wrong = await reply("files", mine, {**at, "file_id": "file_other", "org_id": org})
        assert wrong.status_code == 404
        kept = await reply("files", mine, {**at, "org_id": org})
        assert kept.status_code == 201, kept.text
        assert kept.json()["content_type"] == "application/pdf"
        assert token not in kept.text
        twice = await reply("files", mine, {**at, "org_id": org})
        assert twice.json()["file_id"] == kept.json()["file_id"]

        # another bot behind the name: the chats of the old one are not its own
        monkeypatch.setattr(core.rt.settings, "bot_tokens", {
            "testprod:telegram": SecretStr(f"{secrets.randbelow(10**9)}:next"),
        })  # fmt: skip
        await bot_updates.ensure_shared(core.rt)
        assert (await reply("replies", mine, {"chat_id": 701, "text": "hi"})).status_code == 403


async def test_no_bot_is_read_for_a_product_without_a_hook_and_cores_own_is_never_handed_out(
    core: Core, bots: StandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(core.rt.settings, "bot_tokens", {
        **core.rt.settings.bot_tokens, "kadr:telegram": SecretStr("1:no-hook"),
    })  # fmt: skip
    monkeypatch.setattr(bot_updates, "hook_url", lambda _: None)
    assert await bot_updates.ensure_shared(core.rt) == 0
    async with core.rt.sessionmaker() as session:
        assert await session.get(Connection, "bot:kadr:telegram") is None
        assert await session.get(Connection, "bot:core:telegram") is None
