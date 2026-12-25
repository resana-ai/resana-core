"""A personal organization agent may be scheduled without sharing the conversation."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from harness import Core, Person
from sqlalchemy import select
from test_agent_runtime import V1
from test_agents_api import _team
from test_workspace import WEEK, _call

from resana_core.kit.events import CloudEvent
from resana_core.models import AgentRun, Notification, OrgAgent, OrgEvent, OutboxEvent
from resana_core.services import org_agents
from resana_core.workers import events

pytestmark = pytest.mark.integration


def agenda_review(task: str, *, shared: bool = False) -> dict[str, object]:
    return {
        "name": "Interview reminder",
        "purpose": "Read the next meeting on my calendar",
        "instructions": "Read core.my_work once with section meetings. Answer only the requested time.",
        "tools": ["core.my_work"],
        "autonomy": "observe",
        "shared": shared,
        "limits": {"max_tool_calls": 1, "max_steps": 2},
        "schedule": {"days": WEEK, "at": "09:00"},
        "task": task,
    }


async def scheduled_run(core: Core, person: Person, message: str) -> tuple[str, str]:
    """Make exactly one slot due and let competing schedulers claim it."""
    created = await _call(core, person, "POST", "/agents", agenda_review(message), 201)
    name = created["id"]
    agent_id = name.removeprefix(org_agents.PREFIX)
    async with core.rt.sessionmaker() as session, session.begin():
        saved = await session.get_one(OrgAgent, agent_id, with_for_update=True)
        assert saved.owner_id == person.user_id
        assert saved.org_id == person.org_id
        assert not saved.shared
        assert saved.status == "active"
        assert saved.next_run_at
        saved.next_run_at = datetime.now(UTC) - timedelta(minutes=1)
    picked = await asyncio.gather(org_agents.tick(core.rt), org_agents.tick(core.rt))
    assert sorted(picked) == [0, 1]
    async with core.rt.sessionmaker() as session:
        saved = await session.get_one(OrgAgent, agent_id)
        assert saved.next_run_at
        assert saved.next_run_at > datetime.now(UTC)
        runs = await session.scalars(
            select(AgentRun).where(AgentRun.agent == name, AgentRun.org_id == person.org_id)
        )
        (run,) = runs.all()
        assert run.kind == "schedule"
        assert run.requested_by == run.on_behalf_of == person.user_id
        assert run.private
        assert run.input["message"] == message
        return name, run.id


async def check_personal_completion(core: Core, author: Person, rid: str) -> None:
    """Consume the actual completion event twice. Only the owner's inbox should change."""
    async with core.rt.sessionmaker() as session:
        query = select(OutboxEvent).where(
            OutboxEvent.key == rid,
            OutboxEvent.payload["type"].astext == "core.agent.run_completed",
        )
        (record,) = (await session.scalars(query)).all()
        topic, payload = record.topic, CloudEvent.model_validate(record.payload)
        assert payload.data["subject_only"] is True
        assert payload.data["on_behalf_of"] == author.user_id
        assert payload.tenantid == author.org_id
    for _ in range(2):
        await events.handle(core.rt, topic, payload)
    async with core.rt.sessionmaker() as session:
        assert await session.get(OrgEvent, payload.id) is None
        notes = await session.scalars(
            select(Notification).where(
                Notification.kind == "agent_run",
                Notification.link.contains(rid, autoescape=True),
            )
        )
        (notice,) = notes.all()
        assert notice.user_id == author.user_id
        assert notice.org_id == author.org_id
        run = await session.get_one(AgentRun, rid)
        if run.status == "succeeded":
            assert notice.body == run.output["answer"][:600]


async def test_private_agent_schedule_stays_private_after_the_definition_is_shared(
    core: Core,
) -> None:
    manager, org, (author,) = await _team(core, "admin")
    try:
        prompt = "Private schedule instructions"
        name, rid = await scheduled_run(core, author, prompt)
        endpoint = f"{V1}/agents/runs"
        mine = await core.http.get(f"{endpoint}/{rid}", headers=author.auth(org))
        assert mine.status_code == 200
        assert mine.json()["input"]["message"] == prompt
        shared = agenda_review("Find the next meeting", shared=True)
        await _call(core, author, "PUT", f"/agents/{name}", shared)
        for path in ("agents/runs", "copilot/runs"):
            hidden = await core.http.get(f"{V1}/{path}/{rid}", headers=manager.auth(org))
            assert hidden.status_code == 404
            assert prompt not in hidden.text
        all_runs = await core.http.get(endpoint, headers=manager.auth(org))
        assert all_runs.status_code == 200
        assert rid not in all_runs.text
        async with core.rt.sessionmaker() as session:
            assert not await org_agents.runs_of(session, org, name, manager.user_id, "owner")
        public = await core.http.post(
            endpoint,
            json={"agent": name, "message": "Check my next interview"},
            headers=author.auth(org),
        )
        assert public.status_code == 201
        seen = await core.http.get(f"{endpoint}/{public.json()['id']}", headers=manager.auth(org))
        assert seen.status_code == 200
        for run_id in (rid, public.json()["id"]):
            cancelled = await core.http.post(
                f"{endpoint}/{run_id}/cancel", headers=author.auth(org)
            )
            assert cancelled.status_code == 200
            assert cancelled.json()["status"] == "cancelled"
        await check_personal_completion(core, author, rid)
        await _call(core, author, "POST", f"/agents/{name}/status", {"active": False})
        assert await org_agents.tick(core.rt) == 0
    finally:
        await manager.browser.aclose()
        await author.browser.aclose()
