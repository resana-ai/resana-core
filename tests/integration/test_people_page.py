"""The members of an organization and its audit log on the running Core: found by name however it
is written, changed several at once or not at all, and never by somebody without the role."""

import csv
import io
import secrets
from typing import Any

import httpx
import pytest
from harness import Core, Person, _csrf, accept_invitation, new_org, sign_up
from sqlalchemy import select, text

from resana_core import audit
from resana_core.models import Invitation, Membership, Message, Plan
from resana_core.services import billing

pytestmark = pytest.mark.integration
V1 = "/platform/v1"


async def _post(who: Person, org: str, path: str, data: dict[str, Any]) -> httpx.Response:
    csrf = _csrf((await who.browser.get(f"/orgs/{org}/members")).text)
    return await who.browser.post(f"/orgs/{org}{path}", data={"csrf": csrf, **data})


async def _joins(core: Core, owner: Person, org: str, name: str, role: str) -> Person:
    # Deliberately hostile display names still need a valid delivery address.
    who = await sign_up(core, name, email=f"member.{secrets.token_hex(6)}@resana.test")
    sent = await _post(owner, org, "/members/invite", {"email": who.email, "role": role})
    assert sent.status_code == 303, sent.text[:400]
    await accept_invitation(core, who)
    return who


async def _roles(core: Core, org: str) -> dict[str, str]:
    async with core.rt.sessionmaker() as session:
        rows = await session.scalars(select(Membership).where(Membership.org_id == org))
        return {m.user_id: m.role for m in rows}


@pytest.fixture
async def team(core: Core) -> tuple[str, Person, list[Person]]:
    owner = await sign_up(core, "People Owner")
    org = await new_org(core, owner, f"People {secrets.token_hex(3)}")
    # The Kadr integration fixture can register a three-seat default. This scenario
    # needs four people. Upgrade only this new organization when the plan is installed.
    async with core.rt.sessionmaker() as session, session.begin():
        if await session.get(Plan, "kadr-team") is not None:
            await billing.change_plan(
                session,
                org_id=org,
                product="kadr",
                plan_id="kadr-team",
                actor={"type": "user", "id": owner.user_id},
            )
    more = [
        await _joins(core, owner, org, "علی كريمی", "recruiter"),
        await _joins(core, owner, org, "=HYPERLINK(1)", "interviewer"),
        await _joins(core, owner, org, "Sara Plain", "viewer"),
    ]
    return org, owner, more


async def test_the_list_is_filtered_and_taken_as_a_file(
    core: Core, team: tuple[str, Person, list[Person]]
) -> None:
    org, owner, (ali, formula, sara) = team
    page = f"/orgs/{org}/members"
    found = (await owner.browser.get(page, params={"q": "علی کریمی"})).text
    assert ali.email in found
    assert sara.email not in found
    assert sara.email in (await owner.browser.get(page, params={"role": "viewer"})).text
    empty = (await owner.browser.get(page, params={"q": "nobody here", "lang": "en"})).text
    assert "Nobody matches these filters." in empty
    csv = await owner.browser.get(f"{page}.csv")
    assert csv.headers["content-type"].startswith("text/csv")
    assert csv.content.startswith(b"\xef\xbb\xbf")
    assert "'=HYPERLINK(1)," in csv.text  # text, not a formula
    assert formula.email in csv.text
    refused = await sara.browser.get(f"{page}.csv")
    assert refused.status_code == 303
    assert "@" not in refused.text


async def test_several_people_change_together_or_not_at_all(
    core: Core, team: tuple[str, Person, list[Person]]
) -> None:
    org, owner, (ali, formula, sara) = team
    before = await _roles(core, org)
    ask = {"action": "role", "role": "hiring_manager", "who": [ali.user_id, sara.user_id]}
    named = await _post(owner, org, "/members/several", ask)
    assert named.status_code == 200
    assert "علی" in named.text
    assert "Sara Plain" in named.text
    assert formula.email not in named.text
    assert await _roles(core, org) == before  # nothing before the yes
    done = await _post(owner, org, "/members/several", ask | {"sure": "yes"})
    assert done.status_code == 303, done.text[:400]
    now = await _roles(core, org)
    assert (now[ali.user_id], now[sara.user_id]) == ("hiring_manager", "hiring_manager")

    # an admin may not remove an owner: then nobody of the choice is removed
    await _post(owner, org, f"/members/{ali.user_id}/role", {"role": "admin"})
    before = await _roles(core, org)
    choice = {"action": "remove", "sure": "yes", "who": [sara.user_id, owner.user_id]}
    refused = await _post(ali, org, "/members/several", choice)
    assert refused.status_code == 403
    assert await _roles(core, org) == before
    # somebody without the role changes nothing, whatever they send
    await _post(formula, org, "/members/several", choice | {"who": [sara.user_id]})
    assert await _roles(core, org) == before
    # one's own row is never part of it
    own = await _post(owner, org, "/members/several", choice | {"who": [owner.user_id]})
    assert own.status_code == 422
    gone = await _post(owner, org, "/members/several", choice | {"who": [sara.user_id]})
    assert gone.status_code == 303
    assert sara.user_id not in await _roles(core, org)
    assert (await sara.browser.get(f"/orgs/{org}")).status_code == 404


async def test_several_invitations_answer_one_by_one(core: Core) -> None:
    owner = await sign_up(core, "Invite Owner")
    org = await new_org(core, owner, f"Invites {secrets.token_hex(3)}")
    one, two = (f"new-{secrets.token_hex(4)}@example.com" for _ in range(2))
    form = {
        "email": f"{one}, {two}\nno-address\n{owner.email}",
        "role": "viewer",
        "note": "شنبه شروع می‌کنیم",
        "language": "en",
    }
    answer = await _post(owner, org, "/members/invite", form)
    assert answer.status_code in (409, 422)
    kept = answer.text.split('name="email"', 1)[1].split("</textarea>")[0]
    assert "no-address" in kept
    assert owner.email in kept
    assert one not in kept
    async with core.rt.sessionmaker() as session:
        rows = (await session.scalars(select(Invitation).where(Invitation.org_id == org))).all()
        assert {r.email for r in rows} == {one, two}
        mails = (await session.scalars(select(Message).where(Message.org_id == org))).all()
        assert len(mails) == 2
        assert all("شنبه شروع می‌کنیم" in str(m.body) for m in mails)
    link = await _post(owner, org, "/members/invite", form | {"note": "see https://x.example"})
    assert link.status_code == 422
    first = next(r for r in rows if r.email == one)
    again = await _post(owner, org, f"/invitations/{first.id}/again", {})
    assert again.status_code == 303
    async with core.rt.sessionmaker() as session:
        now = (await session.scalars(select(Invitation).where(Invitation.email == one))).all()
        assert len(now) == 1  # the earlier link is gone
        assert now[0].id != first.id
    gone = await _post(owner, org, f"/invitations/{first.id}/again", {})
    assert gone.status_code == 422


async def test_the_audit_log_is_searched_and_paged_over_its_whole_length(
    core: Core, team: tuple[str, Person, list[Person]]
) -> None:
    org, owner, (ali, _, _) = team
    async with core.rt.sessionmaker() as session, session.begin():
        for n in range(230):
            await audit.record(
                session,
                org_id=org,
                product="kadr",
                actor={"type": "agent", "id": "kadr.screener"},
                action="application.viewed",
                subject=f"app_{n:04}",
            )
    page = f"/orgs/{org}/audit"

    async def rows(**ask: str) -> str:
        res = await owner.browser.get(page, params={"lang": "en", **ask})
        assert res.status_code == 200, res.text[:300]
        return res.text

    assert "app_0000" not in await rows(product="kadr")
    assert "app_0000" in await rows(product="kadr", page="3")
    assert "app_0000" in await rows(product="kadr", page="99")  # the last one there is
    assert "app_0000" in await rows(q="APP_۰۰۰۰")
    joined = await rows(q="علی کریمی", by="user")
    assert "member.joined" in joined
    assert "application.viewed" not in joined
    assert "Nothing matches these filters" in await rows(until="2001-01-01")
    assert "app_0229" in await rows(since="2001-01-01", until="not a day")
    # the filters travel with the next page
    filtered = await rows(product="kadr")
    assert "page=2&amp;product=kadr" in filtered
    assert "product=kadr&amp;since=" in filtered
    assert "#audit-filter" in filtered
    broken = await rows(since="2026-03-10", until="2026-03-01")
    assert 'role="alert"' in broken
    assert "export=csv" not in broken
    assert "export=csv&amp;product=kadr" in await rows(product="kadr")
    async with core.rt.sessionmaker() as session, session.begin():
        await audit.record(
            session,
            org_id=org,
            product="kadr",
            actor={"type": "agent", "id": "kadr.screener"},
            action="application.viewed",
            subject="  =2+2",
            meta={"private": "internal-only-note"},
        )
    export = {"export": "csv", "product": "kadr", "by": "agent"}
    response = await owner.browser.get(page, params=export)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "no-store" in response.headers["cache-control"]
    data = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert len(data) == 231
    assert data[0]["subject"] == "'  =2+2"
    assert data[-1]["subject"] == "app_0000"
    assert all(row["product"] == "kadr" and row["actor_type"] == "agent" for row in data)
    assert "internal-only-note" not in response.text
    empty = await owner.browser.get(page, params={**export, "q": "\u200c\u200c"})
    assert empty.status_code == 200
    assert len(empty.text.splitlines()) == 1
    assert "audit.exported" in await rows(product="core")
    wrong = await owner.browser.get(page, params={**export, "since": "not-a-date"})
    assert wrong.status_code == 422
    async with core.rt.sessionmaker() as session, session.begin():
        await session.execute(
            text("UPDATE platform.memberships SET role='viewer' WHERE user_id=:u AND org_id=:o"),
            {"u": ali.user_id, "o": org},
        )
    assert (await ali.browser.get(page)).status_code == 303
    assert (await ali.browser.get(page, params=export)).status_code == 303
