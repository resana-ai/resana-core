"""The tools for Core's own pages: each runs the page's route as the same person, and no more."""

import secrets
from typing import Any

import httpx
import pytest
from harness import Core, accept_invitation, new_org, sign_up
from sqlalchemy import select

from resana_core import scopes
from resana_core.mcp import actions
from resana_core.mcp.gateway import Principal
from resana_core.models import AgentToolCall, Approval, Invitation, SavedSearch
from resana_core.services import oauth
from resana_core.web.routes_copilot import copilot_client

pytestmark = pytest.mark.integration
OWN = " ".join(sorted({s for a in actions.ACTIONS for s in a.scopes} | scopes.AGENT))


def _for(user: str, org: str, scope: str = OWN) -> Principal:
    return Principal(
        user_id=user,
        org_id=org,
        agent="resana.hire_copilot",
        client_id="resana-copilot",
        scope=scope,
    )


async def test_a_write_changes_the_same_thing_as_the_page(core: Core) -> None:
    person = await sign_up(core, "Alert Maker")
    org = await new_org(core, person, "Alert Co")
    gateway, me = core.rt.ai.tools, _for(person.user_id, org)
    made = await gateway.call(
        me, "core.create_job_alert", {"name": "Python in Tehran", "query": {"q": "python"}}
    )
    assert made.status == "ok", made
    assert made.result["page"].endswith("/discover/saved")
    assert "delete_job_alert" in made.result["undo"]
    ident = made.result["result"]["id"]
    async with core.rt.sessionmaker() as session:
        assert (await session.get_one(SavedSearch, ident)).user_id == person.user_id
        call = await session.get_one(AgentToolCall, made.tool_call_id)
        assert (call.tool_class, call.status) == ("write", "executed")
    listed = await gateway.call(me, "core.list_job_alerts", {})
    assert [i["id"] for i in listed.result["result"]["items"]] == [ident]

    # another person neither sees nor deletes it
    other = await sign_up(core, "Somebody Else")
    theirs = _for(other.user_id, await new_org(core, other, "Else Co"))
    assert (await gateway.call(theirs, "core.list_job_alerts", {})).result["result"]["items"] == []
    refused = await gateway.call(theirs, "core.delete_job_alert", {"search_id": ident})
    assert refused.status == "error"
    assert "/discover/saved" in str(refused.message)
    # nor does a person's agent act in a company the person is not in
    away = await gateway.call(_for(other.user_id, org), "core.list_automations", {})
    assert away.status == "error"

    gone = await gateway.call(me, "core.delete_job_alert", {"search_id": ident})
    assert gone.status == "ok"
    assert gone.result["result"] == "done"


async def test_the_persons_role_and_the_runs_scopes_decide(core: Core) -> None:
    owner = await sign_up(core, "Role Owner")
    org = await new_org(core, owner, "Role Co")
    worker = await sign_up(core, "Role Employee")
    invited = await core.http.post(
        f"/platform/v1/orgs/{org}/invitations",
        json={"email": worker.email, "role": "employee"}, headers=owner.auth(org),
    )  # fmt: skip
    assert invited.status_code == 201, invited.text
    await accept_invitation(core, worker)
    gateway = core.rt.ai.tools
    assert (await gateway.call(_for(owner.user_id, org), "core.list_deliveries", {})).status == "ok"
    no = await gateway.call(_for(worker.user_id, org), "core.list_deliveries", {})
    assert no.status == "error"

    # a run without the scope neither sees the tool nor calls it
    narrow = _for(owner.user_id, org, "openid core.me:read")
    names = {t.name for t in await gateway.tools(narrow)}
    assert "core.show_notice_settings" in names
    assert "core.change_notice_settings" not in names
    denied = await gateway.call(narrow, "core.change_notice_settings", {"digest": "weekly"})
    assert (denied.status, denied.error, denied.scope) == (
        "denied", "insufficient_scope", "core.me:write",
    )  # fmt: skip
    wide = _for(owner.user_id, org)
    assert (
        await gateway.call(wide, "core.change_notice_settings", {"digest": "weekly"})
    ).status == "ok"
    seen = await gateway.call(wide, "core.show_notice_settings", {})
    assert seen.result["result"]["digest"] == "weekly"


async def test_an_invitation_waits_and_is_sent_once_approved(core: Core) -> None:
    owner = await sign_up(core, "Inviting Owner")
    org = await new_org(core, owner, "Inviting Co")
    gateway, me = core.rt.ai.tools, _for(owner.user_id, org)
    guest = {"email": f"guest-{secrets.token_hex(4)}@example.com", "role": "recruiter"}
    # without a role nobody is asked: the page's default (viewer) is not what the person said
    vague = await gateway.call(me, "core.invite_member", {"email": guest["email"]})
    assert (vague.status, vague.approval_id) == ("error", None)
    assert "role: needed" in str(vague.message)
    asked = await gateway.call(me, "core.invite_member", guest)
    assert asked.status == "pending_approval", asked
    await core.deliver_mail()
    assert not await core.mailpit.texts_to(guest["email"], wait=False)
    decided = await core.http.post(
        f"/platform/v1/approvals/{asked.approval_id}/decision",
        json={"decision": "approve"}, headers=owner.auth(org),
    )  # fmt: skip
    assert decided.status_code == 200, decided.text
    done = await gateway.call(me, "core.invite_member", guest)
    assert done.status == "ok", done
    await core.deliver_mail()
    assert len(await core.mailpit.texts_to(guest["email"])) == 1
    async with core.rt.sessionmaker() as session:
        row = await session.scalar(select(Approval).where(Approval.id == asked.approval_id))
        assert row is not None
        assert row.outcome == "executed"


async def test_nothing_is_sent_after_a_no(core: Core) -> None:
    owner = await sign_up(core, "Refusing Owner")
    org = await new_org(core, owner, "Refusing Co")
    gateway, me = core.rt.ai.tools, _for(owner.user_id, org)
    guest = {"email": f"guest-{secrets.token_hex(4)}@example.com", "role": "recruiter"}
    asked = await gateway.call(me, "core.invite_member", guest)
    assert asked.status == "pending_approval"
    decided = await core.http.post(
        f"/platform/v1/approvals/{asked.approval_id}/decision",
        json={"decision": "reject"}, headers=owner.auth(org),
    )  # fmt: skip
    assert decided.status_code == 200, decided.text
    async with core.rt.sessionmaker() as session:
        call = await session.get_one(AgentToolCall, asked.tool_call_id)
        assert call.status == "decided_rejected"
        assert not (
            await session.scalars(select(Invitation).where(Invitation.email == guest["email"]))
        ).all()
    # asking for the same thing again is a new question, not the old answer
    again = await gateway.call(me, "core.invite_member", guest)
    assert again.status == "pending_approval"
    assert again.approval_id != asked.approval_id
    await core.deliver_mail()
    assert not await core.mailpit.texts_to(guest["email"], wait=False)


async def test_the_chat_page_holds_what_its_tools_need_and_no_other_app_does(core: Core) -> None:
    client = copilot_client(core.rt.settings)
    assert client is not None
    assert set(OWN.split()) <= scopes.held(client.scopes)
    async with core.rt.sessionmaker() as session:
        outside = await oauth.agent_scopes(session)
    assert not outside & set(scopes.ASSISTANT_PAGES)


async def test_what_a_person_must_press_is_a_link(core: Core) -> None:
    owner = await sign_up(core, "Link Owner")
    org = await new_org(core, owner, "Link Co")
    gateway, me = core.rt.ai.tools, _for(owner.user_id, org)
    page = await gateway.call(me, "core.open_page", {"page": "automation", "id": "aut_1"})
    assert page.result["page"].endswith(f"/orgs/{org}/automations/aut_1")
    assert "Nothing was changed" in page.result["message"]
    assert (await gateway.call(me, "core.open_page", {"page": "automation"})).status == "error"
    odd = await gateway.call(me, "core.create_job_alert", {"name": "x y", "query": {}, "user": "u"})
    assert odd.status == "error"
    assert "user" in str(odd.message)


async def test_every_read_tool_answers(core: Core) -> None:
    """Each list tool with no argument, on a new company, through its real route."""
    owner = await sign_up(core, "Read Owner")
    org = await new_org(core, owner, "Read Co")
    gateway, me = core.rt.ai.tools, _for(owner.user_id, org)
    failed = {}
    for action in actions.ACTIONS:
        if action.tool_class != "read" or actions.shape(action).schema.get("required"):
            continue
        outcome = await gateway.call(me, f"core.{action.name}", {})
        if outcome.status != "ok" or len(str(outcome.result)) > 20_000:
            failed[action.name] = (outcome.status, outcome.message, len(str(outcome.result)))
    assert not failed


async def test_no_identifier_reaches_another_route(
    core: Core, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every Core tool with an identifier in its address, and nobody is asked about such a call."""
    owner = await sign_up(core, "Route Owner")
    org = await new_org(core, owner, "Route Co")
    gateway, me = core.rt.ai.tools, _for(owner.user_id, org)
    reached: list[str] = []

    async def seen(self: Any, request: httpx.Request) -> httpx.Response:
        reached.append(request.url.path)
        return httpx.Response(204)

    monkeypatch.setattr(httpx.ASGITransport, "handle_async_request", seen)
    with_id = [a for a in actions.ACTIONS if actions.shape(a).path]
    assert len(with_id) >= 5
    for action in with_id:
        for bad in ("../", "x/../../other", "%2e%2e%2f", "a/b", "a?b", "a#b", ".", ".."):
            args = {name: "x" for name in actions.shape(action).schema.get("required", [])}
            args |= dict.fromkeys(actions.shape(action).path, bad)
            outcome = await gateway.call(me, f"core.{action.name}", args)
            assert outcome.status == "error", (action.name, bad)
            # dots alone count as not given, and then the tool asks for it
            why = ": needed" if bad in (".", "..") else "not an identifier"
            assert why in str(outcome.message), (action.name, bad)
            assert outcome.approval_id is None
    for bad in ("x/../../account", ".."):
        page = await gateway.call(me, "core.open_page", {"page": "automation", "id": bad})
        assert page.status == "error"
    assert reached == []


async def test_a_products_call_with_a_false_identifier_is_not_put_before_a_person(
    core: Core, testprod: str
) -> None:
    owner = await sign_up(core, "Offer Owner")
    org = await new_org(core, owner, "Offer Co")
    gateway, me = core.rt.ai.tools, _for(owner.user_id, org)
    offer = {"job_id": "job_1/../../other", "candidate": "نگار / مینا?", "salary": 900}
    refused = await gateway.call(me, "testprod.send_offer", offer)
    assert (refused.status, refused.approval_id) == ("error", None)
    assert str(refused.message).startswith("job_id: this is not an identifier")
    asked = await gateway.call(me, "testprod.send_offer", {**offer, "job_id": "job_1"})
    assert asked.status == "pending_approval"  # the name may hold any text


async def test_a_question_never_looks_like_an_action(core: Core) -> None:
    """Seen on 24 December: "role_change" was put up for approval though no tool can do it."""
    owner = await sign_up(core, "Question Owner")
    org = await new_org(core, owner, "Question Co")
    gateway, me = core.rt.ai.tools, _for(owner.user_id, org)
    asked = await gateway.call(
        me,
        "core.request_approval",
        {"title": "Make her a recruiter?", "kind": "role_change", "details": {"role": "recruiter"}},
    )
    assert asked.status == "ok", asked
    assert (asked.result["action"], asked.result["kind"]) == ("core.question", "agent_question")
    done = await core.http.post(
        f"/platform/v1/approvals/{asked.result['id']}/decision",
        json={"decision": "approve"}, headers=owner.auth(org),
    )  # fmt: skip
    assert done.status_code == 200, done.text
    assert done.json()["outcome"] is None  # nothing was carried out, and nothing says so
