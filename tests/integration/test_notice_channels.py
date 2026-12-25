"""Notices in a person's own Telegram and Bale chat, by their choice. The messengers are the
stand-in Bot API: nothing here says that the real ones were reached."""

import re
import secrets
from typing import Any

import pytest
from harness import (
    Core,
    Person,
    StandIn,
    _csrf,
    link_chat,
    new_org,
    service,
    sign_up,
    workspace_auth,
)
from sqlalchemy import select

from resana_core.models import Message, Notification, NotificationPreference, PersonChat
from resana_core.services import comms, person_chats

pytestmark = pytest.mark.integration
PAGE = "/account/notifications"
V1 = "/platform/v1"


@pytest.fixture(autouse=True)
def awake(core: Core, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(core.rt.settings, "quiet_hours", None)


async def _form(person: Person, path: str, **data: Any) -> Any:
    csrf = _csrf((await person.browser.get(PAGE)).text)
    return await person.browser.post(path, data={"csrf": csrf, **data})


async def _notify(core: Core, person: Person, kind: str, title: str, **more: Any) -> None:
    async with core.rt.sessionmaker() as session, session.begin():
        await comms.notify_users(
            session, core.rt, org_id=person.org_id, product="kadr", user_ids=[person.user_id],
            kind=kind, title=title, body="A long private text", link=more.pop("link", None), **more,
        )  # fmt: skip
    for _ in range(5):
        if not await comms.dispatch_due(core.rt):
            break


async def test_a_linked_chat_gets_one_short_line_and_a_sign_inlink_chat(
    core: Core, bots: StandIn
) -> None:
    person = await sign_up(core, "Chat Reader")
    await new_org(core, person, "Chat Reader Co")
    await link_chat(core, bots, person, "telegram", 501)
    assert "Linked to your Resana account" in (await bots.sent("telegram", 501))[-1]["text"]
    link = f"{core.base_url}/copilot?approval=apv_1"
    await _notify(core, person, "approval_requested", "Offer of 80,000,000 for Sara", link=link)
    [_, notice] = await bots.sent("telegram", 501)
    assert "80" not in notice["text"].splitlines()[0]
    assert "Sara" in notice["text"]
    assert "private text" not in notice["text"]
    where = re.search(r"/account/notifications/(\w+)/open", notice["text"])
    assert where

    asked = await core.http.get(where[0])  # nobody is signed in there
    assert asked.status_code in (302, 303)
    assert asked.headers["location"].startswith("/signin")
    other = await sign_up(core, "Someone Else")
    assert (await other.browser.get(where[0])).status_code == 404
    opened = await person.browser.get(where[0])
    assert opened.headers["location"] == link
    async with core.rt.sessionmaker() as session:
        note = await session.get_one(Notification, where[1])
        assert note.read_at is not None
        kept = await session.scalar(select(Message).where(Message.notification_id == note.id))
        assert kept
        assert (kept.status, kept.recipient) == ("delivered", None)

    await _notify(core, person, "agent_run", "Not chosen")  # not among the first kinds
    await _notify(core, person, "approval_requested", "A health note", private=True)
    texts = [m["text"] for m in await bots.sent("telegram", 501)]
    assert len(texts) == 3
    assert "health" not in texts[-1]
    assert await bots.sent("bale", 501) == []


async def test_the_person_chooses_what_goes_where(core: Core, bots: StandIn) -> None:
    person = await sign_up(core, "Choosy Reader")
    await new_org(core, person, "Choosy Co")
    await link_chat(core, bots, person, "bale", 502)
    page = (await person.browser.get(PAGE)).text
    assert 'name="chat_bale" value="approval_requested" checked' in page
    assert 'name="chat_telegram"' not in page  # not linked: nothing to choose
    modes = {f"mode_{k}": "inbox" for k in ("approval_requested", "mention")}
    saved = await _form(person, PAGE, chats="bale", chat_bale="mention", **modes)
    assert saved.headers["location"].startswith(f"{PAGE}?saved=1")
    await _notify(core, person, "approval_requested", "No longer chosen")
    await _notify(core, person, "mention", "Leila mentioned you")
    assert "Leila" in (await bots.sent("bale", 502))[-1]["text"]
    assert len(await bots.sent("bale", 502)) == 2

    auth = await workspace_auth(core, person)
    path = f"{V1}/me/notice-settings"
    seen = (await core.http.get(path, headers=auth)).json()
    assert seen["chats"]["bale"] == ["mention"]
    assert {c["provider"]: c["state"] for c in seen["chat_states"]} == {
        "telegram": "not_linked", "bale": "linked",
    }  # fmt: skip
    changed = await core.http.put(path, headers=auth, json={"chats": {"bale": ["deadline"]}})
    assert changed.json()["chats"]["bale"] == ["deadline"]
    assert changed.json()["modes"] == seen["modes"]
    bad = await core.http.put(path, headers=auth, json={"chats": {"bale": ["made_up"]}})
    assert bad.status_code == 422


async def test_linking_keeps_the_email_choices(core: Core, bots: StandIn) -> None:
    person = await sign_up(core, "Mail Keeper")
    await link_chat(core, bots, person, "telegram", 503)
    async with core.rt.sessionmaker() as session:
        pref = await session.get_one(NotificationPreference, person.user_id)
        assert set(pref.email_kinds) == set(comms.DEFAULT_EMAIL_KINDS)


async def test_a_blocked_bot_is_told_in_the_app_and_nothing_more_is_sent(
    core: Core, bots: StandIn
) -> None:
    person = await sign_up(core, "Blocked Reader")
    await new_org(core, person, "Blocked Co")
    await link_chat(core, bots, person, "telegram", 504)
    await bots.block("telegram", 504)
    await _notify(core, person, "deadline", "First")
    await _notify(core, person, "deadline", "Second")
    async with core.rt.sessionmaker() as session:
        row = await session.get_one(PersonChat, (person.user_id, "telegram"))
        assert row.blocked_at
        told = (
            await session.scalars(
                select(Notification).where(
                    Notification.user_id == person.user_id, Notification.kind == "chat_blocked"
                )
            )
        ).all()
        assert len(told) == 1
        queued = (
            await session.scalars(
                select(Message.status).where(
                    Message.recipient_ref == f"user:{person.user_id}", Message.channel == "telegram"
                )
            )
        ).all()
        assert queued == ["failed"]  # the second notice did not try
    assert "stopped" in (await person.browser.get(f"{PAGE}?lang=en")).text
    refused = await _form(person, "/account/chats/telegram/test")
    assert refused.status_code == 409
    await bots.block("telegram", 504, blocked=False)
    await link_chat(core, bots, person, "telegram", 504)
    assert (await _form(person, "/account/chats/telegram/test")).status_code == 303
    assert "test" in (await bots.sent("telegram", 504))[-1]["text"].lower()
    await _form(person, "/account/chats/telegram/unlink")
    async with core.rt.sessionmaker() as session:
        assert await person_chats.chats(session, person.user_id) == {}


async def test_a_product_reaches_a_chat_only_through_the_persons_choice(
    core: Core, bots: StandIn
) -> None:
    person = await sign_up(core, "Product Reader")
    org = await new_org(core, person, "Product Reader Co")
    kadr = await service(core, "kadr", org)

    async def send(kind: str) -> dict[str, Any]:
        answer = await core.http.post(
            f"{V1}/notifications", headers={**kadr, "Idempotency-Key": secrets.token_hex(8)},
            json={"recipient": {"user_id": person.user_id}, "channels": ["in_app", "telegram"],
                  "kind": kind, "data": {"title": "Tomorrow at 10", "text": "Salary 5,000,000"}},
        )  # fmt: skip
        assert answer.status_code == 202, answer.text
        await comms.dispatch_due(core.rt)
        return {d["channel"]: d for d in answer.json()["deliveries"]}

    assert (await send("deadline"))["telegram"]["reason"] == "not_linked"
    await link_chat(core, bots, person, "telegram", 505)
    assert (await send("deadline"))["telegram"]["status"] == "accepted"
    [_, notice] = await bots.sent("telegram", 505)
    assert "Tomorrow at 10" in notice["text"]
    assert "5,000,000" not in notice["text"]
    assert (await send("learning"))["telegram"]["reason"] == "not_linked"  # not chosen
    # a product's own word for a notice, and the kind it falls under in the person's settings
    for body, status in (
        ({"kind": "offer_result", "topic": "offer_decision"}, 202),
        ({"kind": "offer_result", "topic": "offer_result"}, 422),
    ):
        plain = await core.http.post(
            f"{V1}/notifications", headers={**kadr, "Idempotency-Key": secrets.token_hex(8)},
            json={"user_ids": [person.user_id], "title": "Sara accepted", **body},
        )  # fmt: skip
        assert plain.status_code == status, plain.text
    await comms.dispatch_due(core.rt)
    assert "Sara accepted" in (await bots.sent("telegram", 505))[-1]["text"]


async def test_links_lead_only_to_core_and_its_products(core: Core) -> None:
    good = [f"{core.base_url}/copilot", "/account"]
    bad = ["https://example.com/x", "//example.com", "javascript:alert(1)", "/\\example.com",
           core.base_url.replace("http://", "http://a@") + "/x", "http://[bad"]  # fmt: skip
    assert [await person_chats.onward(core.rt, x) for x in good] == good
    assert [await person_chats.onward(core.rt, x) for x in bad] == [None] * len(bad)
