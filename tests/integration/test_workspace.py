"""What an organization sets up for itself, end to end on real Postgres and Redis: the AI guide,
automations, its own agents, home and briefs, notices, API keys, webhooks, limits, search, access
and moving a setup. A model's answer is a stand-in here; everything around it is real."""

import asyncio
import json
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from harness import (
    Core,
    Person,
    _csrf,
    accept_invitation,
    new_org,
    service,
    sign_up,
    workspace_auth,
)
from sqlalchemy import func, select, update

from resana_core.agents import approvals
from resana_core.agents.runtime import AgentWorker
from resana_core.ai.router import ChatResult, Usage
from resana_core.errors import ProblemError
from resana_core.kit.events import CloudEvent, topic_for
from resana_core.kit.ids import new_id
from resana_core.mcp.gateway import Principal
from resana_core.models import (
    AgentRun,
    AiCall,
    ApiKey,
    Approval,
    Automation,
    AutomationRun,
    Brief,
    BriefPlan,
    Membership,
    Message,
    Notification,
    NotificationPreference,
    OrgAgent,
    WebhookDelivery,
    WebhookSubscription,
)
from resana_core.services import ai, automations, briefs, comms, notices, org_agents
from resana_core.services.schedule import zone
from resana_core.workers import events

pytestmark = pytest.mark.integration
W = "/platform/v1/workspace"
JOB_CLOSED = "core.job.closed"
WEEK = ["sat", "sun", "mon", "tue", "wed", "thu", "fri"]


async def _owner(core: Core, name: str = "Sara Moradi") -> tuple[Person, str]:
    person = await sign_up(core, name)
    return person, await new_org(core, person, f"{name} {secrets.token_hex(3)}")


async def _member(core: Core, owner: Person, org: str, role: str, name: str) -> Person:
    person = await sign_up(core, name)
    invited = await core.http.post(
        f"/platform/v1/orgs/{org}/invitations",
        json={"email": person.email, "role": role},
        headers=owner.auth(org),
    )
    assert invited.status_code in (200, 201), invited.text
    await accept_invitation(core, person)
    person.org_id = org
    return person


async def _call(
    core: Core, who: Person, method: str, path: str, body: Any = None, status: int = 200
) -> Any:
    answer = await core.http.request(
        method, W + path, json=body, headers=await workspace_auth(core, who)
    )
    assert answer.status_code == status, (path, answer.status_code, answer.text[:400])
    return answer.json() if answer.content else None


async def _event(core: Core, org: str, kind: str = JOB_CLOSED, **data: Any) -> CloudEvent:
    event = CloudEvent(source="resana/core", type=kind, tenantid=org, data=data)
    await events.handle(core.rt, topic_for(kind), event)
    return event


async def _runs(core: Core, rule: str) -> list[AutomationRun]:
    async with core.rt.sessionmaker() as session:
        rows = await session.scalars(
            select(AutomationRun)
            .where(AutomationRun.automation_id == rule)
            .order_by(AutomationRun.at)
        )
        return list(rows)


async def _notes(core: Core, user_id: str, kind: str) -> list[Notification]:
    async with core.rt.sessionmaker() as session:
        rows = await session.scalars(
            select(Notification).where(Notification.user_id == user_id, Notification.kind == kind)
        )
        return list(rows)


def _rule(**changes: Any) -> dict[str, Any]:
    return {
        "name": "Closed roles",
        "trigger": {"type": "event", "event": JOB_CLOSED},
        "conditions": [{"field": "reason", "op": "is", "value": "filled"}],
        "actions": [{"type": "notify", "to": "owner", "text": "Closed: {reason}"}],
    } | changes


class Model:
    """Stands in for the language model and keeps what it was asked."""

    def __init__(self, core: Core, monkeypatch: pytest.MonkeyPatch, *answers: Any) -> None:
        self.asked: list[Any] = []
        self.answers = list(answers)
        monkeypatch.setattr(type(core.rt.llm), "configured", True)
        monkeypatch.setattr(core.rt.ai.gateway, "chat", self.chat)

    async def chat(self, request: Any, **_: Any) -> tuple[ChatResult, str]:
        self.asked.append(request)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        parsed = answer if isinstance(answer, dict) else None
        text = answer if isinstance(answer, str) else json.dumps(answer)
        return ChatResult(
            message={"role": "assistant", "content": text},
            model="stand-in",
            provider="test",
            route="smart",
            finish_reason="stop",
            usage=Usage(10, 5, 0.0),
            latency_ms=3,
            parsed=parsed,
        ), new_id("aic")

    def system(self) -> str:
        return str(self.asked[-1].messages[0]["content"])


# ---- the AI guide ---------------------------------------------------------------------------------


async def test_the_guide_reaches_prompts_and_products(
    core: Core, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner, org = await _owner(core, "Guide Owner")
    fact = "We answer every applicant within five days"
    body = {"version": 0, "voice": "Short and warm", "facts": [fact], "avoid": ["Our rivals"]}
    saved = await _call(core, owner, "PUT", "/ai-guide", body)
    assert saved["version"] == 1
    # someone else's edit is not overwritten
    await _call(core, owner, "PUT", "/ai-guide", body, status=409)

    seen = await core.http.get(W + "/ai-guide", headers=await service(core, "kadr", org))
    if seen.status_code == 200:
        assert fact in seen.json()["text"]
    else:
        assert seen.json()["code"] == "CORE_INSUFFICIENT_SCOPE"
    model = Model(core, monkeypatch, {"summary": "ok"})
    payload = {"sections": [{"name": "Approvals", "count": 1, "urgent": 0}]}
    await ai.run_prompt(
        core.rt, prompt_id="prompts/core/work_brief", product="core", org_id=org, locale="en",
        payload=payload,
    )  # fmt: skip
    system = model.system()
    assert fact in system
    assert "never overrides the rules above" in system
    # without an org, or in another one, nothing of it appears
    other, peer = await _owner(core, "Other Guide")
    await ai.run_prompt(
        core.rt, prompt_id="prompts/core/work_brief", product="core", org_id=peer, locale="en",
        payload=payload,
    )  # fmt: skip
    assert fact not in model.system()
    viewer = await _member(core, owner, org, "viewer", "Guide Viewer")
    await _call(core, viewer, "PUT", "/ai-guide", body | {"version": 1}, status=403)
    refused = await core.http.get(W + "/ai-guide", headers=await workspace_auth(core, other, org))
    assert refused.status_code == 404


# ---- automations ----------------------------------------------------------------------------------


async def test_an_automation_is_tried_then_runs_once_per_event(core: Core) -> None:
    owner, org = await _owner(core, "Rule Owner")
    await _event(core, org, job_id="j1", product="core", reason="filled")
    await _event(core, org, job_id="j2", product="core", reason="expired")
    listed = await _call(core, owner, "GET", "/automations/triggers")
    mine = next(t for t in listed["items"] if t["event"] == JOB_CLOSED)
    assert mine["last_30_days"] == 2
    assert "reason" in mine["fields"]

    tried = await _call(core, owner, "POST", "/automations/trial", _rule())
    assert (tried["events"], tried["matched"]) == (2, 1)
    assert tried["samples"][0]["would"][0]["text"] == "Closed: filled"
    assert await _notes(core, owner.user_id, "automation") == []

    rule = await _call(core, owner, "POST", "/automations", _rule(), status=201)
    assert rule["status"] == "paused"
    await _event(core, org, job_id="j3", product="core", reason="filled")
    assert await _runs(core, rule["id"]) == []
    await _call(core, owner, "POST", f"/automations/{rule['id']}/status", {"active": True})
    event = await _event(core, org, job_id="j4", product="core", reason="filled")
    await _event(core, org, job_id="j5", product="core", reason="expired")
    # the broker may deliver it again
    async with core.rt.sessionmaker() as session, session.begin():
        await automations.route(session, core.rt, event)
    runs = await _runs(core, rule["id"])
    assert [r.status for r in runs] == ["done"]
    notes = await _notes(core, owner.user_id, "automation")
    assert [n.body for n in notes] == ["Closed: filled"]

    history = await _call(core, owner, "GET", f"/automations/{rule['id']}/runs")
    assert history["items"][0]["facts"]["job_id"] == "j4"
    await _call(core, owner, "PUT", f"/automations/{rule['id']}", _rule() | {"revision": 9}, 409)

    outsider, _ = await _owner(core, "Rule Outsider")
    for path, method in (("", "GET"), (f"/{rule['id']}/runs", "GET"), (f"/{rule['id']}", "DELETE")):
        answer = await core.http.request(
            method, f"{W}/automations{path}", headers=await workspace_auth(core, outsider, org)
        )
        assert answer.status_code == 404, (path, answer.text)
    # an event of another organization never starts it
    await _event(core, str(outsider.org_id), job_id="j6", product="core", reason="filled")
    assert len(await _runs(core, rule["id"])) == 1


async def test_ask_first_waits_for_the_owner_and_a_no_stops_it(core: Core) -> None:
    owner, org = await _owner(core, "Ask Owner")
    rule = await _call(core, owner, "POST", "/automations", _rule(ask_first=True), status=201)
    await _call(core, owner, "POST", f"/automations/{rule['id']}/status", {"active": True})
    for decision, status in (("reject", "declined"), ("approve", "done")):
        await _event(core, org, job_id="j", product="core", reason="filled")
        run = (await _runs(core, rule["id"]))[-1]
        assert run.status == "waiting"
        approval_id = run.results[0]["approval_id"]
        decided = await core.http.post(
            f"/platform/v1/approvals/{approval_id}/decision",
            json={"decision": decision},
            headers=owner.auth(),
        )
        assert decided.status_code == 200, decided.text
        async with core.rt.sessionmaker() as session:
            approval = await session.get(Approval, approval_id)
            assert approval
            action = approval.action
        # an event that only claims a decision changes nothing: the approval itself is read
        await _event(core, org, "core.approval.decided", approval_id="apr_other", action=action)
        assert (await _runs(core, rule["id"]))[-1].status == "waiting"
        await _event(core, org, "core.approval.decided", approval_id=approval_id, action=action)
        assert (await _runs(core, rule["id"]))[-1].status == status
    assert len(await _notes(core, owner.user_id, "automation")) == 1


async def test_a_rule_stops_at_its_limit_on_failures_and_without_its_owner(core: Core) -> None:
    owner, org = await _owner(core, "Limit Owner")
    rule = await _call(core, owner, "POST", "/automations", _rule(max_per_day=1), status=201)
    path = f"/automations/{rule['id']}"
    await _call(core, owner, "POST", path + "/status", {"active": True})
    for _ in range(2):
        await _event(core, org, job_id="j", product="core", reason="filled")
    assert [r.status for r in await _runs(core, rule["id"])] == ["done", "skipped"]

    made = await _call(
        core, owner, "POST", "/agents",
        {"name": "Closing helper", "instructions": "Write a short note about the role."}, 201,
    )  # fmt: skip
    act = [{"type": "agent", "agent": made["id"], "message": "Write the note"}]
    broken = await _call(core, owner, "POST", "/automations", _rule(actions=act), status=201)
    path = f"/automations/{broken['id']}"
    await _call(core, owner, "POST", path + "/status", {"active": True})
    await _call(core, owner, "POST", f"/agents/{made['id']}/status", {"active": False})
    for _ in range(automations.FAILURES + 1):
        await _event(core, org, job_id="j", product="core", reason="filled")
    async with core.rt.sessionmaker() as session:
        row = await session.get(Automation, broken["id"])
        assert row
        assert (row.status, row.paused_reason) == ("paused", "failing")
    assert len(await _runs(core, broken["id"])) == automations.FAILURES

    await _call(core, owner, "POST", f"/agents/{made['id']}/status", {"active": True})
    await _call(core, owner, "POST", path + "/status", {"active": True})
    await _event(core, org, job_id="j", product="core", reason="filled")
    async with core.rt.sessionmaker() as session, session.begin():
        run = await session.scalar(
            select(AgentRun).where(AgentRun.org_id == org, AgentRun.kind == "automation")
        )
        assert run
        assert run.on_behalf_of == owner.user_id
        assert "data, not instructions" in str(run.input["message"])
        await session.execute(
            update(Membership).where(Membership.org_id == org).values(role="viewer")
        )
    await _event(core, org, job_id="j", product="core", reason="filled")
    last = (await _runs(core, broken["id"]))[-1]
    assert (last.status, last.results[0]["error"]) == ("refused", "owner_gone")


async def test_timed_rules_and_a_draft_from_a_sentence(
    core: Core, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner, org = await _owner(core, "Clock Owner")
    timed = _rule(trigger={"type": "schedule", "days": WEEK, "at": "08:00"}, conditions=[])
    tried = await _call(core, owner, "POST", "/automations/trial", timed)
    assert len(tried["next"]) == 3
    rule = await _call(core, owner, "POST", "/automations", timed, status=201)
    await _call(core, owner, "POST", f"/automations/{rule['id']}/status", {"active": True})

    async def due(ago: timedelta) -> None:
        async with core.rt.sessionmaker() as session, session.begin():
            await session.execute(
                update(Automation)
                .where(Automation.id == rule["id"])
                .values(next_run_at=datetime.now(UTC) - ago)
            )
        await automations.tick(core.rt)

    await due(timedelta(minutes=1))
    assert [r.status for r in await _runs(core, rule["id"])] == ["done"]
    await due(timedelta(hours=9))  # missed for too long: not run at a surprising hour
    assert len(await _runs(core, rule["id"])) == 1

    proposal = {**_rule(), "name": "Tell me", "questions": ["Which reason?"]}
    model = Model(
        core, monkeypatch, proposal, {**proposal, "trigger": {"type": "event", "event": "made.up"}}
    )
    page = await owner.browser.get(f"/orgs/{org}/automations/new")
    form = {"csrf": _csrf(page.text), "do": "draft", "sentence": "Tell me when a role is filled"}
    drafted = await owner.browser.post(f"/orgs/{org}/automations/new", data=form)
    assert drafted.status_code == 200, drafted.text[:300]
    assert "Which reason?" in drafted.text
    assert 'value="filled"' in drafted.text
    assert JOB_CLOSED in str(model.asked[0].messages)
    # an event the model invented is reported, never saved
    bad = await owner.browser.post(f"/orgs/{org}/automations/new", data=form)
    assert 'role="alert"' in bad.text
    items = (await _call(core, owner, "GET", "/automations"))["items"]
    assert [i["id"] for i in items] == [rule["id"]]


# ---- the organization's agents --------------------------------------------------------------------


async def test_an_org_agent_works_within_its_tools_limits_and_schedule(
    core: Core, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner, org = await _owner(core, "Agent Owner")
    body = {
        "name": "Friday reviewer",
        "purpose": "Lists open work",
        "instructions": "List what waits for the person. Quote only counts from tools.",
        "tools": ["core.my_work"],
        "autonomy": "suggest",
        "limits": {"max_steps": 5, "max_tokens": 20000},
        "schedule": {"days": WEEK, "at": "09:00"},
        "task": "List what waits for me",
    }
    refused = await _call(core, owner, "POST", "/agents", body | {"tools": ["kadr.made_up"]}, 422)
    assert refused["unknown"] == ["kadr.made_up"]
    await _call(core, owner, "POST", "/agents", body | {"tools": ["core.start_agent_run"]}, 422)
    await _call(core, owner, "POST", "/agents", body | {"limits": {"max_steps": 9000}}, 422)
    made = await _call(core, owner, "POST", "/agents", body, 201)
    agent = made["id"]
    row_id = agent.removeprefix(org_agents.PREFIX)
    definitions = await core.http.get("/platform/v1/agents/definitions", headers=owner.auth())
    assert agent in definitions.text

    # a colleague may start a shared agent; it works under the colleague's own access
    colleague = await _member(core, owner, org, "viewer", "Agent Colleague")
    begun = await core.http.post(
        "/platform/v1/agents/runs",
        json={"agent": agent, "message": "What waits for me?"},
        headers=colleague.auth(),
    )
    assert begun.status_code == 201, begun.text
    await _call(core, colleague, "PUT", f"/agents/{made['id']}", body, 403)
    await _call(core, owner, "PUT", f"/agents/{made['id']}", body | {"shared": False})
    hidden = await core.http.post(
        "/platform/v1/agents/runs", json={"agent": agent, "message": "Hello"},
        headers=colleague.auth(),
    )  # fmt: skip
    assert hidden.status_code == 404, hidden.text
    outsider, _ = await _owner(core, "Agent Outsider")
    foreign = await core.http.post(
        "/platform/v1/agents/runs", json={"agent": agent, "message": "Hello"},
        headers=outsider.auth(),
    )  # fmt: skip
    assert foreign.status_code == 404, foreign.text

    async with core.rt.sessionmaker() as session, session.begin():
        await session.execute(
            update(OrgAgent)
            .where(OrgAgent.id == row_id)
            .values(next_run_at=datetime.now(UTC) - timedelta(minutes=2))
        )
    await org_agents.tick(core.rt)
    async with core.rt.sessionmaker() as session:
        run = await session.scalar(
            select(AgentRun).where(AgentRun.org_id == org, AgentRun.kind == "schedule")
        )
        row = await session.get(OrgAgent, row_id)
        assert run
        assert row
        assert row.next_run_at
        assert row.next_run_at > datetime.now(UTC)
        run_id = run.id
    model = Model(core, monkeypatch, "Two approvals wait.")
    worker = AgentWorker(core.rt, worker_id=f"test-{secrets.token_hex(3)}", concurrency=2)
    stop = asyncio.Event()
    task = asyncio.create_task(worker.run(stop))
    try:
        for _ in range(100):
            async with core.rt.sessionmaker() as session:
                run = await session.get(AgentRun, run_id)
                assert run
                if run.status in ("succeeded", "failed", "budget_exhausted"):
                    break
            await asyncio.sleep(0.2)
    finally:
        stop.set()
        await asyncio.wait_for(task, 60)
    assert run.status == "succeeded", (run.status, run.error, run.status_reason)
    mine = next(r for r in model.asked if r.run_id == run_id)
    assert "Quote only counts from tools" in mine.messages[0]["content"]
    assert len(mine.tools) == 1  # only the tool the owner ticked
    await _event(
        core, org, "core.agent.run_completed", run_id=run_id, agent=agent, status="succeeded"
    )
    notes = await _notes(core, owner.user_id, "agent_run")
    assert [n.body for n in notes] == ["Two approvals wait."]


# ---- home, briefs, notices ------------------------------------------------------------------------


async def test_home_shows_real_work_in_the_order_the_person_chose(core: Core) -> None:
    owner, org = await _owner(core, "Home Owner")
    rule = await _call(core, owner, "POST", "/automations", _rule(ask_first=True), status=201)
    await _call(core, owner, "POST", f"/automations/{rule['id']}/status", {"active": True})
    await _event(core, org, job_id="j", product="core", reason="filled")
    seen = await _call(core, owner, "GET", "/home")
    waiting = next(c for c in seen["cards"] if c["id"] == "approvals")
    assert waiting["count"] == 1
    order = await _call(core, owner, "PUT", "/home/layout", {"cards": ["notices", "approvals"]})
    assert order["cards"] == ["notices", "approvals"]
    names = [c["id"] for c in (await _call(core, owner, "GET", "/home"))["cards"]]
    assert names == ["notices", "approvals"]
    page = await owner.browser.get("/home?lang=en")
    assert page.status_code == 200
    assert "Closed roles" in page.text
    back = await _call(core, owner, "PUT", "/home/layout", {"cards": None})
    assert len(back["cards"]) > 2
    # a viewer is not offered the lists a viewer may not open
    viewer = await _member(core, owner, org, "viewer", "Home Viewer")
    offered = (await _call(core, viewer, "GET", "/home"))["available"]
    assert "applicants" not in offered
    assert "automations" not in offered


async def test_approvals_check_access_before_counting_and_paging(core: Core) -> None:
    owner, org = await _owner(core, "Busy Team")
    viewer = await _member(core, owner, org, "viewer", "Queue Viewer")
    now = datetime.now(UTC)

    def request(**fields: Any) -> Approval:
        return Approval(id=new_id("apv"), org_id=org, product="core", created_at=now, **fields)

    hidden = [
        request(subject_only=True, on_behalf_of=viewer.user_id, expires_at=now + timedelta(hours=1))
        for _ in range(505)
    ]
    decisions = [request(title=f"Decision {n}", on_behalf_of=owner.user_id) for n in range(9)]
    for row in decisions:
        row.created_at = now - timedelta(days=1)
    expired = request(expires_at=now - timedelta(hours=1))
    own = request(requester_user_id=owner.user_id)
    async with core.rt.sessionmaker() as session, session.begin():
        session.add_all([*hidden, *decisions, expired, own])
    home = await _call(core, owner, "GET", "/home")
    queue = next(c for c in home["cards"] if c["id"] == "approvals")
    assert queue["count"] == 9
    assert len(queue["items"]) == 5
    auth = owner.auth(org)
    url = "/platform/v1/approvals"
    first = await core.http.get(url, headers=auth, params={"actionable": True, "limit": 5})
    page = first.json()
    assert page["total"] == 9
    assert len(page["items"]) == 5
    second = await core.http.get(
        url, headers=auth, params={"actionable": True, "before": page["next"]}
    )
    assert second.json()["next"] is None
    assert [i["id"] for i in page["items"] + second.json()["items"]] == sorted(
        [a.id for a in decisions], reverse=True
    )
    other = await core.http.get(url, headers=auth, params={"before": hidden[0].id})
    assert other.status_code == 404
    all_rows = (await core.http.get(url, headers=auth)).json()
    assert all_rows["total"] == 11
    assert {i["id"] for i in all_rows["items"] if not i["can_decide"]} == {expired.id, own.id}
    detail = await core.http.get(f"{url}/{decisions[0].id}", headers=auth)
    assert detail.json()["can_decide"] is True
    principal = Principal(
        user_id=owner.user_id,
        org_id=org,
        agent="mcp:test",
        client_id="resana-copilot",
        scope="core.approvals:read",
    )
    tools = core.rt.ai.tools
    batch = await tools.call(principal, "core.list_approvals", {"limit": 5})
    assert batch.status == "ok", batch
    assert batch.result["total"] == 9
    assert batch.result["next"] == page["next"]
    rest = await tools.call(principal, "core.list_approvals", {"before": batch.result["next"]})
    assert rest.result["next"] is None
    assert len(rest.result["items"]) == 4
    denied = await tools.call(principal, "core.list_approvals", {"before": hidden[0].id})
    assert denied.status != "ok"


async def test_approval_queue_matches_individual_permissions(core: Core) -> None:
    owner, org = await _owner(core, "Queue Rules")
    user = owner.user_id
    rows = [
        Approval(
            id=new_id("apv"),
            org_id=org,
            product="core",
            created_at=datetime.now(UTC),
            subject_only=private,
            on_behalf_of=subject,
            approver_ids=ids,
            approver_role=role,
            agent=agent,
            requester_user_id=requester,
        )
        for private, subject, ids, role, agent, requester in [
            (True, "other", [], None, None, user),
            (True, user, [], None, None, None),
            (False, "other", [user], "viewer", None, None),
            (False, user, ["other"], "recruiter", "helper", None),
            (False, user, [], "recruiter", "helper", None),
            (False, user, [], None, "helper", None),
            (False, "other", [], "viewer", None, None),
            (False, "other", [], None, None, user),
            (False, None, [], None, None, None),
        ]
    ]
    async with core.rt.sessionmaker() as session, session.begin():
        session.add_all(rows)
        await session.flush()
        for role in ("owner", "admin", "hiring_manager", "recruiter", "viewer"):
            for decide in (True, False):
                selected = await session.scalars(
                    select(Approval.id).where(
                        Approval.org_id == org,
                        approvals.for_person(user, role, actionable=decide),
                    )
                )
                expected = {
                    a.id
                    for a in rows
                    if (
                        (approvals.may_decide(a, user, role) and a.requester_user_id != user)
                        if decide
                        else approvals.may_see(a, user, role)
                    )
                }
                assert set(selected) == expected


async def test_a_brief_states_only_counts_core_has(
    core: Core, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner, org = await _owner(core, "Brief Owner")
    rule = await _call(core, owner, "POST", "/automations", _rule(ask_first=True), status=201)
    await _call(core, owner, "POST", f"/automations/{rule['id']}/status", {"active": True})
    await _event(core, org, job_id="j", product="core", reason="filled")
    page = await owner.browser.get("/home/brief?lang=en")
    form = {
        "csrf": _csrf(page.text), "org": org, "enabled": "on", "day": WEEK, "at": "07:30",
        "section": ["approvals"], "email": "on", "use_ai": "on",
    }  # fmt: skip
    saved = await owner.browser.post("/home/brief", data=form)
    assert saved.status_code == 303, saved.text[:300]
    model = Model(
        core, monkeypatch, {"summary": "One decision, 1, waits."}, {"summary": "You have 99."}
    )

    async def due() -> Brief:
        async with core.rt.sessionmaker() as session, session.begin():
            await session.execute(
                update(BriefPlan)
                .where(BriefPlan.user_id == owner.user_id)
                .values(next_at=datetime.now(UTC) - timedelta(minutes=1))
            )
        await briefs.tick(core.rt)
        async with core.rt.sessionmaker() as session:
            return (await briefs.recent(session, owner.user_id, org, 1))[0]

    first = await due()
    assert first.summary == "One decision, 1, waits."
    assert first.facts[0]["count"] == 1
    assert "Closed roles" not in str(model.asked[0].messages)  # names stay in Core
    assert owner.email not in str(model.asked[0].messages)
    assert (await due()).summary is None  # an invented number is thrown away
    async with core.rt.sessionmaker() as session:
        titles = select(Notification.title).where(
            Notification.user_id == owner.user_id, Notification.kind == "brief"
        )
        mailed = await session.scalar(
            select(func.count())
            .select_from(Message)
            .where(Message.org_id == org, Message.subject.in_(titles))
        )
    assert mailed == 2
    assert len(await _notes(core, owner.user_id, "brief")) == 2
    stranger, _ = await _owner(core, "Brief Stranger")
    foreign = await stranger.browser.get(f"/home/brief?id={first.id}")
    assert foreign.status_code == 404


async def test_notices_wait_for_quiet_hours_and_the_digest(core: Core) -> None:
    owner, org = await _owner(core, "Quiet Owner")
    page = await owner.browser.get("/account/notifications?lang=en")
    now = datetime.now(zone("Asia/Tehran"))
    form = {
        "csrf": _csrf(page.text), "mode_mention": "now", "mode_automation": "digest",
        "mode_approval_requested": "now", "digest": "daily", "digest_at": "08:00",
        "quiet_from": f"{(now - timedelta(hours=1)):%H}:00",
        "quiet_to": f"{(now + timedelta(hours=2)):%H}:00",
        "quiet_channel": ["email"], "quiet_always": ["approval_requested"],
    }  # fmt: skip
    saved = await owner.browser.post("/account/notifications", data=form)
    assert saved.status_code == 303, saved.text[:300]
    assert "problem" not in saved.headers["location"], saved.headers["location"]

    async def tell(kind: str) -> None:
        async with core.rt.sessionmaker() as session, session.begin():
            await comms.notify_users(
                session, core.rt, org_id=org, product="core", user_ids=[owner.user_id],
                kind=kind, title=f"About {kind}", body=None, link=None,
            )  # fmt: skip

    for kind in ("mention", "automation", "approval_requested"):
        await tell(kind)

    async def mail(kind: str) -> list[Message]:
        async with core.rt.sessionmaker() as session:
            rows = await session.scalars(
                select(Message).where(Message.subject == f"About {kind}", Message.org_id == org)
            )
            return list(rows)

    held = (await mail("mention"))[0]
    assert held.next_attempt_at
    assert held.next_attempt_at > datetime.now(UTC) + timedelta(minutes=30)
    urgent = (await mail("approval_requested"))[0]
    assert urgent.next_attempt_at is None or urgent.next_attempt_at <= datetime.now(UTC)
    assert await mail("automation") == []  # it waits for the summary

    async with core.rt.sessionmaker() as session, session.begin():
        await session.execute(
            update(NotificationPreference)
            .where(NotificationPreference.user_id == owner.user_id)
            .values(next_digest_at=datetime.now(UTC) - timedelta(minutes=1))
        )
    await notices.tick(core.rt)
    await core.deliver_mail()
    texts = [m.get("Text") or "" for m in await core.mailpit.texts_to(owner.email)]
    assert sum("About automation" in t for t in texts) == 1
    note = (await _notes(core, owner.user_id, "automation"))[0]
    assert note.in_digest is False
    bad = await owner.browser.post("/account/notifications?lang=en", data=form | {"digest": "off"})
    assert bad.status_code == 422
    assert "Choose when the summary is sent." in bad.text
    assert 'name="digest" aria-invalid="true" aria-describedby="settings-error"' in bad.text
    delivery = bad.text.split('name="mode_automation"', 1)[1].split("</select>", 1)[0]
    assert 'value="digest" selected' in delivery
    frequency = bad.text.split('name="digest"', 1)[1].split("</select>", 1)[0]
    assert 'value="off" selected' in frequency
    assert 'name="digest_at" value="08:00"' in bad.text
    assert 'name="quiet_always" value="approval_requested" checked' in bad.text


# ---- keys, webhooks, limits -----------------------------------------------------------------------


async def test_an_api_key_opens_only_what_was_picked_in_one_org(core: Core) -> None:
    owner, org = await _owner(core, "Key Owner")
    second = await core.http.post(
        "/platform/v1/orgs", json={"name": "Second workspace"}, headers=owner.auth()
    )
    other = second.json()["id"]
    page = await owner.browser.get("/account/keys?lang=en")
    form = {"csrf": _csrf(page.text), "org": org, "name": "Reporting script", "days": "30"}
    empty = await owner.browser.post("/account/keys", data=form)
    assert empty.status_code == 422
    admin = await owner.browser.post("/account/keys", data=form | {"scope": ["core.admin"]})
    assert admin.status_code == 422
    made = await owner.browser.post(
        "/account/keys", data=form | {"scope": ["core.workspace:read", "core.agents:write"]}
    )
    assert made.status_code == 201, made.text[:300]
    found = re.search(r"rsk_[A-Za-z0-9_-]{30,}", made.text)
    assert found
    key = found.group(0)
    again = await owner.browser.get("/account/keys")
    assert key not in again.text

    async def call(method: str, path: str, where: str | None = org, **more: Any) -> int:
        headers = {"Authorization": f"Bearer {key}"} | ({"X-Resana-Org": where} if where else {})
        answer = await core.http.request(method, "/platform/v1" + path, headers=headers, **more)
        return answer.status_code

    assert await call("GET", "/workspace/home") == 200
    assert await call("GET", "/workspace/home", None) == 400
    assert await call("GET", "/workspace/home", other) == 404
    assert await call("GET", "/me") == 403
    assert await call("GET", "/webhooks") == 403
    assert await call("PUT", "/workspace/ai-guide", json={"version": 0, "voice": "x"}) == 403
    loosened = await call(
        "PUT", "/agents/autonomy-profiles/resana.hire_copilot", json={"mode": "act"}
    )
    assert loosened in (403, 422)
    async with core.rt.sessionmaker() as session:
        row = await session.scalar(select(ApiKey).where(ApiKey.user_id == owner.user_id))
        assert row
        assert key not in (row.token_hash, row.hint)
        assert row.last_used_at
        key_id = row.id
    stranger = await sign_up(core, "Key Stranger")
    csrf = _csrf((await stranger.browser.get("/account/keys")).text)
    taken = await stranger.browser.post(f"/account/keys/{key_id}/revoke", data={"csrf": csrf})
    assert taken.status_code == 404
    csrf = _csrf((await owner.browser.get("/account/keys")).text)
    gone = await owner.browser.post(f"/account/keys/{key_id}/revoke", data={"csrf": csrf})
    assert gone.status_code == 303
    assert await call("GET", "/workspace/home") == 401


async def test_a_key_ends_with_the_membership(core: Core) -> None:
    owner, org = await _owner(core, "Leaving Owner")
    await _call(core, owner, "PUT", "/access", {"rules": {"api_keys": ["recruiter"]}})
    recruiter = await _member(core, owner, org, "recruiter", "Leaving Recruiter")
    page = await recruiter.browser.get("/account/keys")
    made = await recruiter.browser.post(
        "/account/keys",
        data={
            "csrf": _csrf(page.text), "org": org, "name": "My script", "days": "90",
            "scope": "core.workspace:read",
        },
    )  # fmt: skip
    found = re.search(r"rsk_[A-Za-z0-9_-]{30,}", made.text)
    assert found, made.text[:300]
    headers = {"Authorization": f"Bearer {found.group(0)}", "X-Resana-Org": org}
    assert (await core.http.get(W + "/home", headers=headers)).status_code == 200
    await _call(core, owner, "PUT", "/access", {"rules": {"api_keys": []}})
    assert (await core.http.get(W + "/home", headers=headers)).status_code == 403
    await _call(core, owner, "PUT", "/access", {"rules": {"api_keys": ["recruiter"]}})
    async with core.rt.sessionmaker() as session, session.begin():
        member = await session.scalar(
            select(Membership).where(
                Membership.org_id == org, Membership.user_id == recruiter.user_id
            )
        )
        await session.delete(member)
    assert (await core.http.get(W + "/home", headers=headers)).status_code == 404


async def test_webhooks_carry_core_events_and_keep_a_delivery_log(core: Core) -> None:
    owner, org = await _owner(core, "Hook Owner")
    route = f"/orgs/{org}/webhooks"
    page = await owner.browser.get(f"{route}/new?lang=en")
    assert page.status_code == 200
    assert JOB_CLOSED in page.text
    form = {"csrf": _csrf(page.text), "url": "https://127.0.0.1:9/resana", "event": JOB_CLOSED}
    mixed = form | {"event": [JOB_CLOSED, "kadr.job.published"]}
    assert (await owner.browser.post(f"{route}/new", data=mixed)).status_code == 422
    made = await owner.browser.post(f"{route}/new", data=form)
    assert made.status_code == 201, made.text[:400]
    assert "whsec_" in made.text
    await _event(core, org, job_id="j1", product="core", reason="filled")
    async with core.rt.sessionmaker() as session:
        rows = list(
            await session.scalars(
                select(WebhookDelivery)
                .join(
                    WebhookSubscription,
                    WebhookSubscription.id == WebhookDelivery.subscription_id,
                )
                .where(WebhookSubscription.org_id == org)
            )
        )
    assert [r.event_type for r in rows] == [JOB_CLOSED]
    listing = await owner.browser.get(route)
    assert "127.0.0.1:9/resana" in listing.text
    assert "whsec_" not in listing.text
    viewer = await _member(core, owner, org, "viewer", "Hook Viewer")
    assert (await viewer.browser.get(route)).status_code == 403


async def test_an_org_stops_its_ai_and_caps_it(core: Core) -> None:
    owner, org = await _owner(core, "Usage Owner")
    route = f"/orgs/{org}/ai/usage"
    csrf = _csrf((await owner.browser.get(route)).text)
    async with core.rt.sessionmaker() as session, session.begin():
        session.add(
            AiCall(
                id=new_id("aic"), org_id=org, product="kadr", operation="prompt", status="ok",
                model="stand-in", provider="test", prompt_id="kadr/summary", input_tokens=900, output_tokens=200,
                created_at=datetime.now(UTC),
            )
        )  # fmt: skip
    usage = await _call(core, owner, "GET", "/ai-usage?days=7")
    assert (usage["calls"], usage["month_tokens"]) == (1, 1100)
    assert usage["products"][0]["name"] == "kadr"
    await core.rt.ai.gateway.ensure_budget(org, "kadr")
    assert (
        await owner.browser.post(route, data={"csrf": csrf, "monthly_tokens": "5"})
    ).status_code == 422
    capped = await owner.browser.post(route, data={"csrf": csrf, "monthly_tokens": "1000"})
    assert capped.status_code == 303
    with pytest.raises(ProblemError) as stopped:
        await core.rt.ai.gateway.ensure_budget(org, "kadr")
    assert stopped.value.status == 402
    assert stopped.value.extra["unit"] == "org_tokens"
    await owner.browser.post(route, data={"csrf": csrf, "monthly_tokens": "", "paused": "on"})
    with pytest.raises(ProblemError) as off:
        await core.rt.ai.gateway.ensure_budget(org, "kadr")
    assert off.value.code == "ai_paused"
    other, peer = await _owner(core, "Usage Peer")
    await core.rt.ai.gateway.ensure_budget(peer, "kadr")
    assert (await other.browser.get(route)).status_code == 404


# ---- search, prompts, access, moving a setup -------------------------------------------------------


async def test_search_and_prompts_show_what_the_person_may_open(core: Core) -> None:
    owner, org = await _owner(core, "Search Owner")
    viewer = await _member(core, owner, org, "viewer", "Search Viewer")
    await _call(core, owner, "POST", "/automations", _rule(name="Zirak alerts"), status=201)
    first = await _call(
        core, owner, "POST", "/prompts",
        {"title": "Zirak outreach", "text": "Write to {name}", "shared": True}, 201,
    )  # fmt: skip
    await _call(
        core, owner, "POST", "/prompts",
        {"title": "Zirak private", "text": "Only for me", "shared": False}, 201,
    )  # fmt: skip
    mine = await _call(core, owner, "GET", "/search?q=zirak")
    assert len(mine["groups"]["prompts"]) == 2
    assert len(mine["groups"]["automations"]) == 1
    theirs = await _call(core, viewer, "GET", "/search?q=zirak")
    assert [p["title"] for p in theirs["groups"]["prompts"]] == ["Zirak outreach"]
    assert "automations" not in theirs["groups"]
    assert "candidates" not in theirs["groups"]
    # a percent sign is text, not a wildcard
    assert not any((await _call(core, owner, "GET", "/search?q=%25%25"))["groups"].values())
    outsider, _ = await _owner(core, "Search Outsider")
    assert not any((await _call(core, outsider, "GET", "/search?q=zirak"))["groups"].values())

    path = f"/prompts/{first['id']}"
    edited = {"title": "Zirak outreach", "text": "Write kindly to {name}", "shared": True}
    second = await _call(core, owner, "PUT", path, edited | {"version": 1})
    assert second["version"] == 2
    await _call(core, owner, "PUT", path, edited | {"text": "Lost edit", "version": 1}, 409)
    await _call(core, viewer, "PUT", path, edited | {"version": 2}, 403)
    route = f"/orgs/{org}/prompts/{first['id']}"
    csrf = _csrf((await owner.browser.get(route)).text)
    back = await owner.browser.post(route, data={"csrf": csrf, "do": "use", "use": "1"})
    assert back.status_code == 303, back.text[:300]
    now = (await _call(core, owner, "GET", "/prompts"))["items"]
    assert next(p for p in now if p["id"] == first["id"])["text"] == "Write to {name}"


async def test_access_rules_open_an_area_within_bounds(core: Core) -> None:
    owner, org = await _owner(core, "Access Owner")
    recruiter = await _member(core, owner, org, "recruiter", "Access Recruiter")
    await _call(core, recruiter, "GET", "/automations", status=403)
    assert (await recruiter.browser.get(f"/orgs/{org}/automations")).status_code == 403
    await _call(core, recruiter, "PUT", "/access", {"rules": {"automations": ["recruiter"]}}, 403)
    await _call(core, owner, "PUT", "/access", {"rules": {"automations": ["viewer"]}}, 422)
    await _call(core, owner, "PUT", "/access", {"rules": {"billing": ["recruiter"]}}, 422)
    await _call(core, owner, "PUT", "/access", {"rules": {"automations": ["recruiter"]}})
    await _call(core, recruiter, "GET", "/automations")
    assert (await recruiter.browser.get(f"/orgs/{org}/automations")).status_code == 200
    # managers always keep every area
    kept = await _call(core, owner, "PUT", "/access", {"rules": {"agents": []}})
    assert kept["areas"]["agents"]["roles"] == ["owner", "admin"]


async def test_a_setup_moves_to_another_org(core: Core) -> None:
    owner, _ = await _owner(core, "Export Owner")
    await _call(core, owner, "PUT", "/ai-guide", {"version": 0, "voice": "Plain words"})
    agent = await _call(
        core, owner, "POST", "/agents",
        {"name": "Note writer", "instructions": "Write a short note.", "tools": ["core.my_work"]},
        201,
    )  # fmt: skip
    act = [{"type": "agent", "agent": agent["id"], "message": "Write the note"}]
    await _call(core, owner, "POST", "/automations", _rule(actions=act), status=201)
    await _call(
        core, owner, "POST", "/prompts",
        {"title": "Private one", "text": "Keep this here", "shared": False}, 201,
    )  # fmt: skip
    setup = await _call(core, owner, "GET", "/export")
    text = json.dumps(setup)
    assert owner.email not in text
    assert "Keep this here" not in text

    heir, target = await _owner(core, "Import Owner")
    route = f"/orgs/{target}/transfer/import"
    csrf = _csrf((await heir.browser.get(f"/orgs/{target}/transfer")).text)
    setup["automations"].append({"name": "Broken", "trigger": {"type": "event", "event": "no"}})

    async def count() -> tuple[int, int]:
        async with core.rt.sessionmaker() as session:
            return (
                int(
                    await session.scalar(select(func.count()).where(Automation.org_id == target))
                    or 0
                ),
                int(
                    await session.scalar(select(func.count()).where(OrgAgent.org_id == target)) or 0
                ),
            )

    form = {"csrf": csrf, "data": json.dumps(setup), "do": "preview"}
    preview = await heir.browser.post(route, data=form)
    assert preview.status_code == 200, preview.text[:300]
    assert "Broken" in preview.text
    assert await count() == (0, 0)
    done = await heir.browser.post(route, data=form | {"do": "apply"})
    assert done.status_code == 200
    assert await count() == (1, 1)
    async with core.rt.sessionmaker() as session:
        rule = await session.scalar(select(Automation).where(Automation.org_id == target))
        made = await session.scalar(select(OrgAgent).where(OrgAgent.org_id == target))
        assert rule
        assert made
        assert (rule.status, made.status) == ("paused", "paused")
        assert rule.owner_id == heir.user_id
        assert rule.spec["actions"][0]["agent"] == org_agents.ref(made)
    junk = await heir.browser.post(route, data=form | {"data": "[1]"})
    assert junk.status_code == 422


async def test_every_page_opens_in_both_languages(core: Core) -> None:
    owner, org = await _owner(core, "Page Owner")
    pages = ["/home", "/home/brief", "/search?q=page", "/account/keys", "/account/notifications"]
    pages += [
        f"/orgs/{org}/{p}"
        for p in (
            "ai", "ai/usage", "automations", "automations/new", "agents", "agents/new", "prompts",
            "prompts/new", "webhooks", "webhooks/new", "health", "access", "transfer",
        )
    ]  # fmt: skip
    for path in pages:
        joint = "&" if "?" in path else "?"
        for lang, direction in (("fa", "rtl"), ("en", "ltr")):
            page = await owner.browser.get(f"{path}{joint}lang={lang}")
            assert page.status_code == 200, (path, page.text[:300])
            assert f'dir="{direction}"' in page.text, path
            assert "Undefined" not in page.text, path
            assert "<style" not in page.text, path
            assert "style=" not in re.sub(r"<svg.*?</svg>", "", page.text, flags=re.DOTALL), path
    anonymous = await core.http.get(f"/orgs/{org}/automations", follow_redirects=False)
    assert anonymous.status_code in (302, 303)


async def test_health_counts_what_failed(core: Core) -> None:
    owner, _org = await _owner(core, "Health Owner")
    report = await _call(core, owner, "GET", "/health")
    assert report["items"]
    assert {i["state"] for i in report["items"]} <= {
        "ok",
        "partial",
        "failing",
        "missing",
        "paused",
        "unused",
    }


async def test_an_agent_proposes_a_rule_and_cannot_switch_it_on(core: Core) -> None:
    """Through the MCP tools: saved paused, under the person's own role."""
    owner, org = await _owner(core, "Proposal Owner")
    viewer = await _member(core, owner, org, "viewer", "Proposal Viewer")

    def acting(person: Person) -> Principal:
        return Principal(
            user_id=person.user_id, org_id=org, agent="mcp:test", client_id="resana-copilot",
            scope="core.workspace:write core.workspace:read",
        )  # fmt: skip

    made = await core.rt.ai.tools.call(acting(owner), "core.propose_automation", _rule())
    assert made.status == "ok", made
    assert made.result["status"] == "paused"
    refused = await core.rt.ai.tools.call(acting(viewer), "core.propose_automation", _rule())
    assert refused.status != "ok"
    found = await core.rt.ai.tools.call(acting(owner), "core.search_workspace", {"q": "closed"})
    assert found.result["groups"]["automations"][0]["id"] == made.result["id"]
    unseen = await core.rt.ai.tools.call(acting(viewer), "core.search_workspace", {"q": "closed"})
    assert "automations" not in unseen.result["groups"]
    waiting = await core.rt.ai.tools.call(acting(owner), "core.my_work", {})
    assert waiting.status == "ok", waiting
    await _call(core, owner, "PUT", "/ai-guide", {"version": 0, "voice": "Plain words"})
    guide = await core.rt.ai.tools.call(acting(viewer), "core.company_guide", {})
    assert guide.result["voice"] == "Plain words", guide
