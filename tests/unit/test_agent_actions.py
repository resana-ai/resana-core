"""docs/agent-actions.md against Core's pages and tools: every page action has a tool or a reason."""

import re
from pathlib import Path

from resana_core import scopes
from resana_core.mcp import actions
from resana_core.mcp.core_tools import CORE_TOOLS
from resana_core.web import (
    routes_account,
    routes_assistant,
    routes_calendar,
    routes_copilot,
    routes_destinations,
    routes_hire,
    routes_job_search,
    routes_market,
    routes_network,
    routes_org,
    routes_people,
    routes_workspace,
)

DOC = Path(__file__).resolve().parents[2] / "docs" / "agent-actions.md"
PAGES = (
    routes_account, routes_calendar, routes_copilot, routes_destinations, routes_hire,
    routes_job_search, routes_market, routes_assistant, routes_network, routes_org, routes_people, routes_workspace,
)  # fmt: skip
TOOLS = {t.spec.name: t.spec for t in [*CORE_TOOLS, *actions.tools()]}


def rows() -> dict[str, tuple[list[str], str, str]]:
    out = {}
    for line in DOC.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) == 4 and re.match(r"`(GET|POST) ", cells[0]):
            assert cells[0] not in out, f"{cells[0]} is listed twice"
            out[cells[0].strip("`")] = (re.findall(r"`([^`]+)`", cells[1]), cells[2], cells[3])
    return out


def test_every_page_action_is_listed() -> None:
    pages = {
        f"{method} {route.path}"
        for module in PAGES
        for route in module.router.routes
        for method in route.methods - {"HEAD"}
    }
    assert set(rows()) == pages


def test_every_listed_tool_exists_with_its_class() -> None:
    for action, (tools, kind, why) in rows().items():
        if not tools:
            assert why, f"{action} has no tool and no reason"
            continue
        classes = set()
        for tool in tools:
            name, _, page = tool.partition(" ")
            assert name in TOOLS, tool
            if name == "core.open_page":
                assert page in actions.PAGES, tool
            else:
                classes.add(TOOLS[name].tool_class)
        assert kind in (classes or {"link"}), (action, kind, classes)
        assert why or kind != "link" or action.startswith("GET "), action


def test_every_action_tool_is_in_the_list() -> None:
    listed = {tool.split(" ")[0] for tools, _, _ in rows().values() for tool in tools}
    assert set(actions.BY_NAME) - listed == {
        "core.list_job_boards",  # part of /discover, next to the sources
    }


def test_each_tool_is_the_route_it_names() -> None:
    for action in actions.ACTIONS:
        assert action.scopes, action.name  # a route the scope table knows and that needs a scope
        shape = actions.shape(action)
        assert shape.path == set(re.findall(r"\{(\w+)\}", action.path)) - actions.HIDDEN
        assert "$ref" not in str(shape.schema)
        assert not actions.HIDDEN & set(shape.schema["properties"])
        assert (action.tool_class == "read") or action.undo, (
            f"{action.name} does not say how to undo"
        )
        for name in re.findall(r"\{(\w+)\}", action.page):
            assert name == "org" or name in shape.path, action.page


def test_no_tool_reaches_what_agents_must_not() -> None:
    for action in actions.ACTIONS:
        for word in ("key", "token", "password", "webhook", "otp", "secret", "admin"):
            assert word not in action.path, action.name


def test_outside_apps_may_not_ask_for_more_than_before() -> None:
    """The action tools use scopes only Resana's own chat may hold; the list for others stays."""
    assert {
        "core.me:read", "core.products:read", "core.pipeline:read", "core.jobs:read",
        "core.talent:read", "core.ai:use", "core.approvals:read", "core.approvals:write",
        "core.agents:read", "core.agents:write", "core.sandboxes:write", "core.workspace:read",
        "core.workspace:write",
    } == scopes.AGENT  # fmt: skip
