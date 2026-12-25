"""A correction may arrive between a model request and its result, or just before finish."""

from typing import Any

import pytest
from harness import Core, Person
from test_agent_runtime import V1, _calls, _person, _run, _scripted, _start, _tool_calls
from test_agents_api import _team

from resana_core.agents.runtime import AgentWorker
from resana_core.errors import ProblemError

pytestmark = pytest.mark.integration


async def _send(core: Core, person: Person, run_id: str, message: str) -> dict[str, Any]:
    response = await core.http.post(
        f"{V1}/agents/runs/{run_id}/messages",
        json={"content": message},
        headers=person.auth(),
    )
    assert response.status_code == 201, response.text
    return dict(response.json()["run"])


async def test_followup_starts_without_the_previous_answer_or_error(
    core: Core, testprod: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent = AgentWorker(core.rt, worker_id="followup")
    person = await _person(core, "Follow-up owner")

    def answer(n: int) -> dict[str, Any]:
        if n == 1:
            raise ProblemError(429, "rate_limited", "Request limit reached")
        return {"content": "first answer" if n == 0 else "latest answer"}

    _scripted(core, monkeypatch, answer)
    run_id = (await _start(core, person, message="First question"))["id"]
    assert await agent.claim() == run_id
    await agent.drive(run_id)
    assert (await _run(core, person, run_id))["output"] == {"answer": "first answer"}
    queued = await _send(core, person, run_id, "Follow-up")
    assert queued["status"] == "queued"
    assert queued["output"] is None
    assert await agent.claim() == run_id
    await agent.drive(run_id)
    failed = await _run(core, person, run_id)
    assert failed["status"] == "failed"
    assert failed["error"]
    assert failed["output"] is None
    queued = await _send(core, person, run_id, "Try my follow-up again")
    assert queued["error"] is None
    assert await agent.claim() == run_id
    await agent.drive(run_id)
    done = await _run(core, person, run_id)
    assert done["status"] == "succeeded"
    assert done["output"] == {"answer": "latest answer"}
    assert done["error"] is None
    assert [s["payload"]["content"] for s in done["step_list"] if s["kind"] == "assistant"] == [
        "first answer",
        "latest answer",
    ]


@pytest.mark.anyio
@pytest.mark.parametrize("first", ["proposal", "answer", "error"])
async def test_correction_during_inference_takes_precedence_over_a_late_response(
    core: Core, testprod: str, monkeypatch: pytest.MonkeyPatch, first: str
) -> None:
    agent = AgentWorker(core.rt, worker_id="correction")
    person = await _person(core, "Change of plan")
    run_id = (await _start(core, person, message="Prepare the offer"))["id"]
    correction = "Stop. Do not submit an offer. Just acknowledge."

    def answer(n: int) -> dict[str, Any]:
        if n:
            return {"content": "Understood"}
        if first == "error":
            raise ProblemError(429, "rate_limited", "Request limit reached")
        if first == "answer":
            return {"content": "obsolete answer"}
        return _calls(
            "testprod__send_offer", {"job_id": "job_1", "candidate": "Mina", "salary": 420000000}
        )

    asked = _scripted(core, monkeypatch, answer)
    original = core.rt.ai.gateway.chat

    async def interrupt(*args: Any, **kwargs: Any) -> Any:
        if not asked:
            sent = await _send(core, person, run_id, correction)
            assert sent["status"] == "running"
        return await original(*args, **kwargs)

    monkeypatch.setattr(core.rt.ai.gateway, "chat", interrupt)
    assert await agent.claim() == run_id
    await agent.drive(run_id)
    done = await _run(core, person, run_id)
    assert done["status"] == "succeeded"
    assert done["output"] == {"answer": "Understood"}
    assert len(asked) == 2
    assert correction in str(asked[1].messages)
    assert "obsolete answer" not in str(done["step_list"])
    assert not done["pending_approvals"]
    assert await _tool_calls(core, run_id) == []


async def test_a_message_accepted_before_finish_is_not_stranded(
    core: Core, testprod: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent = AgentWorker(core.rt, worker_id="finish")
    person = await _person(core, "Two questions")
    run_id = (await _start(core, person, message="First question"))["id"]
    asked = _scripted(core, monkeypatch, lambda n: {"content": f"Answer {n + 1}"})
    assert await agent.claim() == run_id
    assert await agent._turn(run_id)
    before, definition = await agent._load(run_id)
    sent = await _send(core, person, run_id, "Second question")
    assert sent["status"] == "running"
    assert await agent._advance(before, definition)
    await agent.drive(run_id)
    done = await _run(core, person, run_id)
    assert done["status"] == "succeeded"
    assert done["output"] == {"answer": "Answer 2"}
    assert len(asked) == 2
    assert "Second question" in str(asked[1].messages)
    assert [s["payload"]["status"] for s in done["step_list"] if s["kind"] == "status"] == [
        "succeeded"
    ]


async def test_team_history_does_not_delegate_a_colleagues_copilot(core: Core) -> None:
    owner, org, (recruiter,) = await _team(core, "recruiter")
    runs = f"{V1}/agents/runs"
    created = await core.http.post(
        runs,
        json={"agent": "resana.hire_copilot", "message": "Plan today's work"},
        headers=recruiter.auth(org),
    )
    assert created.status_code == 201
    run_id = created.json()["id"]
    shared = await core.http.get(f"{runs}/{run_id}", headers=owner.auth(org))
    assert shared.status_code == 200
    for only in (False, True):
        reply = await core.http.post(
            f"{runs}/{run_id}/messages",
            json={"content": "Include a handover", "answer_only": only},
            headers=owner.auth(org),
        )
        assert reply.status_code == 403
    before = await _run(core, recruiter, run_id)
    assert before["steps"] == shared.json()["steps"]
    assert "Include a handover" not in str(before["step_list"])
    after = await _send(core, recruiter, run_id, "Include a handover")
    assert after["steps"] == before["steps"] + 1
