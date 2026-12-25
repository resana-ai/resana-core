"""A guided booking is bound to the user's own completed search and slot read."""

from typing import Any
from uuid import uuid4

import pytest
from harness import Core, Person, new_org
from test_agents_api import V1, _team

from resana_core.agents.mentoring import REQUEST, SEARCH, TIMES
from resana_core.models import AgentRun

pytestmark = pytest.mark.integration
RUNS = f"{V1}/agents/runs"


async def _completed(core: Core, rid: str, tool: str, result: dict[str, Any]) -> None:
    """Store a fixed tool response to isolate the API's provenance checks."""
    async with core.rt.sessionmaker() as session, session.begin():
        run = await session.get(AgentRun, rid)
        assert run
        assert run.private
        run.status = "succeeded"
        run.output = {"results": [{"tool": tool, "status": "ok", "result": result}]}


async def test_mentor_choice_requires_personal_current_evidence(core: Core) -> None:
    owner, org, (person,) = await _team(core, "employee")
    other_org = await new_org(core, person, f"Other {uuid4().hex[:6]}")

    async def post(
        task: str, args: dict[str, str], actor: Person = person, team: str = org, **extra: Any
    ) -> Any:
        body = {"agent": "resana.talent_copilot", "playbook": task, "inputs": args, **extra}
        return await core.http.post(RUNS, json=body, headers=actor.auth(team))

    topic = {"topic": "درخواست راهنمایی"}
    assert (await post(SEARCH, topic, message="unrelated")).status_code == 422
    assert (await post(SEARCH, {"topic": " "}, locale="fa")).status_code == 422
    search = await post(SEARCH, topic)
    assert search.status_code == 201
    rid = search.json()["id"]
    offer = str(uuid4())
    pick = {"from_run": rid, "offering_id": offer}
    assert (await post(TIMES, pick)).status_code == 422
    choice = {"offering_id": offer, "type": "session_1on1"}
    for entries in (0, [{**choice, "type": "short_question"}], []):
        await _completed(core, rid, "tajrobe.find_mentors", {"mentors": [{"offerings": entries}]})
        assert (await post(TIMES, pick)).status_code == 422
    await _completed(core, rid, "tajrobe.find_mentors", {"mentors": [{"offerings": [choice]}]})
    assert (await post(TIMES, pick, actor=owner)).status_code == 422
    assert (await post(TIMES, pick, team=other_org)).status_code == 422
    times = await post(TIMES, pick)
    assert times.status_code == 201
    tid = times.json()["id"]
    day = {"day": "2030-04-06", "utc_offset": "+03:30", "times": ["13:30"]}
    slots = {"offering_id": offer, "timezone": "Asia/Tehran", "days": [day]}
    await _completed(core, tid, "tajrobe.get_mentor_slots", slots)
    ask = {
        "from_run": tid,
        "offering_id": offer,
        "start": "2030-04-06T13:30+03:30",
        "goal": "Prepare a roadmap",
    }
    for patch in (
        {"from_run": rid},
        {"offering_id": str(uuid4())},
        {"goal": "tiny"},
        {"start": "2030-04-06T13:30"},
        {"start": "2030-04-06T13:30+04:30"},
        {"start": "2030-04-06T13:31+03:30"},
        {"price": "0"},
    ):
        assert (await post(REQUEST, {**ask, **patch})).status_code == 422
    assert (await post(REQUEST, ask, actor=owner)).status_code == 422
    pending = await post(REQUEST, ask, autonomy="autonomous_within_limits")
    assert pending.status_code == 201
    assert pending.json()["autonomy"] == "act_with_approval"
    assert (
        await core.http.post(
            f"{RUNS}/{pending.json()['id']}/messages",
            json={"content": "switch mentor"},
            headers=person.auth(org),
        )
    ).status_code == 409
