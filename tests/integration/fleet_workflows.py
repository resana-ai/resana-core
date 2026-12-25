"""Exercise the real playbook executor with the disposable product servers.

This pass deliberately stops at checking what could be sent to the language
model. No provider credentials, outbound workers or approval decisions.
"""

import asyncio
import json
import time
from dataclasses import dataclass
from typing import Any

import fleet_hiring
import fleet_recruiting
import fleet_shared
import fleet_talent
from harness import Core, Person
from sqlalchemy import select
from test_agent_runtime import V1, _run, _tool_calls

from resana_core import scopes
from resana_core.agents import guidance, priorities
from resana_core.agents.definitions import Playbook, render
from resana_core.agents.runtime import AgentWorker
from resana_core.mcp.gateway import Principal
from resana_core.models import AgentStep

_CHECKS = {
    **dict.fromkeys(("fori", "moaref", "niroo"), fleet_hiring.validate_workflow),
    **dict.fromkeys(("kadr", "ahanroba", "pazira"), fleet_recruiting.validate_workflow),
    **dict.fromkeys(("vaght", "sohbat", "tavan", "shafaf", "tik"), fleet_shared.validate_workflow),
    **dict.fromkeys(
        ("masir", "jaryan", "jooya", "separ", "vitrin", "tajrobe"), fleet_talent.validate_workflow
    ),
}


@dataclass(frozen=True, slots=True)
class CheckedRead:
    """The checked evidence and inputs for a later, separately authorized model run."""

    agent: str
    play: Playbook
    inputs: dict[str, Any]
    facts: list[dict[str, Any]]


def _check_result(
    tool: str, raw: dict[str, Any], values: dict[str, Any], marker: str
) -> dict[str, Any]:
    assert not any(key in raw for key in ("error", "truncated", "cut"))
    if tool == "core.list_products":
        assert {r["id"] for r in raw["items"]} == _CHECKS.keys()
        assert all(r["tools"] is True for r in raw["items"])
    elif tool == "core.hiring_overview":
        assert raw["days"] == values["days"]
        assert raw["received"] == 0
        assert raw["open_roles"] == 0
    else:
        _CHECKS[tool.split(".")[0]](tool, raw, values, marker)
    evidence = guidance.evidence(tool, raw)
    assert evidence, tool
    if tool == "shafaf.get_salary_benchmark":
        assert evidence["basis"] == "real"
        assert evidence["pay"] == "net"
        assert "median_range" in evidence
        assert "p50" not in evidence
    elif tool == "jaryan.list_saved_jobs":
        assert evidence["closed"] == 1
        assert evidence["open"] == 1
    return {"tool": tool, "result": evidence}


def _check_model_input(
    play: Playbook, facts: list[dict[str, Any]], marker: str, owner: Person
) -> None:
    assert owner.org_id
    for locale in ("en", "fa"):
        for mode in guidance.MODES:
            limited = guidance.guided(play, mode)
            plan = priorities.plan(play.id, locale, mode, facts)
            messages = plan.messages() if plan else guidance.messages(limited, locale, facts)
            assert messages
            assert all(m["content"] for m in messages)
            payload = json.dumps(messages, ensure_ascii=False)
            for private in (
                marker,
                owner.user_id,
                owner.org_id,
                owner.email,
                "https://",
                "http://",
            ):
                assert private.casefold() not in payload.casefold(), play.id


async def _run_playbook(
    core: Core,
    worker: AgentWorker,
    owner: Person,
    agent: str,
    play: Playbook,
    locale: str,
    values: dict[str, Any],
    marker: str,
) -> CheckedRead:
    inputs = {name: values[name] for name in play.inputs}
    created = await core.http.post(
        f"{V1}/agents/runs",
        json={"agent": agent, "playbook": play.id, "locale": locale, "inputs": inputs},
        headers=owner.auth(),
    )
    assert created.status_code == 201, (play.id, created.status_code)
    run_id = created.json()["id"]
    claimed = await worker.claim()
    assert claimed == run_id
    async with asyncio.timeout(120):
        await worker.drive(run_id)
    run = await _run(core, owner, run_id)
    assert run["org_id"] == owner.org_id
    assert run["on_behalf_of"] == owner.user_id
    assert run["agent"] == agent
    assert run["input"]["playbook"] == play.id
    assert not run["pending_approvals"]
    assert run["usage"]["model_calls"] == 0
    calls = await _tool_calls(core, run_id)
    expected = [step.tool for step in play.steps]
    assert run["status"] == "succeeded", (
        play.id,
        run["status"],
        [(c.tool, c.status) for c in calls],
    )
    assert [c.tool for c in calls] == expected
    async with core.rt.sessionmaker() as session:
        events = list(
            await session.scalars(
                select(AgentStep.payload)
                .where(AgentStep.run_id == run_id, AgentStep.kind == "tool_result")
                .order_by(AgentStep.seq)
            )
        )
    assert [e["tool"] for e in events] == expected
    facts = []
    for step, call, event in zip(play.steps, calls, events, strict=True):
        assert call.org_id == owner.org_id
        assert call.tool_class == "read"
        assert call.status == "executed"
        assert not call.approval_id
        assert not call.error
        assert call.arguments == render(step.arguments, inputs)
        assert event["status"] == "ok"
        assert event["call_id"] == call.call_id
        raw = call.result["value"]
        assert isinstance(raw, dict)
        facts.append(_check_result(call.tool, raw, values, marker))
    _check_model_input(play, facts, marker, owner)
    return CheckedRead(agent, play, inputs, facts)


async def exercise(
    core: Core, owner: Person, org: str, marker: str, seeds: dict[str, str]
) -> dict[str, CheckedRead]:
    checked: dict[str, CheckedRead] = {}
    values: dict[str, Any] = {"days": 7, "job": marker, **seeds}
    for source in (fleet_hiring, fleet_recruiting, fleet_shared, fleet_talent):
        extra = await source.prepare_workflows(core, owner, org, marker, seeds)
        assert values.keys().isdisjoint(extra)
        values.update(extra)
        print("FLEET_PREPARED", source.__name__, flush=True)

    worker = AgentWorker(core.rt, worker_id="private-fleet-guides", concurrency=1)
    gateway = core.rt.ai.tools
    gateway.federation.forget()
    registry = await core.rt.registry()
    assert registry.products.keys() == _CHECKS.keys()
    completed: set[str] = set()
    failures: list[Exception] = []
    counts: list[int] = []
    for agent, topics in guidance.BY_AGENT.items():
        definition = core.rt.ai.definitions.get(registry, agent)
        assert definition is not None
        reader = Principal(
            user_id=owner.user_id,
            org_id=org,
            agent=agent,
            client_id=core.rt.settings.copilot_client_id,
            scope=" ".join(sorted(scopes.AGENT)),
            tools=definition.tools,
        )
        # Refuse a changed playbook before queuing it, even with the test fleet.
        specs = {s.name: s.tool_class for s in await gateway.tools(reader)}
        passed = 0
        for index, task in enumerate(topics):
            start = time.monotonic()
            try:
                play = definition.playbook(task)
                assert play
                assert play.steps
                assert not play.prompt
                assert all(
                    definition.allows_tool(s.tool) and specs[s.tool] == "read" for s in play.steps
                )
                job = marker
                if task in {"shafaf_salary", "offer_checks", "offer_review"}:
                    job = values["salary_job"]
                elif task == "career_plan":
                    job = values["mentor_job"]
                locale = "fa" if index % 2 else "en"
                checked[task] = await _run_playbook(
                    core, worker, owner, agent, play, locale, {**values, "job": job}, marker
                )
                completed.update(s.tool.split(".")[0] for s in play.steps)
            except (AssertionError, KeyError, ValueError, TypeError) as exc:
                exc.add_note(f"Workflow {agent} / {task}")
                failures.append(exc)
                print("FLEET_GUIDE_FAILED", agent, task, type(exc).__name__, flush=True)
                continue
            passed += 1
            print(
                "FLEET_GUIDE",
                agent,
                task,
                len(play.steps),
                round(time.monotonic() - start, 3),
                flush=True,
            )
        counts.append(passed)
    if failures:
        raise ExceptionGroup("Some workflow results were incomplete", failures)
    assert counts == [19, 9]
    assert completed == {"core", *_CHECKS}
    assert len(checked) == sum(counts)
    print("FLEET_GUIDES_COMPLETE", *counts, "no model calls", flush=True)
    return checked
