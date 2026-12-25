"""What agents remember about a person and how freely they act, set on the page: a person never
allows more than their company does, and allowing more needs a fresh sign-in."""

import secrets
from datetime import timedelta
from typing import Any

import httpx
import pytest
from harness import Core, Person, _csrf, accept_invitation, new_org, sign_up
from sqlalchemy import select, text

from resana_core.agents import policy
from resana_core.models import MemoryItem

pytestmark = pytest.mark.integration
PAGE = "/account/assistant"
FREE = {"write_per_day": "200", "outward_per_day": "10"}


async def _post(who: Person, path: str, data: dict[str, Any]) -> httpx.Response:
    csrf = _csrf((await who.browser.get(PAGE)).text)
    return await who.browser.post(f"{PAGE}{path}", data={"csrf": csrf, **data})


async def _decides(core: Core, org: str, who: Person, tool_class: str) -> str:
    async with core.rt.sessionmaker() as session, session.begin():
        found = await policy.check(
            session,
            core.rt.settings,
            org_id=org,
            subject=who.user_id,
            agent="kadr.assistant",
            action="kadr.any",
            tool_class=tool_class,
        )
        return found.decision


@pytest.fixture
async def pair(core: Core) -> tuple[str, Person, Person]:
    owner = await sign_up(core, "Limits Owner")
    org = await new_org(core, owner, f"Limits {secrets.token_hex(3)}")
    member = await sign_up(core, "Limits Member")
    members = f"/orgs/{org}/members"
    csrf = _csrf((await owner.browser.get(members)).text)
    sent = await owner.browser.post(
        f"{members}/invite", data={"csrf": csrf, "email": member.email, "role": "recruiter"}
    )
    assert sent.status_code == 303, sent.text[:300]
    await accept_invitation(core, member)
    return org, owner, member


async def test_a_company_rule_is_the_upper_limit_for_its_people(
    core: Core, pair: tuple[str, Person, Person]
) -> None:
    org, owner, member = pair
    free = {"org": org, "scope": "me", "mode": "autonomous_within_limits", **FREE}
    assert await _decides(core, org, member, "outward") == "approval"
    assert (await _post(member, "/limits", free)).status_code == 303
    assert await _decides(core, org, member, "outward") == "allow"
    company = {"org": org, "scope": "org", "mode": "suggest", **FREE}
    assert (await _post(member, "/limits", company)).status_code == 403
    assert (await _post(owner, "/limits", company)).status_code == 303
    assert await _decides(core, org, member, "outward") == "approval"
    assert await _decides(core, org, member, "write") == "approval"
    assert "For you right now" in (await member.browser.get(PAGE, params={"lang": "en"})).text
    # the lower of two daily limits holds
    loose = company | {"mode": "autonomous_within_limits", "outward_per_day": "0"}
    assert (await _post(owner, "/limits", loose)).status_code == 303
    assert await _decides(core, org, member, "outward") == "approval"
    assert await _decides(core, org, member, "write") == "allow"
    # and what is critical waits for a person whatever the rules say
    assert await _decides(core, org, member, "critical") == "approval"


async def test_allowing_more_needs_a_fresh_sign_in_and_less_does_not(
    core: Core, pair: tuple[str, Person, Person]
) -> None:
    org, _, member = pair
    async with core.rt.sessionmaker() as session, session.begin():
        await session.execute(
            text(
                "UPDATE platform.browser_sessions SET created_at=created_at-CAST(:ago AS interval) WHERE user_id=:u"
            ),
            {"ago": timedelta(hours=2), "u": member.user_id},
        )
    more = {"org": org, "scope": "me", "mode": "autonomous_within_limits", **FREE}
    refused = await _post(member, "/limits", more)
    assert refused.status_code == 403
    assert await _decides(core, org, member, "outward") == "approval"
    many = await _post(member, "/limits", more | {"mode": "", "outward_per_day": "900"})
    assert many.status_code == 403
    less = await _post(member, "/limits", more | {"mode": "observe"})
    assert less.status_code == 303
    assert await _decides(core, org, member, "write") == "deny"
    odd = await _post(member, "/limits", more | {"mode": "observe", "write_per_day": "-1"})
    assert odd.status_code == 422


async def test_a_person_writes_and_deletes_what_agents_know_about_them(
    core: Core, pair: tuple[str, Person, Person]
) -> None:
    org, owner, member = pair
    note = {"org": org, "key": "زمان جلسه", "value": "صبح‌ها جلسه نمی‌گذارم"}
    assert (await _post(member, "/notes", note)).status_code == 303
    assert "صبح‌ها جلسه نمی‌گذارم" in (await member.browser.get(PAGE)).text
    assert "صبح‌ها جلسه نمی‌گذارم" not in (await owner.browser.get(PAGE)).text
    async with core.rt.sessionmaker() as session:
        row = await session.scalar(select(MemoryItem).where(MemoryItem.user_id == member.user_id))
        assert row is not None
    assert (await _post(owner, f"/notes/{row.id}/forget", {})).status_code == 404
    assert (await _post(member, f"/notes/{row.id}/forget", {})).status_code == 303
    assert "صبح‌ها جلسه نمی‌گذارم" not in (await member.browser.get(PAGE)).text
    empty = await _post(member, "/notes", note | {"value": " "})
    assert empty.status_code == 422
    other = await _post(member, "/notes", note | {"org": "org_missing"})
    assert other.status_code == 404
