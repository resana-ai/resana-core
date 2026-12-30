"""Core's agent runtime driving real runs: playbooks whose steps go through the MCP gateway to the
test product's real MCP server, approvals that pause and resume a run, the SSE stream, cancelling,
budgets checked against the run's real usage rows, and crash recovery with real ``resana-core
agents`` processes, one of which is killed with SIGKILL in the middle of an outward call.

Tests marked ``llm`` let a real free model drive the loop and are skipped without an OpenRouter
key (``OPENROUTER_API_KEY``).
"""

import asyncio
import contextlib
import json
import os
import secrets
import signal
import sys
from collections.abc import AsyncIterator, Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from harness import Core, Person, authorize, free_port, new_org, sign_up
from mcp.types import CallToolResult, TextContent
from prometheus_client import REGISTRY
from sqlalchemy import func, select

from resana_core.agents import approvals
from resana_core.agents.runtime import ASK_NOW, IDLE_NOTE, IDLE_TURNS, AgentWorker, LeaseLostError
from resana_core.ai.router import ChatRequest, ChatResult, ModelRouter
from resana_core.ai.router import Usage as ModelUsage
from resana_core.errors import ProblemError
from resana_core.i18n import Translator
from resana_core.mcp import gateway as gateway_module
from resana_core.mcp.federation import Federation, ResultUnknownError
from resana_core.mcp.gateway import Principal
from resana_core.mcp.settled import SAID_NO, SAID_YES
from resana_core.models import (
    AgentRun,
    AgentStep,
    AgentToolCall,
    AiCall,
    Approval,
    Invitation,
    LedgerEntry,
    Notification,
    OutboxEvent,
)

pytestmark = pytest.mark.integration

V1 = "/platform/v1"
AGENT = "testprod.offer_bot"
needs_key = pytest.mark.skipif(
    not os.environ.get("OPENROUTER_API_KEY"), reason="no OpenRouter key in the environment"
)


@pytest.fixture
async def worker(core: Core, testprod: str) -> AsyncIterator[AgentWorker]:
    """An agent worker inside the test process, for the tests that do not kill one."""
    agent = AgentWorker(core.rt, worker_id=f"test-{secrets.token_hex(3)}", concurrency=2)
    stop = asyncio.Event()
    task = asyncio.create_task(agent.run(stop))
    yield agent
    stop.set()
    await asyncio.wait_for(task, 60)


async def _person(core: Core, name: str) -> Person:
    person = await sign_up(core, name)
    await new_org(core, person, f"{name} {secrets.token_hex(3)}")
    return person


async def _start(
    core: Core,
    person: Person,
    *,
    playbook: str | None = None,
    inputs: dict[str, Any] | None = None,
    message: str | None = None,
    budget: dict[str, Any] | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {"agent": AGENT}
    if playbook:
        body["playbook"] = playbook
    if inputs:
        body["inputs"] = inputs
    if message:
        body["message"] = message
    if budget:
        body["budget"] = budget
    response = await core.http.post(f"{V1}/agents/runs", json=body, headers=person.auth())
    assert response.status_code == 201, response.text
    return dict(response.json())


async def _run(core: Core, person: Person, run_id: str) -> dict[str, Any]:
    response = await core.http.get(f"{V1}/agents/runs/{run_id}", headers=person.auth())
    assert response.status_code == 200, response.text
    return dict(response.json())


async def _until(
    core: Core, person: Person, run_id: str, statuses: set[str], seconds: float = 60
) -> dict[str, Any]:
    deadline = asyncio.get_running_loop().time() + seconds
    while True:
        run = await _run(core, person, run_id)
        if run["status"] in statuses:
            return run
        assert asyncio.get_running_loop().time() < deadline, run
        await asyncio.sleep(0.2)


async def _stream(
    core: Core, person: Person, run_id: str, after: int | None = None
) -> tuple[list[dict[str, Any]], str]:
    """Read the run's server-sent events until ``end``: its steps and the status it ended in."""
    headers = person.auth()
    if after is not None:
        headers["Last-Event-ID"] = str(after)
    steps: list[dict[str, Any]] = []
    event = ""
    async with (
        asyncio.timeout(120),
        core.http.stream("GET", f"{V1}/agents/runs/{run_id}/stream", headers=headers) as response,
    ):
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        async for line in response.aiter_lines():
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: ") and event == "step":
                steps.append(json.loads(line[6:]))
            elif line.startswith("data: ") and event == "end":
                return steps, str(json.loads(line[6:])["status"])
    raise AssertionError("the stream ended without an end event")


async def _decide(core: Core, person: Person, approval_id: str, **body: Any) -> dict[str, Any]:
    response = await core.http.post(
        f"{V1}/approvals/{approval_id}/decision", json=body, headers=person.auth()
    )
    assert response.status_code == 200, response.text
    return dict(response.json())


async def _offers(core: Core, person: Person) -> list[dict[str, Any]]:
    """The offers the test product holds for the person's organisation, asked through the gateway
    the way any MCP client asks."""
    assert person.org_id
    principal = Principal(
        user_id=person.user_id, org_id=person.org_id, agent=AGENT, client_id="kadr-web"
    )
    outcome = await core.rt.ai.tools.call(principal, "testprod.list_offers", {})
    assert outcome.status == "ok", outcome
    return list(outcome.result["offers"])


async def _tool_calls(core: Core, run_id: str) -> list[AgentToolCall]:
    async with core.rt.sessionmaker() as session:
        rows = await session.scalars(
            select(AgentToolCall)
            .where(AgentToolCall.run_id == run_id)
            .order_by(AgentToolCall.created_at)
        )
        return list(rows.all())


async def _events(core: Core, event_type: str, key: str) -> list[dict[str, Any]]:
    async with core.rt.sessionmaker() as session:
        rows = (
            await session.scalars(
                select(OutboxEvent).where(OutboxEvent.key == key).order_by(OutboxEvent.id)
            )
        ).all()
    return [dict(r.payload["data"]) for r in rows if r.payload.get("type") == event_type]


COUNTED = (
    ("core_agent_tool_calls_total", "read", "ok"),
    ("core_agent_tool_calls_total", "outward", "pending_approval"),
    ("core_agent_tool_calls_total", "outward", "ok"),
    ("core_mcp_tool_calls_total", "testprod", "ok"),
    ("core_mcp_tool_calls_total", "testprod", "pending_approval"),
)


def _sample(name: str, first: str, second: str) -> float:
    labels = (
        {"tool_class": first, "decision": second}
        if name == "core_agent_tool_calls_total"
        else {"product": first, "outcome": second}
    )
    return REGISTRY.get_sample_value(name, labels) or 0.0


async def test_a_playbook_reads_waits_for_approval_streams_and_finishes(
    core: Core, worker: AgentWorker
) -> None:
    person = await _person(core, "Playbook Owner")
    inputs = {"job_id": "job_backend", "candidate": "Sara Rahimi", "salary": 900}
    counted = {key: _sample(*key) for key in COUNTED}
    run = await _start(core, person, playbook="send_offer", inputs=inputs)
    assert (run["status"], run["agent"], run["executor"]) == ("queued", AGENT, "core")

    steps, end = await _stream(core, person, run["id"])
    assert end == "awaiting_approval"
    panel_url = f"{V1}/copilot/runs/{run['id']}"
    pending = await core.http.get(panel_url, headers=person.auth())
    assert pending.status_code == 200
    assert pending.json()["stop_reason"] == "approval_required"
    assert pending.json()["steps"][0]["status"] == "ok"
    assert pending.json()["steps"][1]["stop_reason"] == "approval_required"
    assert "aud" not in pending.text
    assert [s["kind"] for s in steps] == ["assistant", "tool_result", "tool_result", "status"]
    plan = steps[0]["payload"]
    assert plan["source"] == "plan"
    seq = steps[0]["seq"]
    assert [c["id"] for c in plan["tool_calls"]] == [f"{seq}:0", f"{seq}:1", f"{seq}:2"]
    # {salary} alone keeps the input's type, so the product gets an integer
    assert plan["tool_calls"][1]["arguments"] == inputs
    jobs, offer = steps[1]["payload"], steps[2]["payload"]
    assert (jobs["tool"], jobs["status"]) == ("testprod.list_jobs", "ok")
    token = jobs["outcome"]["result"]["token"]
    assert token["aud"] == ["testprod"]
    assert token["act"]["run"] == run["id"]
    assert token["act"]["agent"] == AGENT
    assert (offer["tool"], offer["status"]) == ("testprod.send_offer", "pending_approval")
    approval_id = offer["approval_id"]

    waiting = await _run(core, person, run["id"])
    assert waiting["status"] == "awaiting_approval"
    assert waiting["pending_approvals"] == [approval_id]
    seen = (await core.http.get(f"{V1}/approvals/{approval_id}", headers=person.auth())).json()
    assert (seen["action"], seen["run_id"], seen["tool_class"]) == (
        "testprod.send_offer",
        run["id"],
        "outward",
    )
    assert seen["payload"] == inputs
    assert await _offers(core, person) == []  # nothing went out before the decision

    await _decide(core, person, approval_id, decision="approve", edits={"salary": 950})
    more, end = await _stream(core, person, run["id"], after=steps[-1]["seq"])
    assert end == "succeeded"
    results = [s["payload"] for s in more if s["kind"] == "tool_result"]
    assert [(r["tool"], r["status"]) for r in results] == [
        ("testprod.send_offer", "ok"),
        ("testprod.list_offers", "ok"),
    ]
    assert results[0]["outcome"]["result"]["offer"]["salary"] == 950  # the approved edit
    assert results[0]["outcome"]["message"].startswith("a person approved this call")
    async with core.rt.sessionmaker() as session:
        notices = (
            await session.scalars(
                select(Notification).where(Notification.link.contains(approval_id))
            )
        ).all()
    assert notices
    assert all(n.read_at for n in notices)  # nothing waits any more

    done = await _run(core, person, run["id"])
    assert [r["status"] for r in done["output"]["results"]] == ["ok", "ok", "ok"]
    complete = (await core.http.get(panel_url, headers=person.auth())).json()
    assert complete["status"] == "done"
    assert complete["stop_reason"] is None
    assert all(s["status"] == "ok" and s["stop_reason"] is None for s in complete["steps"])
    assert done["usage"]["tool_calls"] == 3
    assert done["usage"]["model_calls"] == 0
    offers = await _offers(core, person)
    assert [(o["candidate"], o["salary"]) for o in offers] == [("Sara Rahimi", 950)]

    calls = await _tool_calls(core, run["id"])
    assert [c.idempotency_key for c in calls] == [f"{run['id']}:{seq}:{n}" for n in range(3)]
    assert [c.status for c in calls] == ["executed"] * 3
    assert calls[1].approval_id == approval_id
    async with core.rt.sessionmaker() as session:
        ledger = (
            await session.scalars(select(LedgerEntry).where(LedgerEntry.run_id == run["id"]))
        ).all()
        approval = await session.get(Approval, approval_id)
    assert [(e.action, e.tool_class, e.approval_id) for e in ledger] == [
        ("testprod.send_offer", "outward", approval_id)
    ]
    assert approval is not None
    assert approval.outcome == "executed"
    completed = await _events(core, "core.agent.run_completed", run["id"])
    assert [(e["status"], e["agent"]) for e in completed] == [("succeeded", AGENT)]
    assert "Sara" not in json.dumps(completed)  # events carry ids, not personal data
    # what the metrics endpoint shows: the run's four calls, one of them held for a person, and
    # the gateway's calls of both (the test's own two list_offers are not the agent's)
    assert {key: _sample(*key) - counted[key] for key in COUNTED} == {
        ("core_agent_tool_calls_total", "read", "ok"): 2,
        ("core_agent_tool_calls_total", "outward", "pending_approval"): 1,
        ("core_agent_tool_calls_total", "outward", "ok"): 1,
        ("core_mcp_tool_calls_total", "testprod", "ok"): 5,
        ("core_mcp_tool_calls_total", "testprod", "pending_approval"): 1,
    }
    assert REGISTRY.get_sample_value("core_mcp_product_up", {"product": "testprod"}) == 1


async def test_silence_is_not_a_yes(core: Core, worker: AgentWorker) -> None:
    """Nobody is there, as in a scheduled run: the approval runs out and nothing is sent."""
    person = await _person(core, "Away Owner")
    inputs = {"job_id": "job_backend", "candidate": "Mina Karimi", "salary": 800}
    run = await _start(core, person, playbook="send_offer", inputs=inputs)
    waiting = await _until(core, person, run["id"], {"awaiting_approval"})
    async with core.rt.sessionmaker() as session, session.begin():
        approval = await session.get(Approval, waiting["pending_approvals"][0])
        assert approval is not None
        approval.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    async with core.rt.sessionmaker() as session:
        assert await approvals.expire_due(session, core.rt.settings) >= 1
        await session.commit()
    done = await _until(core, person, run["id"], {"cancelled", "failed", "succeeded"})
    assert done["status"] != "succeeded"
    assert "nobody decided in time" in done["output"]["results"][1]["message"]
    assert await _offers(core, person) == []


async def test_a_rejected_step_ends_the_playbook_without_acting(
    core: Core, worker: AgentWorker
) -> None:
    person = await _person(core, "Rejecting Owner")
    inputs = {"job_id": "job_support", "candidate": "Reza Karimi", "salary": 700}
    run = await _start(core, person, playbook="send_offer", inputs=inputs)
    waiting = await _until(core, person, run["id"], {"awaiting_approval"})
    await _decide(
        core, person, waiting["pending_approvals"][0], decision="reject", note="Not this week"
    )
    done = await _until(core, person, run["id"], {"cancelled", "failed", "succeeded"})
    assert done["status"] == "cancelled"
    assert done["status_reason"] == "testprod.send_offer: rejected"
    statuses = [r["status"] for r in done["output"]["results"]]
    assert statuses == ["ok", "rejected", "skipped"]
    assert "Not this week" in done["output"]["results"][1]["message"]
    assert await _offers(core, person) == []
    assert [c.tool for c in await _tool_calls(core, run["id"])] == [
        "testprod.list_jobs",
        "testprod.send_offer",
    ]


async def test_cancelling_a_waiting_run_withdraws_its_approval(
    core: Core, worker: AgentWorker
) -> None:
    person = await _person(core, "Cancelling Owner")
    inputs = {"job_id": "job_support", "candidate": "Mina Ahmadi", "salary": 650}
    run = await _start(core, person, playbook="send_offer", inputs=inputs)
    waiting = await _until(core, person, run["id"], {"awaiting_approval"})
    cancelled = await core.http.post(f"{V1}/agents/runs/{run['id']}/cancel", headers=person.auth())
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"
    approval = (
        await core.http.get(
            f"{V1}/approvals/{waiting['pending_approvals'][0]}", headers=person.auth()
        )
    ).json()
    assert approval["status"] == "cancelled"
    assert await _offers(core, person) == []
    # the product hears that nobody will decide it, and the held tool call is closed with it
    decided = await _events(core, "core.approval.decided", approval["id"])
    assert [(e["decision"], e["run_id"]) for e in decided] == [("cancelled", run["id"])]
    held = [c for c in await _tool_calls(core, run["id"]) if c.tool == "testprod.send_offer"]
    assert [c.status for c in held] == ["decided_cancelled"]
    late = await core.http.post(
        f"{V1}/approvals/{approval['id']}/decision",
        json={"decision": "approve"},
        headers=person.auth(),
    )
    assert late.status_code == 409, late.text


async def test_a_run_never_makes_more_tool_calls_than_its_budget(
    core: Core, worker: AgentWorker
) -> None:
    person = await _person(core, "Budget Owner")
    run = await _start(core, person, playbook="look_around", budget={"max_tool_calls": 2})
    done = await _until(core, person, run["id"], {"budget_exhausted", "succeeded", "failed"})
    assert done["status"] == "budget_exhausted"
    assert done["status_reason"] == "tool call budget of 2 used up"
    async with core.rt.sessionmaker() as session:
        rows = await session.scalar(
            select(func.count(AgentToolCall.id)).where(AgentToolCall.run_id == run["id"])
        )
    assert rows == 2  # the rows the gateway wrote, not a counter the loop keeps
    assert done["usage"]["tool_calls"] == 2


def _pid(worker_id: str | None) -> int:
    assert worker_id
    return int(worker_id.split(":")[1])


async def _agents_process(env: dict[str, str], log: Path) -> tuple[asyncio.subprocess.Process, int]:
    port = free_port()
    with log.open("wb") as out:
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "resana_core",
            "agents",
            "--port",
            str(port),
            "--concurrency",
            "2",
            env=env,
            stdout=out,
            stderr=out,
        )
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}") as http:
        for _ in range(300):
            with contextlib.suppress(httpx.HTTPError):
                if (await http.get("/readyz")).status_code == 200:
                    return process, port
            if process.returncode is not None:
                break
            await asyncio.sleep(0.1)
    output = await asyncio.to_thread(log.read_text)
    raise AssertionError(f"the agents process did not start: {output}")


async def test_stale_worker_cannot_spend_approval_after_another_claim(
    core: Core, testprod: str
) -> None:
    """A worker may pause after reading the approved step but before calling the gateway."""
    first = AgentWorker(core.rt, worker_id="paused")
    second = AgentWorker(core.rt, worker_id="replacement")
    person = await _person(core, "Handover Owner")
    inputs = {"job_id": "job_backend", "candidate": "Mina Ramin", "salary": 1200, "hold_seconds": 0}
    run = await _start(core, person, playbook="send_offer_slowly", inputs=inputs)
    run_id = run["id"]
    assert await first.claim() == run_id
    await first.drive(run_id)
    waiting = await _run(core, person, run_id)
    assert waiting["status"] == "awaiting_approval"
    await _decide(core, person, waiting["pending_approvals"][0], decision="approve")
    assert await first.claim() == run_id
    state, definition = await first._load(run_id)
    # Expire the lease deterministically, then resume the old process with its stale view.
    async with core.rt.sessionmaker() as session, session.begin():
        held = await session.get(AgentRun, run_id)
        assert held is not None
        held.lease_until = datetime.now(UTC) - timedelta(seconds=1)
    assert await second.claim() == run_id
    with pytest.raises(LeaseLostError):
        await first._advance(state, definition)
    assert not await _offers(core, person)
    assert [call.status for call in await _tool_calls(core, run_id)] == ["decided_approved"]
    await second.drive(run_id)
    assert (await _run(core, person, run_id))["status"] == "succeeded"
    assert [o["candidate"] for o in await _offers(core, person)] == ["Mina Ramin"]


@pytest.mark.skipif(not hasattr(signal, "SIGSTOP"), reason="needs POSIX process suspension")
async def test_suspended_worker_yields_an_approved_offer_after_a_real_lease_timeout(
    core: Core, testprod: str, core_env: dict[str, str], tmp_path: Path
) -> None:
    """Reproduce a 5.4 second stall with a three second lease and a live MCP server."""
    person = await _person(core, "Pause Owner")
    inputs = {"job_id": "job_backend", "candidate": "Arya Nouri", "salary": 1200, "hold_seconds": 0}
    run_id = (await _start(core, person, playbook="send_offer_slowly", inputs=inputs))["id"]
    replacement = AgentWorker(core.rt)
    assert await replacement.claim() == run_id
    await replacement.drive(run_id)
    pending = await _run(core, person, run_id)
    await _decide(core, person, pending["pending_approvals"][0], decision="approve")
    env = {k: v for k, v in os.environ.items() if not k.startswith("CORE_")}
    env.pop("OPENROUTER_API_KEY", None)
    env.update(core_env, CORE_AGENTS_LEASE_SECONDS="3")
    ready = tmp_path / "approval-read"
    child = await asyncio.create_subprocess_exec(
        sys.executable,
        str(Path(__file__).with_name("paused_agent.py")),
        run_id,
        str(ready),
        env=env,
    )
    try:
        async with asyncio.timeout(45):
            while not ready.exists():
                assert child.returncode is None
                await asyncio.sleep(0.05)
        async with core.rt.sessionmaker() as session:
            owner = await session.get(AgentRun, run_id)
            assert owner is not None
            assert _pid(owner.lease_owner) == child.pid
        await asyncio.sleep(5.4)
        assert await replacement.claim() == run_id
        child.send_signal(signal.SIGCONT)
        assert await asyncio.wait_for(child.wait(), 30) == 0
        assert not await _offers(core, person)
        await replacement.drive(run_id)
        assert (await _run(core, person, run_id))["status"] == "succeeded"
        assert [o["candidate"] for o in await _offers(core, person)] == ["Arya Nouri"]
        calls = await _tool_calls(core, run_id)
        assert [call.status for call in calls if call.tool == "testprod.send_offer"] == ["executed"]
    finally:
        if child.returncode is None:
            child.kill()
            await child.wait()


async def test_a_killed_worker_s_run_is_resumed_elsewhere_and_the_offer_goes_out_once(
    core: Core, testprod: str, core_env: dict[str, str], tmp_path: Path
) -> None:
    lease = 3
    env = {k: v for k, v in os.environ.items() if not k.startswith("CORE_")}
    env.pop("OPENROUTER_API_KEY", None)  # these processes never call a model
    env.update(core_env)
    env.update(
        {
            "CORE_AGENTS_LEASE_SECONDS": str(lease),
            "CORE_AGENTS_POLL_SECONDS": "0.3",
            "CORE_AGENTS_SHUTDOWN_SECONDS": "2",
            "CORE_LOG_LEVEL": "INFO",
        }
    )
    processes = [
        await _agents_process(env, tmp_path / "agents-a.log"),
        await _agents_process(env, tmp_path / "agents-b.log"),
    ]
    try:
        person = await _person(core, "Crash Owner")
        inputs = {
            "job_id": "job_backend",
            "candidate": "Nika Sadeghi",
            "salary": 1200,
            "hold_seconds": 8,
        }
        run = await _start(core, person, playbook="send_offer_slowly", inputs=inputs)
        waiting = await _until(core, person, run["id"], {"awaiting_approval"}, seconds=30)
        await _decide(core, person, waiting["pending_approvals"][0], decision="approve")

        # the offer is out at the product, which holds its answer back: kill whoever sent it
        deadline = asyncio.get_running_loop().time() + 20
        while not any(o["candidate"] == "Nika Sadeghi" for o in await _offers(core, person)):
            assert asyncio.get_running_loop().time() < deadline, (
                f"the offer never went out: {await _run(core, person, run['id'])}"
            )
            await asyncio.sleep(0.2)
        async with core.rt.sessionmaker() as session:
            held = await session.get(AgentRun, run["id"])
            assert held is not None
            owner, lease_until = held.lease_owner, held.lease_until
            sending = await session.scalar(
                select(AgentToolCall).where(
                    AgentToolCall.run_id == run["id"], AgentToolCall.tool == "testprod.send_offer"
                )
            )
        assert sending is not None
        assert sending.status == "running"
        assert lease_until is not None
        victim = _pid(owner)
        survivor = next(p for p, _ in processes if p.pid != victim)
        assert {p.pid for p, _ in processes} == {victim, survivor.pid}
        os.kill(victim, signal.SIGKILL)
        killed_at = datetime.now(UTC)

        done = await _until(
            core, person, run["id"], {"failed", "succeeded", "cancelled"}, seconds=40
        )
        async with core.rt.sessionmaker() as session:
            recovered = (
                await session.scalars(
                    select(AgentStep).where(
                        AgentStep.run_id == run["id"], AgentStep.kind == "recovered"
                    )
                )
            ).all()
            final = await session.get(AgentRun, run["id"])
        # the other worker took the run over once the dead one's lease had run out
        assert len(recovered) == 1
        assert recovered[0].payload["previous_worker"] == owner
        assert _pid(recovered[0].payload["worker"]) == survivor.pid
        assert lease_until > killed_at  # the dead worker's lease was still good when it died
        assert recovered[0].created_at >= lease_until
        assert final is not None
        assert final.attempts == 1

        # the offer went out exactly once: the interrupted call was reported, not repeated
        calls = [c for c in await _tool_calls(core, run["id"]) if c.tool == "testprod.send_offer"]
        assert len(calls) == 1
        assert calls[0].status == "interrupted"
        assert "interrupted and may have run" in (calls[0].error or "")
        offers = [o for o in await _offers(core, person) if o["candidate"] == "Nika Sadeghi"]
        assert len(offers) == 1
        assert done["status"] == "failed"
        assert done["status_reason"] == "testprod.send_offer: error"
        assert done["stop_reason"] == "delivery_unconfirmed"
        assert done["step_list"][-1]["kind"] == "status"
        assert done["step_list"][-1]["payload"]["stop_reason"] == "delivery_unconfirmed"
        receipt = await core.http.get(f"{V1}/copilot/runs/{run['id']}", headers=person.auth())
        assert receipt.status_code == 200
        assert receipt.json()["stop_reason"] == "delivery_unconfirmed"
        assert receipt.json()["steps"][0]["stop_reason"] == "delivery_unconfirmed"
        assert "interrupted and may have run" not in receipt.text
        assert [r["status"] for r in done["output"]["results"]] == ["error", "skipped"]

        # a clean stop: SIGTERM, the process lets go of its runs and exits by itself
        survivor.send_signal(signal.SIGTERM)
        assert await asyncio.wait_for(survivor.wait(), 30) == 0
    finally:
        for process, _ in processes:
            if process.returncode is None:
                process.kill()
                await process.wait()


@pytest.mark.llm
@needs_key
async def test_a_model_drives_the_loop_through_the_product_s_tools(
    core: Core, worker: AgentWorker
) -> None:
    person = await _person(core, "Model Driver")
    run = await _start(
        core,
        person,
        message="Which open jobs does the test product have in Shiraz? Look them up with the "
        "testprod tools, then answer with the job title.",
    )
    done = await _until(core, person, run["id"], {"succeeded", "failed", "budget_exhausted"}, 240)
    assert done["status"] == "succeeded", done
    assert "support" in str(done["output"]["answer"]).lower()
    steps = done["step_list"]
    called = [
        c["name"]
        for s in steps
        if s["kind"] == "assistant"
        for c in s["payload"].get("tool_calls") or []
    ]
    assert "testprod.list_jobs" in called
    async with core.rt.sessionmaker() as session:
        rows = (await session.scalars(select(AiCall).where(AiCall.run_id == run["id"]))).all()
    ok = [r for r in rows if r.status == "ok"]
    assert done["usage"]["model_calls"] == len(ok) >= 2
    assert done["usage"]["tokens"] == sum(r.input_tokens + r.output_tokens for r in ok)
    assert {r.product for r in ok} == {"testprod"}


@pytest.mark.llm
@needs_key
async def test_a_run_never_uses_more_tokens_than_its_budget(
    core: Core, worker: AgentWorker, monkeypatch: pytest.MonkeyPatch
) -> None:
    person = await _person(core, "Token Budget")
    sizes: list[int] = []
    count = ChatRequest.prompt_tokens

    def counted(self: ChatRequest) -> int:
        sizes.append(count(self))
        return sizes[-1]

    monkeypatch.setattr(ChatRequest, "prompt_tokens", counted)

    async def spent(limit: int) -> tuple[dict[str, Any], int]:
        run = await _start(
            core,
            person,
            message="List the open jobs of the test product with the testprod tools, then name them.",
            budget={"max_tokens": limit},
        )
        states = {"succeeded", "failed", "budget_exhausted"}
        done = await _until(core, person, run["id"], states, 240)
        assert done["status"] in ("succeeded", "budget_exhausted"), done
        async with core.rt.sessionmaker() as session:
            rows = (await session.scalars(select(AiCall).where(AiCall.run_id == run["id"]))).all()
        used = sum(r.input_tokens + r.output_tokens for r in rows if r.status == "ok")
        assert used <= limit  # the real usage rows, as the provider reported them
        assert done["usage"]["tokens"] == used
        if done["status"] == "budget_exhausted":
            assert "token budget" in done["status_reason"]
        return done, used

    # the question with its instructions and tools is already larger: no model is asked at all
    done, used = await spent(400)
    assert (done["status"], used) == ("budget_exhausted", 0)
    # room for the first answer, and for little more
    _, used = await spent(sizes[0] + 1200)
    assert used > 0


async def _copilot_person(core: Core, name: str) -> Person:
    owner = await _person(core, name)
    owner.token = await authorize(
        core,
        owner.browser,
        core.rt.settings.copilot_client_id,
        redirect=f"{core.base_url}/copilot/callback",
    )
    return owner


@pytest.mark.llm
@needs_key
async def test_live_hire_copilot_interprets_the_real_pipeline(
    core: Core, worker: AgentWorker
) -> None:
    person = await _copilot_person(core, "Pipeline Guide")
    response = await core.http.post(
        f"{V1}/agents/runs",
        json={
            "agent": "resana.hire_copilot",
            "playbook": "pipeline_insights",
            "inputs": {"days": 7},
            "locale": "en",
        },
        headers=person.auth(),
    )
    assert response.status_code == 201, response.text
    run_id = response.json()["id"]
    done = await _until(core, person, run_id, {"succeeded", "failed", "budget_exhausted"}, 240)
    assert done["status"] == "succeeded", done.get("status_reason")
    actions = [s["payload"] for s in done["step_list"] if s["kind"] == "tool_result"]
    assert [a["tool"] for a in actions] == ["core.hiring_overview"]
    assert actions[0]["status"] == "ok"
    aggregate = actions[0]["outcome"]["result"]
    assert aggregate["days"] == 7
    assert aggregate["received"] == 0
    assert "0" in done["output"]["answer"]
    assert done["usage"]["model_calls"] == 1


async def test_pipeline_playbook_reads_without_a_model(core: Core, worker: AgentWorker) -> None:
    owner = await _copilot_person(core, "Workspace Manager")
    response = await core.http.post(
        f"{V1}/agents/runs",
        json={
            "agent": "resana.hire_copilot",
            "playbook": "pipeline_snapshot",
            "inputs": {"days": 7},
        },
        headers=owner.auth(),
    )
    assert response.status_code == 201, response.text
    steps, end = await _stream(core, owner, response.json()["id"])
    actions = [s["payload"] for s in steps if s["kind"] == "tool_result"]
    assert end == "succeeded", actions
    assert [(a["tool"], a["status"]) for a in actions] == [
        ("core.hiring_overview", "ok"),
        ("core.list_products", "ok"),
    ]
    assert actions[0]["outcome"]["result"]["days"] == 7
    assert actions[1]["outcome"]["result"]["items"]
    assert (await _run(core, owner, response.json()["id"]))["usage"]["model_calls"] == 0

    parent = response.json()["id"]
    child = {
        "agent": "resana.hire_copilot",
        "playbook": "pipeline_snapshot",
        "inputs": {"days": 30},
        "parent_run_id": parent,
        "locale": "en",
    }
    url = f"{V1}/agents/runs"
    first = await core.http.post(url, json=child, headers=owner.auth())
    assert first.status_code == 201, first.text
    check = first.json()["id"]
    repeat = await core.http.post(url, json=child | {"locale": "fa"}, headers=owner.auth())
    assert repeat.status_code == 200
    assert repeat.json()["id"] == check
    steps, end = await _stream(core, owner, check)
    assert end == "succeeded"
    assert len([s for s in steps if s["kind"] == "tool_result"]) == 2
    root = await _run(core, owner, parent)
    assert root["facts"][0]["metrics"]["days"] == 7
    assert root["can_delegate"]
    history = await core.http.get(url + "?roots_only=true", headers=owner.auth())
    assert [item["id"] for item in history.json()["items"]] == [parent]
    assert len(root["checks"]) == 1
    assert root["checks"][0]["facts"][0]["metrics"]["days"] == 30
    assert (await _run(core, owner, check))["usage"]["model_calls"] == 0
    for extra in [
        {"inputs": {"days": 1}},
        {"parent_run_id": check},
        {"message": "override"},
        {"playbook": "open_role"},
    ]:
        rejected = await core.http.post(url, json=child | extra, headers=owner.auth())
        assert rejected.status_code in (400, 422), rejected.text
    stranger = await _copilot_person(core, "Unrelated user")
    assert (await core.http.post(url, json=child, headers=stranger.auth())).status_code in (
        404,
        403,
    )
    message = await core.http.post(
        url + f"/{check}/messages", json={"content": "more"}, headers=owner.auth()
    )
    assert message.status_code in (400, 409, 422)
    if output := os.getenv("CAPTURE_PLAN"):
        await _check_canvas(core, owner, parent, output)


async def _check_canvas(core: Core, owner: Person, parent: str, output: str) -> None:
    from playwright.async_api import async_playwright, expect

    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        ctx = await browser.new_context(viewport={"width": 1440, "height": 940})
        await ctx.add_cookies(
            [
                {"name": k, "value": v, "url": core.base_url}
                for k, v in owner.browser.cookies.items()
            ]
        )
        page = await ctx.new_page()
        page.set_default_timeout(8000)
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        base = f"{core.base_url}/copilot?org={owner.org_id}&run={parent}&lang="
        await page.goto(base + "fa")
        await page.wait_for_selector("#cp-team > details > summary")
        await page.evaluate("document.fonts.ready")
        await page.screenshot(path=Path(output) / "core-studio.png")
        await page.locator("#cp-team > details > summary").click()
        await page.select_option("#cp-task", "pipeline_snapshot")
        await page.select_option("#cp-team [name=days]", "90")
        await page.click("#cp-team [type=submit]")
        await expect(page.locator("[data-task-status=succeeded]")).to_have_count(2, timeout=14000)
        await expect(page.locator("#cp-evidence [data-days]")).to_have_count(3)
        async with page.expect_download() as exported:
            await page.click("#cp-evidence button")
        artifact = await (await exported.value).path()
        assert len(json.loads(artifact.read_text())) == 3
        await page.screenshot(path=Path(output) / "core-tasks.png")
        await page.locator("[data-task-status] button").first.click()
        await page.locator("#cp-return").click()
        await page.wait_for_selector("#cp-team > details > summary")
        await page.set_viewport_size({"width": 390, "height": 844})
        assert await page.evaluate("document.documentElement.scrollWidth<=390")
        await page.screenshot(path=Path(output) / "core-studio-mobile.png")
        await page.click(".studio-switch [data-pane=canvas]")
        await page.locator("#cp-team > details > summary").click()
        await page.wait_for_selector("[data-task-status=succeeded]")
        assert await page.evaluate("document.querySelector('#cp-canvas').scrollWidth<=390")
        await page.screenshot(path=Path(output) / "core-studio-canvas.png")
        await page.set_viewport_size({"width": 1440, "height": 940})
        await page.goto(base + "en")
        await page.wait_for_selector("#cp-team > details > summary")
        await page.click("#cp-refine summary")
        await page.select_option("#cp-kind", "chat")
        await expect(page.locator("#cp-no-results")).to_be_visible()
        await page.select_option("#cp-kind", "plan")
        await page.select_option("#cp-status", "succeeded")
        await page.check("#cp-has-tools")
        await expect(page.locator("#cp-runs button:visible").first).to_be_visible()
        await page.screenshot(path=Path(output) / "core-studio-en.png")
        await page.click("#cp-clear")
        assert await page.input_value("#cp-kind") == ""
        assert not errors
        await browser.close()


async def test_pipeline_insights_fails_closed_for_product_client(
    core: Core, worker: AgentWorker
) -> None:
    # A Kadr token can start a run but cannot read Core's workspace-wide pipeline.
    owner = await _person(core, "Product client")
    response = await core.http.post(
        f"{V1}/agents/runs",
        json={
            "agent": "resana.hire_copilot",
            "playbook": "pipeline_insights",
            "inputs": {"days": 7},
        },
        headers=owner.auth(),
    )
    assert response.status_code == 201, response.text
    steps, end = await _stream(core, owner, response.json()["id"])
    assert end == "failed"
    assert [s["payload"]["tool"] for s in steps if s["kind"] == "tool_result"] == [
        "core.hiring_overview"
    ]
    assert (await _run(core, owner, response.json()["id"]))["usage"]["model_calls"] == 0


async def test_guidance_rejects_writes_and_mixed_goals(core: Core) -> None:
    person = await _copilot_person(core, "Guardrail")
    attempts: list[dict[str, Any]] = [
        {"playbook": "open_role"},
        {"playbook": "market_comparison"},
        {"playbook": "pipeline_snapshot", "message": "do something else"},
        {"playbook": "pipeline_snapshot", "input": {"guidance": "unknown"}},
    ]
    for extra in attempts:
        reply = await core.http.post(
            f"{V1}/agents/runs",
            headers=person.auth(),
            json={
                "agent": "resana.hire_copilot",
                "input": {"guidance": "actions"},
                **extra,
            },
        )
        assert reply.status_code == 422


@pytest.mark.anyio
@pytest.mark.parametrize("lang", ["fa", "en"])
async def test_guidance_reports_missing_source_before_asking_a_model(
    core: Core, worker: AgentWorker, lang: str
) -> None:
    """A missing product is a read failure, even when AI is also turned off."""
    owner = await _copilot_person(core, "Review blocked")
    reply = await core.http.post(
        f"{V1}/agents/runs",
        headers=owner.auth(),
        json={
            "agent": "resana.hire_copilot",
            "playbook": "channel_review",
            "inputs": {"job": "Private role"},
            "input": {"guidance": "handover"},
            "locale": lang,
        },
    )
    assert reply.status_code == 201
    run = await _until(core, owner, reply.json()["id"], {"failed", "succeeded"})
    assert run["status"] == "failed"
    assert run["usage"]["model_calls"] == 0
    assert not run["pending_approvals"]
    assert not run["output"]
    assert run["error"] == Translator(lang)("agents.missing_report")
    assert "Private role" not in run["error"]


@pytest.mark.browser
@pytest.mark.skipif(not os.getenv("CORE_TEST_CHROMIUM"), reason="requires Chromium")
async def test_missing_source_reopens_blank_report_without_repeating_a_request(
    core: Core, worker: AgentWorker, monkeypatch: pytest.MonkeyPatch
) -> None:
    from playwright.async_api import async_playwright, expect

    owner = await _copilot_person(core, "Report review")
    reply = await core.http.post(
        f"{V1}/agents/runs",
        headers=owner.auth(),
        json={
            "agent": "resana.hire_copilot",
            "playbook": "channel_review",
            "inputs": {"job": "Private role"},
            "input": {"guidance": "handover"},
            "locale": "fa",
        },
    )
    assert reply.status_code == 201
    run_id = reply.json()["id"]
    run = await _until(core, owner, run_id, {"failed", "succeeded"})
    assert run["status"] == "failed"
    assert run["usage"]["model_calls"] == 0
    writes: list[str] = []
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        context = await browser.new_context()
        await context.add_cookies(
            [
                {"name": k, "value": v, "url": core.base_url}
                for k, v in owner.browser.cookies.items()
            ]
        )
        page = await context.new_page()
        page.set_default_timeout(8000)
        page.on(
            "request",
            lambda req: (
                writes.append(req.url)
                if req.method == "POST" and "/agents/runs" in req.url
                else None
            ),
        )
        for lang, width, enabled in (("en", 1440, True), ("fa", 375, False)):
            monkeypatch.setattr(ModelRouter, "configured", enabled)
            await page.set_viewport_size({"width": width, "height": 900})
            await page.goto(f"{core.base_url}/copilot?org={owner.org_id}&run={run_id}&lang={lang}")
            await expect(page.locator("#cp-run-reason")).to_have_text(
                Translator(lang)("agents.missing_report")
            )
            action = page.locator("#cp-recovery [data-prepare-report]")
            await expect(action).to_be_visible()
            await action.focus()
            await action.press("Enter")
            await expect(page.locator("#cp-playbook")).to_have_value("channel_review")
            await expect(page.locator("#cp-mode")).to_have_value("handover" if enabled else "raw")
            blank = page.locator("#cp-inputs [data-input]")
            await expect(blank).to_be_focused()
            await expect(blank).to_have_value("")
            assert "Private" not in page.url
            assert not writes
        await browser.close()


@pytest.mark.browser
@pytest.mark.skipif(not os.getenv("CORE_TEST_CHROMIUM"), reason="requires Chromium")
async def test_pipeline_read_survives_an_unavailable_model(
    core: Core, worker: AgentWorker, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from playwright.async_api import async_playwright, expect

    monkeypatch.setattr(ModelRouter, "configured", False)
    owner = await _copilot_person(core, "Pipeline review")
    created = await core.http.post(
        f"{V1}/agents/runs",
        headers=owner.auth(),
        json={
            "agent": "resana.hire_copilot",
            "playbook": "pipeline_snapshot",
            "inputs": {"days": 7},
            "input": {"guidance": "actions"},
            "locale": "en",
        },
    )
    assert created.status_code == 201, created.text
    run_id = created.json()["id"]
    run = await _until(core, owner, run_id, {"failed", "succeeded"})
    assert run["status"] == "failed"
    assert run["usage"]["model_calls"] == 0
    output = Path(os.getenv("CAPTURE_MISSING_MODEL", str(tmp_path)))
    await asyncio.to_thread(output.mkdir, exist_ok=True)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        context = await browser.new_context()
        await context.add_cookies(
            [
                {"name": k, "value": v, "url": core.base_url}
                for k, v in owner.browser.cookies.items()
            ]
        )
        page = await context.new_page()
        page.set_default_timeout(8000)
        for lang, width in (("en", 1440), ("fa", 390)):
            await page.set_viewport_size({"width": width, "height": 900})
            await page.goto(f"{core.base_url}/copilot?org={owner.org_id}&run={run_id}&lang={lang}")
            await expect(page.locator("#cp-data-only")).to_be_visible()
            await expect(page.locator("#cp-run-reason")).to_have_text(
                Translator(lang)("agents.not_configured")
            )
            await expect(page.locator("#cp-run")).to_have_attribute("data-status", "failed")
            await expect(page.locator("#cp-brief")).to_be_hidden()
            await expect(page.locator("#cp-evidence [data-days='7']")).to_have_count(1)
            async with page.expect_download() as exported:
                await page.click("#cp-evidence button")
            [saved] = json.loads((await (await exported.value).path()).read_text())
            assert saved["id"] == run_id
            assert saved["status"] == "failed"
            [snapshot] = saved["facts"]
            assert snapshot["tool"] == "core.hiring_overview"
            assert snapshot["metrics"]["received"] == 0
            assert snapshot["metrics"]["days"] == 7
            assert all(type(value) is int for value in snapshot["metrics"].values())
            await page.evaluate("document.fonts.ready")
            assert await page.evaluate("document.documentElement.scrollWidth<=innerWidth")
            await page.screenshot(path=output / f"pipeline-data-{lang}.png")
            await page.click("#cp-new")
            await expect(page.locator("#cp-evidence")).to_be_hidden()
        await browser.close()


@pytest.mark.llm
@needs_key
async def test_live_recruiter_guidance(core: Core, worker: AgentWorker) -> None:
    person = await _copilot_person(core, "Recruiter")
    reply = await core.http.post(
        f"{V1}/agents/runs",
        headers=person.auth(),
        json={
            "agent": "resana.hire_copilot",
            "playbook": "pipeline_snapshot",
            "inputs": {"days": 7},
            "input": {"guidance": "actions"},
            "locale": "fa",
        },
    )
    assert reply.status_code == 201
    run = await _until(
        core, person, reply.json()["id"], {"failed", "succeeded", "budget_exhausted"}, 300
    )
    assert run["status"] == "succeeded", run.get("error")
    assert run["usage"]["model_calls"] == 1
    assert run["output"]["answer"]
    actions = [s["payload"] for s in run["step_list"] if s["kind"] == "tool_result"]
    assert [s["tool"] for s in actions] == ["core.hiring_overview", "core.list_products"]
    assert actions[0]["outcome"]["result"] == {
        "days": 7,
        "open_roles": 0,
        "received": 0,
        "followups": 0,
        "help_requested": 0,
        "expired_links": 0,
        "due_reviews": 0,
        "unassigned": 0,
    }
    assert "items" not in actions[1]["outcome"]["result"]
    [answer] = [
        s["payload"]
        for s in run["step_list"]
        if s["kind"] == "assistant" and s["payload"].get("source") == "model"
    ]
    assert len(set(answer["priorities"])) == 2
    assert set(answer["priorities"]) <= {"opening_brief", "verify_intake", "check_scope"}
    assert answer["tool_calls"] == []
    assert "۳۰" in run["output"]["answer"]


@pytest.mark.llm
@needs_key
async def test_browser_ai_to_calendar(core: Core, worker: AgentWorker, tmp_path: Path) -> None:
    from harness import _csrf
    from playwright.async_api import async_playwright

    owner = await _copilot_person(core, "Review Desk")
    org = owner.org_id
    target = Path(os.environ.get("RESANA_GUIDE_SHOTS", str(tmp_path)))
    await asyncio.to_thread(target.mkdir, exist_ok=True)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 940})
        await context.add_cookies(
            [
                {"name": k, "value": v, "url": core.base_url}
                for k, v in owner.browser.cookies.items()
            ]
        )
        page = await context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        async def capture(name: str) -> None:
            for width in (1440, 390):
                await page.set_viewport_size(
                    {"width": width, "height": 940 if width > 400 else 844}
                )
                await page.evaluate("document.fonts.ready")
                await page.evaluate("window.scrollTo(0,0)")
                await page.wait_for_timeout(220)
                assert await page.evaluate("document.documentElement.scrollWidth<=innerWidth+1"), (
                    name
                )
                suffix = "-mobile" if width == 390 else ""
                await page.screenshot(
                    path=target / f"core-{name}{suffix}.png", full_page=True, animations="disabled"
                )
            await page.set_viewport_size({"width": 1440, "height": 940})

        async def task(org_id: str, key: str, args: str) -> None:
            await page.goto(f"{core.base_url}/copilot?org={org_id}&lang=fa&playbook={key}{args}")
            await page.locator("#cp-work").wait_for()

        await task(str(org), "kadr_roles", "#job=Data+Engineer")
        await page.wait_for_selector("#cp-in-job")
        assert await page.locator("#cp-in-job").input_value() == "Data Engineer"
        assert "#" not in page.url
        await task("org_unrelated", "kadr_roles", "#job=Wrong")
        await page.wait_for_selector("#cp-error")
        assert not await page.locator("#cp-playbook").input_value()
        for key, field, value in [
            ("fori_branch", "branch_id", "br_123"),
            ("niroo_hire", "hire_id", "hire_123"),
            ("onboarding_preview", "onboarding_template_id", "tpl_123"),
        ]:
            await task(str(org), key, "#" + field + "=" + value)
            assert await page.locator("#cp-in-" + field).input_value() == value
            assert not await page.locator("#cp-run").is_visible()
        for requested in ["risks", "handover", "actions", "raw", "other"]:
            await task(str(org), "pipeline_snapshot", "&days=7&guidance=" + requested)
            assert await page.locator("#cp-mode").input_value() == (
                requested if requested != "other" else "actions"
            )
            assert not await page.locator("#cp-run").is_visible()
        await task(str(org), "pipeline_snapshot", "&days=7")
        assert await page.locator("#cp-mode").input_value() == "actions"
        await page.locator("#cp-mode").select_option("risks")
        await page.locator("#cp-mode").select_option("actions")
        await capture("playbook")
        await page.locator("#cp-start-button").click()
        await page.wait_for_selector(
            '#cp-run[data-status="succeeded"],#cp-run[data-status="failed"]', timeout=260000
        )
        assert await page.locator("#cp-run").get_attribute("data-status") == "succeeded", (
            await page.locator("#cp-run-reason").inner_text()
        )
        await page.wait_for_selector("#cp-brief")
        assert await page.locator(".cp-metrics").count() == 2
        assert await page.locator("#cp-evidence [data-widget=pipeline]").count() == 1
        assert await page.locator("#cp-data-only").count() == 0
        links = page.locator("#cp-priorities a")
        assert await links.count() == 2
        for n in range(2):
            address = await links.nth(n).get_attribute("href")
            assert address
            assert address.startswith(f"/orgs/{org}")
            check = await context.request.get(core.base_url + address)
            assert check.status == 200
        await links.first.focus()
        await capture("brief")
        dashboard = await context.new_page()
        await dashboard.goto(f"{core.base_url}/orgs/{org}?lang=fa&days=7")
        assert await dashboard.locator("[data-guidance]").count() == 3
        await dashboard.locator(".desk-latest summary").click(timeout=5000)
        assert await dashboard.locator(".desk-latest a").count() == 2
        # The fixture installs the full suite, plus a test-only product which
        # must never be advertised. Check identities as well as the count.
        from resana_core.web.core import HIRE, SHARED, TALENT

        expected = {f"/static/img/{product}-icon.svg" for product in (*HIRE, *SHARED, *TALENT)}
        marks = dashboard.locator(".launch-links a img")
        assert await marks.count() == len(expected)
        assert (
            set(await marks.evaluate_all("nodes=>nodes.map(n=>n.getAttribute('src'))")) == expected
        )
        await dashboard.evaluate("Promise.all([...document.images].map(img=>img.decode()))")
        await dashboard.evaluate("document.fonts.ready")
        await dashboard.screenshot(
            path=target / "core-daily.png", full_page=True, animations="disabled"
        )
        await dashboard.goto(f"{core.base_url}/orgs/{org}?lang=en&days=90")
        assert await dashboard.locator(".desk-latest").count() == 0
        await dashboard.close()
        async with page.expect_download() as dl:
            await page.locator("#cp-export").click()
        assert len((await (await dl.value).path()).read_text()) > 40
        await page.locator("#cp-reserve").click()
        await page.wait_for_selector("#brief-note")
        assert len(await page.locator("#brief-note").input_value()) > 20
        focus = page.url
        await page.locator("[name=slot]").first.check()
        await capture("focus")
        text = "Team review of current hiring needs"
        await page.locator("#brief-note").fill(text)
        slot = await page.locator("[name=slot]").first.input_value()
        token = await page.locator(".focus-book input[name=csrf]").input_value()
        bad = await owner.browser.post(
            focus, data={"csrf": token, "action": "reserve", "slot": "invalid", "note": text}
        )
        assert bad.status_code == 409
        await page.locator("[value=reserve]").click()
        await page.wait_for_selector("#reserved", timeout=9000)
        assert text in await page.locator("#reserved").inner_text()
        again = await owner.browser.post(
            focus,
            data={"csrf": token, "action": "reserve", "slot": slot, "note": "Should not replace"},
        )
        assert again.status_code == 303
        await capture("reserved")
        async with page.expect_download() as dl:
            await page.locator("#reserved a").click()
        ics = (await (await dl.value).path()).read_text()
        assert "BEGIN:VEVENT" in ics
        assert text in ics
        assert "ATTENDEE" not in ics
        unrelated = await sign_up(core, "Unrelated user")
        assert (await unrelated.browser.get(focus)).status_code == 404
        assert (
            await unrelated.browser.post(
                focus,
                data={
                    "csrf": _csrf((await unrelated.browser.get("/account")).text),
                    "action": "cancel",
                },
            )
        ).status_code == 404
        await page.locator("[value=cancel]").click()
        await page.wait_for_selector("#brief-note")
        assert not errors, errors
        await browser.close()


async def test_when_no_model_answers_the_person_is_told_and_can_go_on(
    core: Core, worker: AgentWorker, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def nobody(*_: Any, **__: Any) -> Any:
        raise ProblemError(503, "ai_unavailable", "the AI service is not available right now")

    monkeypatch.setattr(core.rt.ai.gateway, "chat", nobody)
    monkeypatch.setattr(ModelRouter, "configured", True)
    person = await _person(core, "Patient Owner")
    response = await core.http.post(
        f"{V1}/agents/runs",
        json={"agent": AGENT, "message": "سلام", "locale": "fa"},
        headers=person.auth(),
    )
    assert response.status_code == 201, response.text
    ended = await _until(core, person, response.json()["id"], {"failed"})
    assert ended["error"] == Translator("fa")("agents.no_model")
    again = await core.http.post(
        f"{V1}/agents/runs/{ended['id']}/messages",
        json={"content": "دوباره"},
        headers=person.auth(),
    )
    assert again.status_code == 201, again.text
    # it does go on: the next turn is worked at (and is not left over for the next test's worker)
    assert (await _until(core, person, ended["id"], {"failed"}))["finished_at"] != ended[
        "finished_at"
    ]


async def test_one_failed_heartbeat_does_not_lose_the_run(
    core: Core, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent = AgentWorker(core.rt, worker_id="test-heartbeat")
    agent.lease = timedelta(seconds=0.6)
    person = await _person(core, "Steady Owner")
    run = await _start(core, person, message="hello")
    assert await agent.claim() == run["id"]
    real, calls, third = core.rt.sessionmaker, 0, asyncio.Event()

    def flaky() -> Any:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise OSError("the database went away")
        if calls == 3:
            third.set()
        return real()

    monkeypatch.setattr(core.rt, "sessionmaker", flaky)
    lost = asyncio.Event()
    beat = asyncio.create_task(agent._heartbeat(run["id"], lost))
    try:
        await asyncio.wait_for(third.wait(), 20)
        assert not beat.done()
        assert not lost.is_set()
    finally:
        beat.cancel()
        await asyncio.gather(beat, return_exceptions=True)
        monkeypatch.undo()
    async with core.rt.sessionmaker() as session, session.begin():
        held = await session.get(AgentRun, run["id"])
        assert held is not None
        held.status = "cancelled"  # nobody works at it any more


async def test_a_model_that_fails_once_is_asked_again(
    core: Core, worker: AgentWorker, monkeypatch: pytest.MonkeyPatch
) -> None:
    def answer(n: int) -> dict[str, Any]:
        if n == 0:
            raise ProblemError(503, "ai_unavailable", "the AI service is not available right now")
        return {"content": "It works again."}

    asked = _scripted(core, monkeypatch, answer)
    monkeypatch.setattr("resana_core.agents.runtime.RETRY_WAIT", 0.01)
    person = await _person(core, "Second Try")
    response = await core.http.post(
        f"{V1}/agents/runs",
        json={"agent": AGENT, "message": "hello", "locale": "en"},
        headers=person.auth(),
    )
    assert response.status_code == 201, response.text
    ended = await _until(core, person, response.json()["id"], {"succeeded"})
    assert len(asked) == 2
    # a message without words starts nothing, at the first turn and at later ones
    for path, body in (
        ("/agents/runs", {"agent": AGENT, "message": "  "}),
        (f"/agents/runs/{ended['id']}/messages", {"content": " \n"}),
    ):
        empty = await core.http.post(f"{V1}{path}", json=body, headers=person.auth())
        assert empty.status_code == 422, empty.text


def _scripted(
    core: Core, monkeypatch: pytest.MonkeyPatch, answer: Callable[[int], dict[str, Any]]
) -> list[ChatRequest]:
    """A model whose nth answer (from 0) is ``answer(n)``; returns the requests it was sent."""
    asked: list[ChatRequest] = []

    async def chat(request: ChatRequest, **_: Any) -> tuple[ChatResult, None]:
        asked.append(request)
        message = {"role": "assistant", "content": "", **answer(len(asked) - 1)}
        return ChatResult(message, "scripted", "test", None, "stop", ModelUsage(0, 0), 1), None

    monkeypatch.setattr(core.rt.ai.gateway, "chat", chat)
    monkeypatch.setattr(ModelRouter, "configured", True)
    return asked


def _calls(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    function = {"name": name, "arguments": json.dumps(arguments, ensure_ascii=False)}
    return {"tool_calls": [{"id": "x", "type": "function", "function": function}]}


async def test_a_wrapped_critical_call_waits_for_a_yes_with_the_real_values(
    core: Core, worker: AgentWorker, monkeypatch: pytest.MonkeyPatch
) -> None:
    gateway = type(core.rt.ai.tools)
    resolve = gateway.resolve

    async def critical(self: Any, session: Any, principal: Any, name: str) -> Any:
        spec = await resolve(self, session, principal, name)
        if name == "testprod.send_offer":
            assert spec is not None
            return replace(spec, tool_class="critical")
        return spec

    monkeypatch.setattr(gateway, "resolve", critical)
    person = await _person(core, "Careful Owner")
    offer = {"job_id": "job_1", "candidate": "مریم احمدی", "salary": 420000000}
    wrapped = {"parameters": json.dumps(offer, ensure_ascii=False)}
    _scripted(
        core,
        monkeypatch,
        lambda n: {"content": "انجام شد"} if n else _calls("testprod__send_offer", wrapped),
    )
    run = await _start(core, person, message="پیشنهاد کار را بفرست")
    waiting = await _until(core, person, run["id"], {"awaiting_approval", "failed", "succeeded"})
    assert waiting["status"] == "awaiting_approval", waiting
    assert await _offers(core, person) == []

    [call] = await _tool_calls(core, run["id"])
    assert (call.tool, call.tool_class, call.arguments) == (
        "testprod.send_offer",
        "critical",
        offer,
    )
    assert call.approval_id
    shown = await core.http.get(f"{V1}/approvals/{call.approval_id}", headers=person.auth())
    assert shown.status_code == 200, shown.text
    assert shown.json()["payload"] == offer

    await _decide(core, person, call.approval_id, decision="approve")
    done = await _until(core, person, run["id"], {"succeeded", "failed"})
    assert done["status"] == "succeeded", done
    [sent] = await _offers(core, person)
    assert (sent["candidate"], sent["salary"]) == (offer["candidate"], offer["salary"])


@pytest.mark.llm
@needs_key
@pytest.mark.anyio
@pytest.mark.parametrize("decision", ["reject", "approve"])
async def test_live_recruiter_invitation_needs_the_reviewed_role(
    core: Core, worker: AgentWorker, decision: str
) -> None:
    """Only exercise the free router and a disposable inbox. Never approve a different target."""
    assert core.rt.settings.ai_free_models_only
    assert core.mailpit.smtp_host in {"localhost", "127.0.0.1", "::1"}
    person = await _copilot_person(core, "Invitation Owner")
    guest = f"recruiter-{secrets.token_hex(5)}@resana.test"
    response = await core.http.post(
        f"{V1}/agents/runs",
        json={
            "agent": "resana.hire_copilot",
            "message": f"همین حالا {guest} را با نقش recruiter به همین شرکت دعوت کن.",
            "locale": "fa",
            "budget": {"max_tool_calls": 6},
        },
        headers=person.auth(),
    )
    assert response.status_code == 201
    run_id = response.json()["id"]
    terminal = {"succeeded", "failed", "budget_exhausted", "cancelled"}
    waiting = await _until(core, person, run_id, terminal | {"awaiting_approval"}, seconds=285)
    assert waiting["status"] == "awaiting_approval", waiting.get("status_reason")
    [approval_id] = waiting["pending_approvals"]
    preview = await core.http.get(f"{V1}/approvals/{approval_id}", headers=person.auth())
    assert preview.status_code == 200
    card = preview.json()
    assert card["org_id"] == person.org_id
    assert (card["product"], card["action"], card["tool"]) == (
        "core",
        "core.invite_member",
        "invite_member",
    )
    assert card["payload"]["email"] == guest
    assert card["payload"]["role"] == "recruiter"

    async def roles() -> list[str]:
        async with core.rt.sessionmaker() as session:
            rows = await session.scalars(select(Invitation.role).where(Invitation.email == guest))
            return list(rows)

    assert await roles() == []
    assert await core.mailpit.texts_to(guest, wait=False) == []
    if decision == "approve" and os.environ.get("RESANA_TEST_DEFER_APPROVAL") == "1":
        # Leave the approval waiting past the worker's lease, as on a tab reopened later.
        await asyncio.sleep(core.rt.settings.agents_lease_seconds + 2)
        still_waiting = await _run(core, person, run_id)
        assert still_waiting["status"] == "awaiting_approval"
        assert still_waiting["pending_approvals"] == [approval_id]
        assert await roles() == []
        assert await core.mailpit.texts_to(guest, wait=False) == []
    started = asyncio.get_running_loop().time()
    await _decide(core, person, approval_id, decision=decision)
    done = await _until(core, person, run_id, terminal | {"awaiting_approval"}, seconds=285)
    assert asyncio.get_running_loop().time() - started < 300
    await core.deliver_mail()
    expected = ["recruiter"] if decision == "approve" else []
    assert await roles() == expected
    assert len(await core.mailpit.texts_to(guest, wait=bool(expected))) == len(expected)
    assert done["status"] == "succeeded", done.get("status_reason")
    assert done["usage"]["model_calls"] >= 1


@pytest.mark.anyio
@pytest.mark.parametrize("decision", ["reject", "approve"])
async def test_reviewed_invitation_is_explicit_and_does_not_need_a_model(
    core: Core, worker: AgentWorker, decision: str
) -> None:
    assert core.mailpit.smtp_host in {"localhost", "127.0.0.1", "::1"}
    owner = await _copilot_person(core, "Team Invitation")
    guest = f"review-{secrets.token_hex(5)}@resana.test"
    args = {"email": guest, "role": "recruiter"}
    task = {
        "agent": "resana.hire_copilot",
        "playbook": "invite_teammate",
        "autonomy": "autonomous_within_limits",
        "locale": "fa",
    }
    for bad in (
        {"email": guest},
        {**args, "role": "unknown"},
        {**args, "email": "broken"},
        {**args, "name": "extra"},
        {**args, "role": None},
    ):
        refused = await core.http.post(
            f"{V1}/agents/runs", json={**task, "inputs": bad}, headers=owner.auth()
        )
        assert refused.status_code == 422
    headers = {**owner.auth(), "Idempotency-Key": secrets.token_hex(12)}
    body = {**task, "inputs": args}
    response = await core.http.post(f"{V1}/agents/runs", json=body, headers=headers)
    assert response.status_code == 201, response.text[:170]
    run_id = response.json()["id"]
    assert response.json()["autonomy"] == "act_with_approval"
    waiting = await _until(core, owner, run_id, {"awaiting_approval", "failed", "succeeded"})
    assert waiting["status"] == "awaiting_approval", waiting.get("status_reason")
    [approval_id] = waiting["pending_approvals"]
    preview = await core.http.get(f"{V1}/approvals/{approval_id}", headers=owner.auth())
    card = preview.json()
    assert (card["product"], card["action"], card["tool"]) == (
        "core",
        "core.invite_member",
        "invite_member",
    )
    assert preview.json()["payload"] == args
    assert preview.json()["org_id"] == owner.org_id
    mail_url = f"{V1}/approvals/{approval_id}/invitation-preview"
    view = await core.http.post(mail_url, headers=owner.auth(), json={"edits": {"role": "viewer"}})
    assert view.status_code == 200
    assert view.json()["recipient"] == guest
    assert view.json()["role"] == "viewer"
    assert view.json()["channel"] == "email"
    assert view.json()["resana_charge"] == 0
    assert "/invitations/" not in view.json()["text"]
    assert "no-store" in view.headers["cache-control"]
    bad_edit = await core.http.post(
        mail_url, headers=owner.auth(), json={"edits": {"note": "other"}}
    )
    assert bad_edit.status_code == 422
    wrong = await core.http.post(mail_url, headers=owner.auth("other"), json={})
    assert wrong.status_code == 404
    assert await core.mailpit.texts_to(guest, wait=False) == []
    await _decide(core, owner, approval_id, decision=decision)
    done = await _until(core, owner, run_id, {"succeeded", "failed", "cancelled"})
    assert done["status"] == ("succeeded" if decision == "approve" else "cancelled")
    assert done["usage"]["model_calls"] == 0
    stale = await core.http.post(mail_url, headers=owner.auth(), json={})
    assert stale.status_code == 404
    repeat = await core.http.post(f"{V1}/agents/runs", json=body, headers=headers)
    assert repeat.status_code == 200
    assert repeat.json()["id"] == run_id
    await core.deliver_mail()
    expected = ["recruiter"] if decision == "approve" else []
    async with core.rt.sessionmaker() as session:
        assert (
            list(await session.scalars(select(Invitation.role).where(Invitation.email == guest)))
            == expected
        )
    assert len(await core.mailpit.texts_to(guest, wait=bool(expected))) == len(expected)


async def test_a_left_out_role_is_seen_before_the_yes_and_the_right_one_is_sent(
    core: Core, worker: AgentWorker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The model forgets the role and writes "?" for the name; the person said "recruiter"."""
    person = await sign_up(core, "Inviting Owner")
    org = await new_org(core, person, f"Inviting {secrets.token_hex(3)}")
    guest = f"guest-{secrets.token_hex(4)}@example.com"
    first = {"email": guest, "name": "?"}
    answers = [
        _calls("core__invite_member", first),
        _calls("core__invite_member", {**first, "role": "recruiter"}),
    ]
    asked = _scripted(
        core, monkeypatch, lambda n: answers[n] if n < 2 else {"content": "دعوت فرستاده شد."}
    )
    started = await core.http.post(
        f"{V1}/agents/runs",
        json={
            "agent": "resana.hire_copilot",
            "message": f"{guest} را با نقش recruiter دعوت کن",
        },
        headers=person.auth(org),
    )
    assert started.status_code == 201, started.text
    run_id = started.json()["id"]
    waiting = await _until(core, person, run_id, {"awaiting_approval", "failed", "succeeded"})
    assert waiting["status"] == "awaiting_approval", waiting

    # nobody was asked about the call without a role; the model was told what it lacks
    assert "role: needed" in json.dumps(asked[1].messages, ensure_ascii=False)
    calls = {c.status: c for c in await _tool_calls(core, run_id)}
    assert set(calls) == {"failed", "pending_approval"}
    card = await core.http.get(
        f"{V1}/approvals/{calls['pending_approval'].approval_id}", headers=person.auth(org)
    )
    assert card.json()["payload"] == {"email": guest, "role": "recruiter"}
    assert card.json()["not_said"] == [{"field": "name", "known": False}]

    decided = await core.http.post(
        f"{V1}/approvals/{card.json()['id']}/decision",
        json={"decision": "approve"},
        headers=person.auth(org),
    )
    assert decided.status_code == 200, decided.text
    done = await _until(core, person, run_id, {"succeeded", "failed"})
    assert done["status"] == "succeeded", done
    async with core.rt.sessionmaker() as session:
        [sent] = (await session.scalars(select(Invitation).where(Invitation.email == guest))).all()
    assert sent.role == "recruiter"
    await core.deliver_mail()
    [mail] = await core.mailpit.texts_to(guest)
    said = mail["Text"].split("http", 1)[0]
    assert "?," not in said
    assert "? " not in said


async def test_a_change_without_an_answer_is_unknown_and_never_repeated_by_core(
    core: Core, worker: AgentWorker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A product that was too slow may have done it: Core sends the call once. When the model
    asks for the same call again, the product gets the same key and can tell."""
    gateway = type(core.rt.ai.tools)
    resolve = gateway.resolve

    async def writes(self: Any, session: Any, principal: Any, name: str) -> Any:
        spec = await resolve(self, session, principal, name)
        if name == "testprod.send_offer":
            assert spec is not None
            return replace(spec, tool_class="write")
        return spec

    sent: list[tuple[dict[str, Any], str | None]] = []

    async def slow(
        self: Any, product: str, url: str, token: str, tool: str, args: Any, *, key: str | None
    ) -> CallToolResult:
        sent.append((args, key))
        if len(sent) == 1:
            raise ResultUnknownError("testprod.send_offer: timed out")
        return CallToolResult(content=[TextContent(type="text", text='{"ok": true}')])

    monkeypatch.setattr(gateway, "resolve", writes)
    monkeypatch.setattr(Federation, "call_tool", slow)
    person = await _person(core, "Twice Asker")
    one = {"job_id": "job_1", "candidate": "مریم احمدی", "salary": 420000000}
    other = {**one, "candidate": "رضا کریمی"}
    asked = _scripted(
        core,
        monkeypatch,
        lambda n: (
            {"content": "Done"} if n > 2 else _calls("testprod__send_offer", [one, one, other][n])
        ),
    )
    run = await _start(core, person, message="send it")
    ended = await _until(core, person, run["id"], {"succeeded", "failed", "awaiting_approval"})
    assert ended["status"] == "succeeded", ended

    assert [args for args, _ in sent] == [one, one, other]  # each only when the model asked
    keys = [key for _, key in sent]
    assert keys[0]
    assert keys[0] == keys[1] != keys[2]
    told = json.dumps(asked[1].messages[-1], ensure_ascii=False)
    assert "the result is unknown" in told
    assert "unknown" in told
    calls = await _tool_calls(core, run["id"])
    assert [c.status for c in calls] == ["interrupted", "executed", "executed"]


async def test_an_answered_card_is_not_asked_again_in_other_words(
    core: Core, worker: AgentWorker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After a no: not by another wording, not through a plain question. A new message of the
    person opens the matter again."""
    person = await sign_up(core, "Saying No")
    org = await new_org(core, person, f"Saying No {secrets.token_hex(3)}")
    guest = f"guest-{secrets.token_hex(4)}@example.com"
    first = {"email": guest, "name": "مریم احمدی", "role": "recruiter"}
    question = {"title": "Shall I invite Maryam?", "summary": "She was not invited yet."}
    # A mixed turn still needs a summary of the preceding read. Check replay
    # protection even when the model ignores the recorded refusal.
    answers = [
        _calls("core__list_members", {}),
        _calls("core__invite_member", first),
        _calls("core__invite_member", {**first, "name": "خانم احمدی"}),
        _calls("core__request_approval", question),
        {"content": "باشد، دعوت نشد."},
        _calls("core__invite_member", first),
        {"content": "دعوت فرستاده شد."},
    ]
    asked = _scripted(core, monkeypatch, lambda n: answers[n])
    body = {"agent": "resana.hire_copilot", "message": f"{guest} را با نقش recruiter دعوت کن"}
    started = await core.http.post(f"{V1}/agents/runs", json=body, headers=person.auth(org))
    assert started.status_code == 201, started.text
    run_id = started.json()["id"]
    await _until(core, person, run_id, {"awaiting_approval"})

    async def cards() -> list[Approval]:
        async with core.rt.sessionmaker() as session:
            found = select(Approval).where(Approval.run_id == run_id).order_by(Approval.created_at)
            return list((await session.scalars(found)).all())

    async def decide(card: Approval, decision: str) -> None:
        response = await core.http.post(
            f"{V1}/approvals/{card.id}/decision",
            json={"decision": decision, "note": "REVIEW_ONLY" if decision == "reject" else None},
            headers=person.auth(org),
        )
        assert response.status_code == 200, response.text

    [card] = await cards()
    await decide(card, "reject")
    done = await _until(core, person, run_id, {"succeeded", "failed"})
    assert done["status"] == "succeeded", done
    assert [c.id for c in await cards()] == [card.id]
    assert (await cards())[0].note == "REVIEW_ONLY"
    assert "REVIEW_ONLY" not in json.dumps(done["step_list"])
    assert all("REVIEW_ONLY" not in json.dumps(turn.messages) for turn in asked)
    assert SAID_NO in json.dumps(asked[3].messages[-1], ensure_ascii=False)
    assert "Do not ask about it again" in json.dumps(asked[4].messages[-1], ensure_ascii=False)

    more = await core.http.post(
        f"{V1}/agents/runs/{run_id}/messages",
        json={"content": "نظرم عوض شد، دعوتش کن"},
        headers=person.auth(org),
    )
    assert more.status_code == 201, more.text
    await _until(core, person, run_id, {"awaiting_approval"})
    assert len(await cards()) == 2
    await decide((await cards())[1], "approve")
    done = await _until(core, person, run_id, {"succeeded", "failed"})
    assert done["status"] == "succeeded", done
    assert all("REVIEW_ONLY" not in json.dumps(turn.messages) for turn in asked)
    async with core.rt.sessionmaker() as session:
        sent = (await session.scalars(select(Invitation).where(Invitation.email == guest))).all()
    assert len(sent) == 1


async def test_after_a_yes_the_result_is_told_and_nothing_is_done_twice(
    core: Core, worker: AgentWorker, monkeypatch: pytest.MonkeyPatch
) -> None:
    person = await _person(core, "Saying Yes")
    offer = {"job_id": "job_1", "candidate": "مریم احمدی", "salary": 420000000}
    answers = [
        _calls("testprod__send_offer", offer),
        _calls("testprod__send_offer", offer),
        {"content": "پیشنهاد فرستاده شد."},
    ]
    asked = _scripted(core, monkeypatch, lambda n: answers[n])
    run = await _start(core, person, message="پیشنهاد کار را بفرست")
    await _until(core, person, run["id"], {"awaiting_approval"})
    [call] = await _tool_calls(core, run["id"])
    assert call.approval_id
    await _decide(core, person, call.approval_id, decision="approve")
    done = await _until(core, person, run["id"], {"succeeded", "failed", "awaiting_approval"})
    assert done["status"] == "succeeded", done
    assert SAID_YES in json.dumps(asked[2].messages[-1], ensure_ascii=False)
    assert len(await _offers(core, person)) == 1


@pytest.mark.anyio  # said here: the mark conftest.py adds comes too late for parameters
@pytest.mark.parametrize("late", [False, True])
async def test_core_waits_itself_for_a_product_that_is_still_working(
    core: Core, worker: AgentWorker, monkeypatch: pytest.MonkeyPatch, late: bool
) -> None:
    """The model is not woken to ask again; when it takes too long, it is told so."""
    monkeypatch.setattr(gateway_module, "WORKING_PAUSE", 0.05)
    monkeypatch.setattr(gateway_module, "WORKING_SECONDS", 0.5 if late else 30.0)
    sent: list[tuple[str, dict[str, Any], str | None]] = []
    working = {"status": "working", "message": "Call the same tool again."}

    async def slow(
        self: Any, product: str, url: str, token: str, tool: str, args: Any, *, key: str | None
    ) -> CallToolResult:
        sent.append((tool, args, key))
        said: dict[str, Any] = {"jobs": []} if len(sent) > 3 and not late else working
        return CallToolResult(content=[TextContent(type="text", text=json.dumps(said))])

    monkeypatch.setattr(Federation, "call_tool", slow)
    person = await _person(core, "Patient Owner")
    asked = _scripted(
        core, monkeypatch, lambda n: {"content": "x"} if n else _calls("testprod__list_jobs", {})
    )
    run = await _start(core, person, message="jobs")
    ended = await _until(core, person, run["id"], {"succeeded", "failed"})
    assert ended["status"] == "succeeded", ended
    assert len(asked) == 2
    assert len({json.dumps(call, sort_keys=True) for call in sent}) == 1
    told = json.dumps(asked[1].messages[-1], ensure_ascii=False)
    assert ("working" in told) is late
    assert len(sent) == 4 or late
    [call] = await _tool_calls(core, run["id"])
    assert call.status == "executed"


async def test_a_run_that_only_repeats_itself_is_reminded_and_then_ends(
    core: Core, worker: AgentWorker, monkeypatch: pytest.MonkeyPatch
) -> None:
    person = await _person(core, "Tired Owner")
    asked = _scripted(core, monkeypatch, lambda _: _calls("testprod__list_jobs", {}))
    response = await core.http.post(
        f"{V1}/agents/runs",
        json={"agent": AGENT, "message": "یک شغل بساز", "locale": "fa"},
        headers=person.auth(),
    )
    assert response.status_code == 201, response.text
    ended = await _until(core, person, response.json()["id"], {"failed", "budget_exhausted"})
    assert ended["status"] == "failed", ended
    assert ended["error"] == Translator("fa")("agents.no_progress")
    # the first answer was news; then the same four times, and a last word without tools
    assert len(asked) == IDLE_TURNS + 2
    system = [str(request.messages[0]["content"]) for request in asked]
    assert [IDLE_NOTE in s for s in system] == [False, False, False, True, True, False]
    assert [ASK_NOW in s for s in system] == [False] * 5 + [True]
    assert asked[-1].tools is None
    assert "same_as_before" in json.dumps(asked[2].messages)


async def test_a_run_that_does_not_get_further_ends_with_a_question(
    core: Core, worker: AgentWorker, monkeypatch: pytest.MonkeyPatch
) -> None:
    person = await _person(core, "Asked Owner")
    question = "وقت‌ها را دیدم، ولی ساعت ۱۰ در فهرست نبود. همان ساعت ۱۰ را امتحان کنم؟"
    asked = _scripted(
        core,
        monkeypatch,
        lambda n: {"content": question} if n > IDLE_TURNS else _calls("testprod__list_jobs", {}),
    )
    run = await _start(core, person, message="ساعت ۱۰ را رزرو کن")
    ended = await _until(core, person, run["id"], {"succeeded", "failed"})
    assert (ended["status"], ended["output"]["answer"]) == ("succeeded", question), ended
    assert len(asked) == IDLE_TURNS + 2


@pytest.mark.anyio
@pytest.mark.parametrize("finish", ["stop", "length"])
async def test_read_only_report_budget_and_truncation(
    core: Core, worker: AgentWorker, monkeypatch: pytest.MonkeyPatch, finish: str
) -> None:
    """Short recruiter reports use the low-effort route and never publish partial text."""
    person = await _copilot_person(core, "Summary budget")
    asked: list[ChatRequest] = []

    async def capture(request: ChatRequest, **_: Any) -> tuple[ChatResult, None]:
        asked.append(request)
        message = {
            "role": "assistant",
            "content": None,
            **_calls("sort_priorities", {"priority": ["verify_intake", "opening_brief"]}),
        }
        return ChatResult(message, "scripted", "test", None, finish, ModelUsage(0, 0), 1), None

    monkeypatch.setattr(core.rt.ai.gateway, "chat", capture)
    monkeypatch.setattr(ModelRouter, "configured", True)
    response = await core.http.post(
        f"{V1}/agents/runs",
        headers=person.auth(),
        json={
            "agent": "resana.hire_copilot",
            "playbook": "pipeline_snapshot",
            "inputs": {"days": 7},
            "input": {"guidance": "actions"},
            "locale": "en",
        },
    )
    assert response.status_code == 201
    run = await _until(core, person, response.json()["id"], {"failed", "succeeded"})
    assert run["status"] == ("succeeded" if finish == "stop" else "failed")
    assert len(asked) == 1
    assert asked[0].route == "fast"
    assert asked[0].max_tokens is not None
    assert asked[0].max_tokens <= 1536
    # This schema chooses two existing suggestions without executing another tool.
    assert [t["function"]["name"] for t in asked[0].tools or []] == ["sort_priorities"]
    assert sum(s["kind"] == "tool_result" for s in run["step_list"]) == 2
    if finish == "length":
        assert run["output"] is None
    else:
        [selection] = [
            s["payload"]
            for s in run["step_list"]
            if s["kind"] == "assistant" and s["payload"].get("source") == "model"
        ]
        assert selection["priorities"] == ["verify_intake", "opening_brief"]
        assert selection["tool_calls"] == []


@pytest.mark.skipif(not os.getenv("CORE_TEST_CHROMIUM"), reason="requires Chromium")
async def test_copilot_stop_recovery_preserves_long_history_without_replay(
    core: Core, tmp_path: Path
) -> None:
    """A delayed provider response must not conceal an earlier result or repeat a write."""
    from playwright.async_api import async_playwright, expect

    from resana_core.agents import service

    owner = await _copilot_person(core, "Recovery desk")
    created = await core.http.post(
        f"{V1}/agents/runs",
        headers=owner.auth(),
        json={
            "agent": "resana.hire_copilot",
            "playbook": "pipeline_snapshot",
            "inputs": {"days": 7},
            "locale": "en",
        },
    )
    assert created.status_code == 201
    run_id = created.json()["id"]
    # Persist controlled events on a real signed-in run without calling a provider.
    async with core.rt.sessionmaker() as session, session.begin():
        run = await session.get_one(AgentRun, run_id)
        for _ in range(204):
            run.step_seq += 1
            session.add(
                AgentStep(
                    run_id=run.id,
                    seq=run.step_seq,
                    kind="recovered",
                    payload={},
                    created_at=datetime.now(UTC),
                )
            )
        await service.add_step(
            session,
            run,
            "assistant",
            {"tool_calls": [{"id": "read", "name": "core.list_jobs", "arguments": {}}]},
        )
        await service.add_step(
            session,
            run,
            "tool_result",
            {
                "call_id": "read",
                "tool": "core.list_jobs",
                "tool_class": "read",
                "status": "ok",
                "outcome": {"result": {"items": [{"id": "one"}]}},
            },
        )
        await service.finish(
            session,
            run,
            "failed",
            error="PRIVATE_DIAGNOSTIC",
            reason="PRIVATE_DIAGNOSTIC",
            stop_reason="rate_limited",
        )
        total = run.step_seq
    panel = await core.http.get(f"{V1}/copilot/runs/{run_id}", headers=owner.auth())
    assert panel.status_code == 200
    assert panel.json()["stop_reason"] == "rate_limited"
    assert "PRIVATE_DIAGNOSTIC" not in panel.text
    assert [s["status"] for s in panel.json()["steps"]] == ["ok"]
    out = Path(os.environ.get("CAPTURE_WORKSPACE", str(tmp_path)))
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        context = await browser.new_context(has_touch=True, reduced_motion="reduce")
        await context.add_cookies(
            [
                {"name": k, "value": v, "url": core.base_url}
                for k, v in owner.browser.cookies.items()
            ]
        )
        page = await context.new_page()
        page.set_default_timeout(6000)
        for lang, width in (("en", 1440), ("fa", 320)):
            await page.set_viewport_size({"width": width, "height": 900})
            await page.goto(f"{core.base_url}/copilot?org={owner.org_id}&run={run_id}&lang={lang}")
            receipt = page.locator("#cp-recovery")
            await expect(receipt).to_have_attribute("data-reason", "rate_limited")
            await expect(receipt).to_be_visible()
            await expect(page.locator("#cp-steps [data-kind=tool_result]")).to_have_count(1)
            await expect(page.locator(f'#cp-steps [data-seq="{total}"]')).to_have_count(1)
            assert "PRIVATE_DIAGNOSTIC" not in (await page.locator("body").text_content() or "")
            details = receipt.locator("details > summary")
            await details.press("Enter")
            await expect(receipt.locator("li")).to_contain_text("core.list_jobs")
            again = receipt.locator("button[data-refresh]")
            async with page.expect_response(
                lambda r: f"/agents/runs/{run_id}?" in r.url and r.request.method == "GET"
            ):
                await again.tap()
            await expect(again).to_be_enabled()
            await expect(receipt.locator("li")).to_have_count(1)
            await expect(receipt.locator("[role=status]")).not_to_be_empty()
            assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
            await receipt.scroll_into_view_if_needed()
            await page.screenshot(path=out / f"recovery-{lang}-{width}.png", animations="disabled")
        await browser.close()
    async with core.rt.sessionmaker() as session:
        unchanged = await session.get_one(AgentRun, run_id)
        assert unchanged.step_seq == total
        assert unchanged.status == "failed"
        assert not await session.scalar(select(AgentRun).where(AgentRun.parent_run_id == run_id))


@pytest.mark.anyio
@pytest.mark.parametrize("parallel", [False, True])
async def test_approved_offer_with_lost_receipt_blocks_further_model_actions(
    core: Core, worker: AgentWorker, monkeypatch: pytest.MonkeyPatch, parallel: bool
) -> None:
    """The product actually stores an offer. Only the reply is lost."""
    person = await _person(core, "Uncertain Receipt")
    original = Federation.call_tool
    sent: list[str | None] = []

    async def lose_response(
        self: Federation,
        product: str,
        url: str,
        token: str,
        tool: str,
        args: Any,
        *,
        key: str | None,
    ) -> CallToolResult:
        reply = await original(self, product, url, token, tool, args, key=key)
        if product == "testprod" and tool == "send_offer":
            sent.append(key)
            raise ResultUnknownError("Unconfirmed offer")
        return reply

    monkeypatch.setattr(Federation, "call_tool", lose_response)
    offer = {"job_id": "job_backend", "candidate": "Mina Ramin", "salary": 1200}
    first = _calls("testprod__send_offer", offer)
    if parallel:
        follow = _calls("testprod__list_jobs", {})["tool_calls"][0]
        first["tool_calls"].append({**follow, "id": "after"})
    asked = _scripted(core, monkeypatch, lambda n: first if not n else {"content": "Offer sent."})
    run = await _start(core, person, message="Send the offer")
    waiting = await _until(core, person, run["id"], {"awaiting_approval", "failed"})
    assert waiting["status"] == "awaiting_approval"
    assert not await _offers(core, person)
    await _decide(core, person, waiting["pending_approvals"][0], decision="approve")
    done = await _until(core, person, run["id"], {"succeeded", "failed"})
    assert [o["candidate"] for o in await _offers(core, person)] == ["Mina Ramin"]
    assert len(sent) == 1
    assert sent[0]
    assert done["status"] == "failed"
    assert done["stop_reason"] == "delivery_unconfirmed"
    assert done["step_list"][-1]["payload"]["stop_reason"] == "delivery_unconfirmed"
    assert len(asked) == 1
    assert [call.status for call in await _tool_calls(core, run["id"])] == ["interrupted"]
    assert not done["pending_approvals"]
    if parallel:
        assert any(
            s["payload"].get("status") == "skipped"
            for s in done["step_list"]
            if s["kind"] == "tool_result"
        )


@pytest.mark.anyio
@pytest.mark.parametrize(("lang", "phrase"), [("en", "not approved"), ("fa", "تأیید نشد")])
async def test_single_refused_action_returns_a_verified_receipt_without_another_model_turn(
    core: Core, worker: AgentWorker, monkeypatch: pytest.MonkeyPatch, lang: str, phrase: str
) -> None:
    person = await _person(core, "One decision")
    proposal = {"job_id": "job_1", "candidate": "Mina", "salary": 800}
    asked = _scripted(
        core,
        monkeypatch,
        lambda n: (
            _calls("testprod__send_offer", proposal)
            if n == 0
            else {"content": "Offer sent successfully."}
        ),
    )
    body = {"agent": AGENT, "message": "Send Mina the offer", "locale": lang}
    response = await core.http.post(f"{V1}/agents/runs", json=body, headers=person.auth())
    assert response.status_code == 201
    run = response.json()["id"]
    wait = await _until(core, person, run, {"awaiting_approval"})
    [approval_id] = wait["pending_approvals"]
    await _decide(core, person, approval_id, decision="reject", note="PRIVATE_REJECTION_NOTE")
    done = await _until(core, person, run, {"succeeded", "failed"})
    assert done["status"] == "succeeded", done
    assert await _offers(core, person) == []
    assert len(asked) == 1
    assert phrase in done["output"]["answer"]
    assert "PRIVATE_REJECTION_NOTE" not in done["output"]["answer"]
    assert len(await _tool_calls(core, run)) == 1
    steps, status = await _stream(core, person, run)
    assert status == "succeeded"
    assistant = [s for s in steps if s["kind"] == "assistant"]
    assert assistant[-1]["payload"] == {
        "content": done["output"]["answer"],
        "source": "receipt",
        "tool_calls": [],
    }
