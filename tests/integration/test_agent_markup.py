"""Keep model-authored tool markup out of a real run's answer and activity stream."""

from dataclasses import replace
from typing import Any

import pytest
from harness import Core
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from test_agent_runtime import _calls, _person, _scripted, _start, _tool_calls, _until
from test_agent_runtime import worker as worker

from resana_core.agents import runtime
from resana_core.agents.runtime import AgentWorker
from resana_core.ai.router import ChatRequest, ChatResult
from resana_core.i18n import Translator
from resana_core.models import AgentStep

pytestmark = pytest.mark.integration


async def test_markup_is_neither_executed_nor_published_as_a_result(
    core: Core,
    worker: AgentWorker,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    person = await _person(core, "Markup Reader")
    leaked = "<tool_call>testprod__send_offer<arg_key>salary</arg_key><arg_value>1</arg_value></tool_call>"
    asked = _scripted(
        core, monkeypatch, lambda n: {"content": leaked} if n else _calls("testprod__list_jobs", {})
    )
    # The scripted provider bypasses the live model ledger. Count its requests
    # so the second turn is genuinely the last one under the two-step budget.
    read_usage = runtime.usage_of

    async def usage(session: AsyncSession, run_id: str) -> runtime.Usage:
        actual = await read_usage(session, run_id)
        actual.model_calls = len(asked)
        return actual

    monkeypatch.setattr(runtime, "usage_of", usage)
    run = await _start(
        core, person, message="Use testprod.list_jobs to find open jobs", budget={"max_steps": 2}
    )
    done = await _until(
        core, person, run["id"], {"succeeded", "failed", "budget_exhausted", "awaiting_approval"}
    )
    assert done["status"] == "failed"
    assert done["error"] == Translator("en")("agents.invalid_tool_reply")
    assert "<tool_call>" not in str(done["output"])
    assert len(asked) == 2
    assert asked[0].tools
    assert asked[0].tools[0]["function"]["name"] == "testprod__list_jobs"
    assert asked[1].tools is None
    calls = await _tool_calls(core, run["id"])
    assert [(c.tool, c.status) for c in calls] == [("testprod.list_jobs", "executed")]
    async with core.rt.sessionmaker() as session:
        steps = await session.scalars(select(AgentStep.payload).filter_by(run_id=run["id"]))
        assert "<tool_call>" not in str(steps.all())


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("reason", "action", "locale"),
    [
        ("length", False, "fa"),
        ("length", True, "en"),
        ("content_filter", False, "en"),
        ("error", True, "fa"),
        ("tool_calls", False, "en"),
        ("stop", False, "fa"),
    ],
)
async def test_interrupted_turn_does_not_publish_or_execute_partial_output(
    core: Core,
    worker: AgentWorker,
    monkeypatch: pytest.MonkeyPatch,
    reason: str,
    action: bool,
    locale: str,
) -> None:
    person = await _person(core, "Interrupted Reader")
    fragment = "Incomplete model output"
    payload = (
        _calls("testprod__list_jobs", {})
        if action
        else {"content": "  " if reason == "stop" else fragment}
    )
    asked = _scripted(core, monkeypatch, lambda n: payload if n == 0 else {"content": "Done"})
    base = core.rt.ai.gateway.chat

    async def interrupted(request: ChatRequest, **kwargs: Any) -> tuple[ChatResult, str | None]:
        result, log_id = await base(request, **kwargs)
        return replace(result, finish_reason=reason), log_id

    monkeypatch.setattr(core.rt.ai.gateway, "chat", interrupted)
    response = await core.http.post(
        "/platform/v1/agents/runs",
        json={"agent": "testprod.offer_bot", "locale": locale, "message": "List my jobs"},
        headers=person.auth(),
    )
    assert response.status_code == 201
    run_id = response.json()["id"]
    done = await _until(
        core, person, run_id, {"failed", "succeeded", "awaiting_approval", "budget_exhausted"}
    )
    assert done["status"] == "failed"
    assert len(asked) == 1
    assert done["error"] == Translator(locale)("agents.interrupted_response")
    assert not done["pending_approvals"]
    assert not await _tool_calls(core, run_id)
    assert fragment not in str(done["output"])
    assert fragment not in str(done["step_list"])
