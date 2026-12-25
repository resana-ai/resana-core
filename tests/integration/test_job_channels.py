"""A channel its owner connects: the code that proves it, posts that become postings, edits, the
same update twice, and everything that ends one. The bot API is a stand-in on this machine."""

import re
from datetime import UTC, datetime
from typing import Any

import pytest
from harness import Core, StandIn, _csrf, sign_up, workspace_auth
from sqlalchemy import select

from resana_core.models import ChannelJob, JobChannel, User
from resana_core.services import erasure, person_chats

pytestmark = pytest.mark.integration
V1 = "/platform/v1/job-search"
JOB = "استخدام: طراح کوانتوم{n}\nشرکت: استودیو نگار\nمحل کار: شیراز\nارسال رزومه: @negar_hr و 09121234567"


def _chat(number: int, name: str | None = "negar_jobs") -> dict[str, Any]:
    return {"id": number, "type": "channel", "title": "شغل‌های نگار"} | (
        {"username": name} if name else {}
    )


def _post(chat: dict[str, Any], number: int, text: str, **more: Any) -> dict[str, Any]:
    now = int(datetime.now(UTC).timestamp())
    return {"message_id": number, "chat": chat, "date": now, "text": text} | more


async def _say(core: Core, bots: StandIn, **update: Any) -> None:
    await bots.post("telegram", update)
    await person_chats.poll(core.rt)


async def _found(core: Core, auth: dict[str, str], word: str) -> list[dict[str, Any]]:
    got = await core.http.get(V1, params={"q": word, "sources": "channels"}, headers=auth)
    assert got.status_code == 200, got.text
    return got.json()["items"]


async def _connect(core: Core, bots: StandIn, auth: dict[str, str], chat: dict[str, Any]) -> str:
    begun = await core.http.post(f"{V1}/channels", json={"provider": "telegram"}, headers=auth)
    assert begun.status_code == 201, begun.text
    await _say(core, bots, channel_post=_post(chat, 1, begun.json()["code"]))
    return str(begun.json()["id"])


async def test_posts_of_a_connected_channel_are_found_change_and_end(
    core: Core, bots: StandIn
) -> None:
    chat = _chat(-1001)
    auth = await workspace_auth(core, await sign_up(core, "Channel Owner"))
    early = _post(chat, 90, JOB.format(n="۱"))
    await _say(core, bots, channel_post=early)
    assert await _found(core, auth, "کوانتوم۱") == []  # not connected: not read

    channel = await _connect(core, bots, auth, chat)
    [seen] = (await core.http.get(f"{V1}/channels", headers=auth)).json()["items"]
    assert (seen["id"], seen["state"], seen["url"]) == (
        channel,
        "active",
        "https://t.me/negar_jobs",
    )

    post = _post(chat, 2, JOB.format(n="۲"))
    for _ in range(2):  # delivered twice
        await _say(core, bots, channel_post=post)
    [job] = await _found(core, auth, "کوانتوم۲")
    assert (job["company"], job["place"]) == ("استودیو نگار", "شیراز")
    assert job["sources"][0]["url"] == "https://t.me/negar_jobs/2"
    assert not re.search(r"negar_hr|0912", str(job))

    await _say(core, bots, channel_post=_post(chat, 3, "امروز هوا خوب است"))
    await _say(core, bots, channel_post=_post(chat, 4, JOB.format(n="۴"), forward_date=1))
    assert await _found(core, auth, "کوانتوم۴") == []

    edit = post | {
        "text": JOB.format(n="۲").replace("شیراز", "تبریز"),
        "edit_date": post["date"] + 5,
    }
    await _say(core, bots, edited_channel_post=edit)
    assert [j["place"] for j in await _found(core, auth, "کوانتوم۲")] == ["تبریز"]
    await _say(core, bots, channel_post=post)  # the older one again
    assert [j["place"] for j in await _found(core, auth, "کوانتوم۲")] == ["تبریز"]
    over = edit | {"text": edit["text"] + "\nاین موقعیت پر شد.", "edit_date": post["date"] + 9}
    await _say(core, bots, edited_channel_post=over)
    assert await _found(core, auth, "کوانتوم۲") == []

    await _say(core, bots, channel_post=_post(chat, 5, JOB.format(n="۵")))
    await _say(core, bots, channel_post=_post(chat, 6, JOB.format(n="۶")))
    other = await workspace_auth(core, await sign_up(core, "Channel Stranger"))
    assert len(await _found(core, other, "کوانتوم۵")) == 1  # everybody finds it
    one = f"{V1}/channels/{channel}/jobs/5"
    assert (await core.http.delete(one, headers=other)).status_code == 404
    assert (await core.http.delete(one, headers=auth)).status_code == 204
    assert await _found(core, auth, "کوانتوم۵") == []

    out = {"chat": chat, "new_chat_member": {"status": "left"}, "date": post["date"]}
    await _say(core, bots, my_chat_member=out)
    assert await _found(core, auth, "کوانتوم۶") == []
    [seen] = (await core.http.get(f"{V1}/channels", headers=auth)).json()["items"]
    assert seen["state"] == "ended"


async def test_a_code_works_once_in_time_and_for_a_public_channel(
    core: Core, bots: StandIn
) -> None:
    first = await workspace_auth(core, await sign_up(core, "First Owner"))
    second = await workspace_auth(core, await sign_up(core, "Second Owner"))
    await _connect(core, bots, first, _chat(-2001, "first_jobs"))
    await _connect(core, bots, second, _chat(-2001, "first_jobs"))
    await _connect(core, bots, second, _chat(-2002, None))
    seen = (await core.http.get(f"{V1}/channels", headers=second)).json()["items"]
    assert sorted(s["state"] for s in seen) == ["private", "taken"]

    late = await core.http.post(f"{V1}/channels", json={"provider": "telegram"}, headers=second)
    async with core.rt.sessionmaker() as session, session.begin():
        row = await session.get_one(JobChannel, late.json()["id"])
        assert late.json()["code"] not in str(row.code_hash)
        row.code_expires_at = datetime.now(UTC)
    await _say(core, bots, channel_post=_post(_chat(-2003, "late_jobs"), 1, late.json()["code"]))
    seen = (await core.http.get(f"{V1}/channels", headers=second)).json()["items"]
    assert sorted(s["state"] for s in seen) == ["private", "taken", "waiting"]
    wrong = await core.http.post(f"{V1}/channels", json={"provider": "x"}, headers=second)
    assert wrong.status_code == 409


async def test_the_page_connects_and_stopping_or_leaving_removes_everything(
    core: Core, bots: StandIn
) -> None:
    person = await sign_up(core, "Page Owner")
    auth = await workspace_auth(core, person)
    page = await person.browser.get("/discover/channels?lang=en")
    token = _csrf(page.text)
    form = {"csrf": token, "provider": "telegram"}
    refused = await person.browser.post("/discover/channels?lang=en", data=form)
    assert refused.status_code == 422  # without the owner's word nothing begins
    begun = await person.browser.post("/discover/channels?lang=en", data=form | {"agree": "1"})
    code = re.search(r"RSN-[A-Z2-9]{12}", begun.text)
    assert code, begun.text[:500]
    chat = _chat(-3001, "page_jobs")
    await _say(core, bots, channel_post=_post(chat, 1, code.group()))
    await _say(core, bots, channel_post=_post(chat, 2, JOB.format(n="۹")))
    shown = await person.browser.get("/discover/channels?lang=fa")
    assert "کوانتوم۹" in shown.text
    listed = await person.browser.get("/discover?q=کوانتوم۹&lang=fa")
    assert "https://t.me/page_jobs/2" in listed.text

    async with core.rt.sessionmaker() as session:
        channel = await session.scalar(
            select(JobChannel.id).where(JobChannel.user_id == person.user_id)
        )
    gone = await person.browser.post(f"/discover/channels/{channel}", data={"csrf": token})
    assert gone.headers["location"].endswith("done=stopped")
    async with core.rt.sessionmaker() as session:
        left = select(ChannelJob).where(ChannelJob.channel_id == channel)
        assert (await session.scalars(left)).all() == []

    reconnected = await _connect(core, bots, auth, chat)
    await _say(core, bots, channel_post=_post(chat, 7, JOB.format(n="۸")))
    async with core.rt.sessionmaker() as session, session.begin():
        owned = select(ChannelJob).where(ChannelJob.channel_id == reconnected)
        assert (await session.scalars(owned)).one().message_id == "7"
        await erasure._erase_personal_rows(
            session, await session.get_one(User, person.user_id), datetime.now(UTC)
        )
    async with core.rt.sessionmaker() as session:
        assert not (await session.scalars(owned)).all()
        assert await session.get(JobChannel, reconnected) is None
