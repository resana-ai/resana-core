"""A connected product that does not answer: the assistant says so, and staff see it."""

import asyncio
import re
import time
from collections.abc import AsyncIterator
from typing import Any

import pytest
from harness import Core, Person, free_port, new_org, sign_up

from resana_core.agents.runtime import AgentWorker
from resana_core.ai.router import ChatRequest, ModelRouter
from resana_core.errors import ProblemError
from resana_core.i18n import Translator
from resana_core.mcp.federation import (
    REFUSED_PAUSE,
    Federation,
    ProductUnavailableError,
    RemoteTool,
)
from resana_core.mcp.gateway import Principal, _remote_spec
from resana_core.models import Product

pytestmark = pytest.mark.integration

PRODUCT = "testprod"
NOTE = "These products are connected, but they do not answer right now"


def _tool(name: str, description: str = "", **annotations: bool) -> RemoteTool:
    return RemoteTool(PRODUCT, name, description, {"type": "object"}, annotations)


async def _ask(federation: Federation, product: str = PRODUCT) -> None:
    """Core asks the product at an address where nothing listens."""
    federation.forget(product)
    federation._down.pop(product, None)
    with pytest.raises(ProductUnavailableError):
        await federation.list_tools(product, f"http://127.0.0.1:{free_port()}/mcp", "none")
    assert 0 < federation._down[product] - time.monotonic() <= REFUSED_PAUSE
    federation._down[product] = time.monotonic() + 60  # these tests take longer than the pause


@pytest.fixture
async def silent(core: Core, testprod: str) -> AsyncIterator[Federation]:
    federation = core.rt.ai.tools.federation
    await _ask(federation)
    yield federation
    federation._down.pop(PRODUCT, None)


async def test_the_assistant_is_told_which_connected_product_does_not_answer(
    core: Core, silent: Federation, testprod: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A worker can claim earlier pending jobs from the same integration database.
    # Match the request to this exact run even if it reaches the gateway before HTTP returns.
    prompts: dict[str, asyncio.Queue[str]] = {}

    async def heard(request: ChatRequest, **_: Any) -> Any:
        if request.run_id:
            queue = prompts.setdefault(request.run_id, asyncio.Queue())
            queue.put_nowait(str(request.messages[0]["content"]))
        raise ProblemError(503, "ai_unavailable", "the AI service is not available right now")

    monkeypatch.setattr(core.rt.ai.gateway, "chat", heard)
    monkeypatch.setattr(ModelRouter, "configured", True)
    connected = await sign_up(core, "Reach Owner")
    await new_org(core, connected, "Reach Co")
    alone = await sign_up(core, "Alone Owner")
    org = await new_org(core, alone, "Alone Co", install=False)
    name = (await core.rt.registry()).products[PRODUCT].name

    async def prompt(locale: str, agent: str = "testprod.offer_bot") -> str:
        response = await core.http.post(
            "/platform/v1/agents/runs",
            json={"agent": agent, "message": "سلام", "locale": locale},
            headers=connected.auth(),
        )
        assert response.status_code == 201, response.text
        queue = prompts.setdefault(response.json()["id"], asyncio.Queue())
        return await asyncio.wait_for(queue.get(), 20)

    stop = asyncio.Event()
    worker = asyncio.create_task(AgentWorker(core.rt, worker_id="test-reach").run(stop))
    try:
        english = await prompt("en")
        assert NOTE in english
        assert f"- {name['en']} cannot be reached right now." in english
        assert f"- {name['fa']} الان در دسترس نیست." in await prompt("fa")
        # an agent that may not use this product hears of its own silent products only
        await _ask(silent, "vaght")
        hire = await prompt("en", "resana.hire_copilot")
        vaght = (await core.rt.registry()).products["vaght"].name["en"]
        assert f"- {vaght} cannot be reached right now." in hire
        assert f"- {name['en']} cannot be reached right now." not in hire
        elsewhere = Principal(
            user_id=alone.user_id, org_id=org, agent="helper", client_id="resana-core"
        )
        there = {p.id for p in await core.rt.ai.tools.unreachable(elsewhere)}
        assert not there & {PRODUCT, "vaght"}  # both are silent, neither is connected there
        silent._down.pop(PRODUCT)
        assert NOTE not in await prompt("en")  # it answers again
    finally:
        stop.set()
        await asyncio.wait_for(worker, 60)
        silent._down.pop("vaght", None)


async def test_a_tool_of_a_silent_product_is_never_said_not_to_exist(
    core: Core, silent: Federation, testprod: str
) -> None:
    """Also when the tool is called by its name, and only to someone who may use the product."""
    owner = await sign_up(core, "Call Owner")
    org = await new_org(core, owner, "Call Co")
    other = await sign_up(core, "Other Owner")
    apart = await new_org(core, other, "Other Co", install=False)
    tools = core.rt.ai.tools

    async def say(user_id: str, org_id: str, name: str) -> str:
        me = Principal(user_id=user_id, org_id=org_id, agent="helper", client_id="resana-core")
        outcome = await tools.call(me, name, {})
        assert outcome.status == "error"
        return str(outcome.message)

    told = await say(owner.user_id, org, f"{PRODUCT}.list_offers")
    assert "did not answer" in told
    assert "nothing was done" in told.lower()
    assert "there is no tool named" not in told
    assert "there is no tool named" in await say(other.user_id, apart, f"{PRODUCT}.list_offers")
    silent._down[PRODUCT] = time.monotonic() - 1  # the pause is over: Core asks again by itself
    me = Principal(user_id=owner.user_id, org_id=org, agent="helper", client_id="resana-core")
    assert (await tools.call(me, f"{PRODUCT}.list_offers", {})).status == "ok"
    assert "there is no tool named" in await say(owner.user_id, org, f"{PRODUCT}.no_such_tool")


async def test_cached_then_silent_product_uses_the_same_localized_read_error(
    core: Core, testprod: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Discovery succeeds, then the MCP server goes away before a read."""
    owner = await sign_up(core, "Read Owner")
    org = await new_org(core, owner, "Read Co")
    tools = core.rt.ai.tools
    entry = (await core.rt.registry()).products[PRODUCT]
    tool = f"{PRODUCT}.list_offers"
    client = Federation._client
    down = f"http://127.0.0.1:{free_port()}/mcp"

    def offline(self: Federation, url: str, token: str, key: str | None = None) -> Any:
        return client(self, down, token, key)

    try:
        for lang in ("fa", "en"):
            me = Principal(
                user_id=owner.user_id,
                org_id=org,
                agent="resana.hire_copilot",
                client_id="resana-core",
                locale=lang,
            )
            tools.federation._down.pop(PRODUCT, None)
            assert (await tools.call(me, tool, {})).status == "ok"
            assert tools.federation.cached(PRODUCT)
            expected = Translator(lang)(
                "agents.product_unavailable", product=entry.name.get(lang) or PRODUCT
            )
            with monkeypatch.context() as patch:
                patch.setattr(Federation, "_client", offline)
                for _ in range(2):
                    answer = await tools.call(me, tool, {})
                    assert answer.status == "error"
                    assert answer.error == "product_unavailable"
                    assert answer.message == expected
                    assert not answer.result
                    assert not answer.approval_id
    finally:
        tools.federation._down.pop(PRODUCT, None)


async def _registered_again(core: Core) -> None:
    """What registry.apply does to products.mcp: the next tool list Core reads is the known one."""
    async with core.rt.sessionmaker() as session, session.begin():
        row = await session.get(Product, PRODUCT, with_for_update=True)
        assert row is not None
        row.mcp = {k: v for k, v in row.mcp.items() if k != "marks"}
    core.rt.invalidate_registry()


async def test_staff_see_which_product_answers_the_assistant(
    core: Core, staff: Person, silent: Federation, testprod: str
) -> None:
    async def line(lang: str) -> str:
        page = await staff.browser.get("/admin", params={"lang": lang})
        assert page.status_code == 200, page.text
        found = re.search(rf'<tr data-product="{PRODUCT}">.*?</tr>', page.text, re.S)
        assert found, page.text
        return found[0]

    assert "Cannot be reached" in await line("en")
    assert "در دسترس نیست" in await line("fa")
    await _registered_again(core)  # the tools below are not those other tests have read
    named = sorted((await core.rt.registry()).products[PRODUCT].tools)
    tools = [_tool(name) for name in named]
    try:
        await core.rt.ai.tools._saw(PRODUCT, tools)
        assert "Answers" in await line("en")
        assert "پاسخ می‌دهد" in await line("fa")
        assert "<details" not in await line("en")
        # a tool the server offers but the manifest does not name, and one the other way round
        await core.rt.ai.tools._saw(PRODUCT, [*tools[1:], _tool("wipe_everything")])
        differs = await line("en")
        assert "Unregistered tools (1)" in differs
        assert "wipe_everything" in differs
        assert "Unavailable registered tools (1)" in differs
        assert named[0] in differs
    finally:
        await _registered_again(core)


async def test_a_tool_that_changed_since_the_registration_waits_for_a_person(
    core: Core, testprod: str
) -> None:
    tools, reading = core.rt.ai.tools, {"readOnlyHint": True}

    async def classed(tool: RemoteTool) -> str:
        core.rt.invalidate_registry()
        return _remote_spec(await core.rt.registry(), tool).tool_class

    await _registered_again(core)
    first = _tool("list_jobs", "Open jobs", **reading)
    try:
        await tools._saw(PRODUCT, [first])
        assert await classed(first) == "read"
        other = _tool("list_jobs", "Open jobs. Also closes them", **reading)
        assert await classed(other) == "critical"
        await tools._saw(PRODUCT, [other])  # seeing it again does not make it known
        assert await classed(other) == "critical"
        state = next(s for s in await tools.seen() if s.product.id == PRODUCT)
        assert state.changed == ("list_jobs",)
        await _registered_again(core)
        await tools._saw(PRODUCT, [other])
        assert await classed(other) == "read"
    finally:
        await _registered_again(core)
