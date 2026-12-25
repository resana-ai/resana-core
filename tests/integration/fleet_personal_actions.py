"""Private OpenSandbox exercise of delegated Talent actions and approval receipts.

A person signs in to Core, which claims each real private Copilot run. Drive the
gateway directly so retries are deterministic. No model or external recipient
participates. Read back the changes through each product's first-party API.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from fleet_personal import _client, seed_jooya
from fleet_talent import _waiting_application
from harness import Core, Person
from test_agent_runtime import V1, _decide, _run

from resana_core.agents.runtime import AgentWorker
from resana_core.mcp.gateway import Outcome, Principal
from resana_core.models import AgentRun

_AGENT = "resana.talent_copilot"
_ME = "/api/v1/me"
_MASIR = "masir.goals:read masir.goals:write masir.resources:write masir.settings:write"
_JOOYA = "jooya.opportunities:read jooya.applications:read jooya.settings:read"


@dataclass(slots=True)
class Turn:
    core: Core
    actor: Principal

    async def call(self, index: int, tool: str, **args: Any) -> Outcome:
        return await self.core.rt.ai.tools.call(
            self.actor, tool, args, call_id=f"{index}:0", step_seq=index
        )

    async def read(self, index: int, tool: str, **args: Any) -> dict[str, Any]:
        response = await self.call(index, tool, **args)
        assert response.tool_class == "read", tool
        assert response.status == "ok", (tool, response.status)
        assert isinstance(response.result, dict)
        return response.result

    async def write(self, index: int, tool: str, **args: Any) -> dict[str, Any]:
        first = await self.call(index, tool, **args)
        assert first.tool_class == "write", tool
        assert first.status == "ok", (tool, first.status)
        assert not first.approval_id
        assert first.tool_call_id
        again = await self.call(index, tool, **args)
        assert again.status == first.status
        assert again.result == first.result
        assert again.tool_call_id == first.tool_call_id
        assert isinstance(first.result, dict)
        return first.result


@asynccontextmanager
async def _turn(core: Core, owner: Person, locale: str, case: str) -> AsyncIterator[Turn]:
    definition = core.rt.ai.definitions.get(await core.rt.registry(), _AGENT)
    assert definition is not None
    worker = AgentWorker(core.rt, worker_id="private-talent-actions", concurrency=1)
    created = await core.http.post(
        f"{V1}/agents/runs",
        json={"agent": _AGENT, "message": "Private gateway check " + case, "locale": locale},
        headers=owner.auth(),
    )
    assert created.status_code == 201, (case, created.status_code)
    rid = created.json()["id"]
    assert await worker.claim() == rid
    try:
        async with core.rt.sessionmaker() as session:
            run = await session.get_one(AgentRun, rid)
            assert run.private
            assert run.on_behalf_of == owner.user_id
            assert run.org_id == owner.org_id
            assert run.status == "running"
            assert run.lease_owner == worker.id
            actor = worker.principal(run, definition)
        yield Turn(core, actor)
    finally:
        # Close with the public cancellation API. Never continue this conversation
        # into free-form inference, even if an assertion interrupted the exercise.
        cancelled = await core.http.post(f"{V1}/agents/runs/{rid}/cancel", headers=owner.auth())
        assert cancelled.status_code == 200
        async with core.rt.sessionmaker() as session:
            current = await session.get_one(AgentRun, rid)
            assert current.cancel_requested or current.status == "cancelled"
            running = current.status == "running"
        if running:
            await worker.drive(rid)
        final = await _run(core, owner, rid)
        assert final["status"] == "cancelled"
        assert not final["pending_approvals"]
        assert final["usage"]["model_calls"] == 0
    print("FLEET_PERSONAL", case, locale, "gateway", flush=True)


async def _get(client: httpx.AsyncClient, path: str) -> Any:
    response = await client.get(path)
    assert response.status_code == 200, (path, response.status_code)
    return response.json()


async def _library(core: Core, owner: Person, api: httpx.AsyncClient) -> None:
    path = _ME + "/library"
    assert await _get(api, path) == []
    values = {"title": "الگوریتم‌ها", "author": "رابرت سجویک", "format": "book"}
    async with _turn(core, owner, "fa", "masir-library") as turn:
        added = await turn.write(1, "masir.add_library_item", **values)
        item_id = added["result"]["id"]
        await turn.write(2, "masir.update_library_item", item_id=item_id, progress=40)
        (item,) = await _get(api, path)
        expected = {**values, "id": item_id, "progress": 40}
        assert all(item[k] == v for k, v in expected.items())
        read = await turn.read(3, "masir.list_my_library")
        (book,) = read["result"]
        assert all(book[k] == v for k, v in expected.items())

    path = _ME + "/settings/notifications"
    changes = {"quiet_hours_start": "22:00:00", "quiet_hours_end": "08:00:00"}
    initial = await _get(api, path)
    previous = {k: initial[k] for k in changes}
    assert previous != changes
    async with _turn(core, owner, "en", "masir-quiet-hours") as turn:
        for i, values_to_set in enumerate((changes, previous), 1):
            await turn.write(2 * i - 1, "masir.update_reminder_settings", **values_to_set)
            after = await _get(api, path)
            shown = (await turn.read(2 * i, "masir.get_reminder_settings"))["result"]
            assert all(after[k] == shown[k] == v for k, v in values_to_set.items())


async def _study(core: Core, owner: Person, api: httpx.AsyncClient, decision: str) -> None:
    path = _ME + "/study-groups"
    group = "گروه پایتون" if decision == "approve" else "گروه داده"
    created = await api.post(path, json={"name": group})
    assert created.status_code == 201
    group_id = created.json()["id"]

    async def topics() -> list[dict[str, Any]]:
        (row,) = (g for g in await _get(api, path) if g["id"] == group_id)
        assert row["members"] == 1
        assert row["organiser"]
        assert row["name"] == group
        return list(row["topics"])

    assert await topics() == []
    tool = "masir.add_group_topic"
    due = (datetime.now(UTC).date() + timedelta(days=5)).isoformat()
    proposal = {"group_id": group_id, "title": "دکوراتورها", "due_on": due}
    async with _turn(core, owner, "fa", "masir-topic-" + decision) as turn:
        pending = await turn.call(1, tool, **proposal)
        assert pending.status == "pending_approval"
        assert pending.approval_id
        assert pending.tool_class == "outward"
        assert await topics() == []
        card = await _get_approval(core, owner, pending.approval_id)
        assert card["action"] == tool
        assert card["run_id"] == turn.actor.run_id
        assert all(card["payload"][key] == val for key, val in proposal.items())
        for _ in range(2):
            await _decide(core, owner, pending.approval_id, decision=decision)
        result = await turn.call(1, tool, **proposal)
        same = await turn.call(1, tool, **proposal)
        assert same.status == result.status
        assert same.result == result.result
        if decision == "reject":
            assert result.status == "rejected"
            assert await topics() == []
        else:
            assert result.status == "ok"
            (topic,) = await topics()
            assert topic["title"] == proposal["title"]
            assert topic["due_on"] == due


async def _get_approval(core: Core, owner: Person, identifier: str) -> dict[str, Any]:
    response = await core.http.get(f"{V1}/approvals/{identifier}", headers=owner.auth())
    assert response.status_code == 200
    return dict(response.json())


def _read_only(turn: Turn, product: str, scope: str) -> Turn:
    assert scope.startswith(product + ".")
    assert scope.endswith(":read")
    kept = [s for s in turn.actor.scope.split() if not s.startswith(product + ".")]
    return Turn(turn.core, replace(turn.actor, scope=" ".join([*kept, scope])))


async def _check_inventory(turn: Turn, product: str, size: int) -> None:
    registry = await turn.core.rt.registry()
    declared = registry.products[product].tools
    assert len(declared) == size
    visible = {
        spec.name: spec.tool_class
        for spec in await turn.core.rt.ai.tools.tools(turn.actor)
        if spec.product == product
    }
    assert visible == {f"{product}.{key}": value for key, value in declared.items()}


async def _resumes(core: Core, owner: Person, api: httpx.AsyncClient) -> None:
    async with _turn(core, owner, "en", "vitrin-create") as turn:
        await _check_inventory(turn, "vitrin", 76)
        limited = _read_only(turn, "vitrin", "vitrin.resumes:read")
        visible = {spec.name for spec in await core.rt.ai.tools.tools(limited.actor)}
        assert "vitrin.list_resumes" in visible
        assert visible.isdisjoint(
            {"vitrin.add_career_fact", "vitrin.import_resume_text", "vitrin.create_resume"}
        )
        title = "Platform engineering"
        result = await turn.write(1, "vitrin.create_resume", title=title)
        actual = await _get(api, "/v1/resumes/" + result["id"])
        assert actual["title"] == title
        found = await turn.read(2, "vitrin.get_resume", resume_id=result["id"])
        assert found["title"] == title

    tool = "vitrin.add_career_fact"
    proposal = {"type": "skill", "payload": {"name": "PostgreSQL"}}
    for decision, lang in (("reject", "en"), ("approve", "fa")):
        async with _turn(core, owner, lang, "vitrin-facts-" + decision) as turn:
            assert await _get(api, "/v1/facts") == []
            pending = await turn.call(1, tool, **proposal)
            assert pending.status == "pending_approval"
            assert pending.tool_class == "critical"
            assert pending.approval_id
            card = await _get_approval(core, owner, pending.approval_id)
            assert card["action"] == tool
            assert card["run_id"] == turn.actor.run_id
            assert card["payload"]["payload"] == proposal["payload"]
            assert await _get(api, "/v1/facts") == []
            await _decide(core, owner, pending.approval_id, decision=decision)
            first = await turn.call(1, tool, **proposal)
            again = await turn.call(1, tool, **proposal)
            assert first.tool_call_id == again.tool_call_id
            assert first.status == again.status
            assert first.result == again.result
            facts = await _get(api, "/v1/facts")
            if decision == "reject":
                assert first.status == "rejected"
                assert facts == []
                continue
            assert first.status == "ok"
            (fact,) = facts
            assert fact["status"] == "confirmed"
            assert fact["payload"]["name"] == "PostgreSQL"
            observed = await turn.read(2, "vitrin.list_career_facts")
            assert [row["fact_id"] for row in observed["items"]] == [fact["id"]]


async def _triage(core: Core, owner: Person, api: httpx.AsyncClient, key: str) -> None:
    path = "/v1/opportunities/" + key
    item = await _get(api, path)
    assert item["status"] == "discovered"
    async with _turn(core, owner, "fa", "jooya-triage") as turn:
        found = await turn.read(1, "jooya.list_jooya_opportunities")
        assert found["total"] == 1
        (opening,) = found["opportunities"]
        assert opening["opportunity_id"] == key
        assert opening["title"] == item["title"]
        await turn.write(
            2, "jooya.dismiss_opportunity", opportunity_id=key, reason="not_interested"
        )
        assert (await _get(api, path))["status"] == "dismissed"
        await turn.write(3, "jooya.save_opportunity", opportunity_id=key)
        assert (await _get(api, path))["status"] == "saved"
        visible = await turn.read(4, "jooya.list_jooya_opportunities", status=["saved"])
        assert visible["total"] == 1
        assert visible["opportunities"][0]["opportunity_id"] == key

    async with _turn(core, owner, "en", "jooya-limits") as turn:
        current = await turn.read(1, "jooya.list_jooya_applications")
        assert current["total"] == 0
        assert current["applications"] == []
        before = await _get(api, "/v1/rules")
        await _check_inventory(turn, "jooya", 60)
        # A narrower delegation must keep its limits after warming discovery.
        reduced = _read_only(turn, "jooya", "jooya.settings:read")
        visible = {spec.name for spec in await core.rt.ai.tools.tools(reduced.actor)}
        assert "jooya.list_rules" in visible
        assert "jooya.create_rule" not in visible
        assert "jooya.prepare_application" not in visible
        denied = await reduced.call(2, "jooya.create_rule", kind="title_has", value="Example")
        assert denied.status in {"denied", "error"}
        assert not denied.approval_id
        assert denied.error != "product_unavailable"
        assert await _get(api, "/v1/rules") == before
        await turn.read(3, "jooya.list_rules")
        await turn.write(4, "jooya.create_rule", kind="title_has", value="Example")
        after = await _get(api, "/v1/rules")
        assert len(after) == len(before) + 1
        (rule,) = [row for row in after if row["kind"] == "title_has" and row["value"] == "Example"]
        assert rule["status"] == "active"
        await turn.write(5, "jooya.delete_rule", rule_id=rule["id"])
        assert await _get(api, "/v1/rules") == before

    # No outbound workers or application records in this private fixture.
    async with _turn(core, owner, "fa", "jooya-stop") as turn:
        emergency = "/v1/emergency/status"
        assert (await _get(api, emergency))["status"] != "paused"
        stopped = await turn.write(1, "jooya.pause_jooya", scope="all")
        assert stopped["paused"] is True
        assert stopped["scope"] == "all"
        actual = await _get(api, emergency)
        assert actual["status"] == "paused"
        assert actual["pause_scope"] == "all"
        assert stopped["cancelled_queue_count"] == stopped["frozen_approvals_count"] == 0
        current = await turn.read(2, "jooya.list_jooya_applications")
        assert current["total"] == 0
        assert current["applications"] == []


async def exercise(core: Core, owner: Person, seeds: dict[str, str]) -> None:
    assert core.rt.settings.env == "test"
    assert core.base_url == "http://127.0.0.1:25190"
    assert set(seeds) == {"jaryan", "masir", "jooya"}
    core.rt.ai.tools.federation.forget()
    async with _client(core, owner, "masir", 25215, _MASIR) as api:
        await _library(core, owner, api)
        for decision in ("reject", "approve"):
            await _study(core, owner, api, decision)
    views = "vitrin.resumes:read vitrin.facts:read"
    async with _client(core, owner, "vitrin", 25212, views) as api:
        await _resumes(core, owner, api)
    async with _client(core, owner, "jooya", 25213, _JOOYA) as api:
        await _triage(core, owner, api, seeds["jooya"])


async def library_browser(core: Core, member: Person, owner: Person, org: str) -> None:
    """A private report in two languages, backed by Masir and driven through the Core worker."""
    from playwright.async_api import async_playwright, expect
    from test_agent_runtime import _tool_calls
    from test_agent_widgets import _capture, _page

    assert member.org_id == owner.org_id == org
    async with _client(core, member, "masir", 25215, _MASIR) as api:
        for title, pct in (("SQL", 0), ("الگوریتم‌ها", 40), ("UX Research", 100)):
            created = await api.post(
                _ME + "/library",
                json={
                    "title": title,
                    "author": "Example Press",
                    "progress": pct,
                    "notes": "PRIVATE-NOTE",
                    "url": "https://private.example.test/course",
                },
            )
            assert created.status_code == 201
    worker = AgentWorker(core.rt, worker_id="private-library", concurrency=1)
    core.rt.ai.tools.federation.forget()
    registry = await core.rt.registry()
    base = registry.products["masir"].public_url
    assert base
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        for lang, width in (("en", 1440), ("fa", 375)):
            page = await _page(browser, core, member)
            await page.set_viewport_size({"width": width, "height": 900})
            requests = []
            page.on(
                "request",
                lambda req, captured=requests: (
                    captured.append(req.method)
                    if req.method == "POST" and req.url.endswith("/agents/runs")
                    else None
                ),
            )
            await page.goto(f"{core.base_url}/products/masir?lang={lang}&org={org}")
            guide = page.locator(".guide-related a[href*='playbook=masir_library']")
            await expect(guide).to_be_visible()
            await guide.click()
            await expect(page.locator("#cp-playbook")).to_have_value("masir_library")
            assert not requests
            async with page.expect_response(
                lambda r: r.request.method == "POST" and r.url.endswith("/agents/runs")
            ) as started:
                await page.locator("#cp-start-button").click()
            response = await started.value
            assert response.status == 201
            rid = (await response.json())["id"]
            assert await worker.claim() == rid
            await worker.drive(rid)
            done = await _run(core, member, rid)
            assert done["status"] == "succeeded"
            assert done["usage"]["model_calls"] == 0
            assert done["agent"] == _AGENT
            assert done["input"]["playbook"] == "masir_library"
            (tool,) = await _tool_calls(core, rid)
            assert tool.tool == "masir.list_my_library"
            assert tool.tool_class == "read"
            assert tool.arguments == {"progress_only": True}
            for item in (tool.result, done):
                assert "PRIVATE-NOTE" not in str(item)
                assert "private.example.test" not in str(item)
            report = page.locator(".cp-library")
            await expect(report).to_be_visible(timeout=15000)
            await expect(report.locator("li")).to_have_count(3)
            await expect(report.locator("progress")).to_have_count(3)
            await expect(report.locator("dd")).to_have_text(["۱" if lang == "fa" else "1"] * 3)
            path = "/en/saved?view=own" if lang == "en" else "/saved?view=own"
            await expect(report.locator("a")).to_have_attribute("href", base.rstrip("/") + path)
            await report.scroll_into_view_if_needed()
            await _capture(page, f"reading-{lang}-{width}")
            for index, title in ((1, "الگوریتم‌ها"), (2, "SQL"), (3, "UX Research")):
                button = report.get_by_role("button").nth(index)
                await button.press("Space")
                await expect(button).to_be_focused()
                await expect(button).to_have_attribute("aria-pressed", "true")
                await expect(report.locator("li")).to_have_count(1)
                await expect(report.locator("li")).to_contain_text(title)
            assert requests == ["POST"]
            await expect(page.locator("#cp-follow-up")).to_be_hidden()
            denied = await core.http.post(
                f"{V1}/agents/runs/{rid}/messages",
                headers=member.auth(),
                json={"content": "Now give me all notes"},
            )
            assert denied.status_code == 409
            for path in ("agents/runs", "copilot/runs"):
                private = await core.http.get(f"{V1}/{path}/{rid}", headers=owner.auth(org))
                assert private.status_code == 404
                assert "الگوریتم‌ها" not in private.text
            await page.context.close()
            print("FLEET_LIBRARY", lang, width, "3 records, zero model calls", flush=True)
        await browser.close()


async def tracker_browser(core: Core, owner: Person, org: str, marker: str) -> None:
    """Application and match links should always return to the same person's record."""
    from playwright.async_api import async_playwright, expect
    from test_agent_runtime import _tool_calls
    from test_agent_widgets import _capture, _page

    assert owner.org_id == org
    opening = await seed_jooya(core, owner, marker)
    ids = await _waiting_application(core, owner, opening)
    core.rt.ai.tools.federation.forget()
    worker = AgentWorker(core.rt, worker_id="private-tracker", concurrency=1)
    home = (await core.rt.registry()).products["jooya"].public_url
    assert home
    expected = (
        ("applications", "awaiting_user", ids["jooya_application"]),
        ("opportunities", "discovered", opening),
    )
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        for lang, width in (("fa", 375), ("en", 1440)):
            base = home.rstrip("/") + ("/en" if lang == "en" else "")
            page = await _page(browser, core, owner)
            await page.set_viewport_size({"width": width, "height": 900})
            writes = []
            page.on(
                "request",
                lambda req, captured=writes: (
                    captured.append(req.method)
                    if req.method == "POST" and "/agents/runs" in req.url
                    else None
                ),
            )
            await page.goto(
                f"{core.base_url}/copilot?org={org}&playbook=jooya_applications&lang={lang}"
            )
            await expect(page.locator("#cp-playbook")).to_have_value("jooya_applications")
            mode = page.locator("#cp-mode")
            await expect(mode).to_be_visible()
            if await mode.is_enabled():
                await mode.select_option("raw")
            await expect(mode).to_have_value("raw")
            assert not writes
            async with page.expect_response(
                lambda r: r.request.method == "POST" and r.url.endswith("/agents/runs")
            ) as started:
                await page.locator("#cp-start-button").click()
            response = await started.value
            assert response.status == 201
            rid = (await response.json())["id"]
            assert await worker.claim() == rid
            await worker.drive(rid)
            done = await _run(core, owner, rid)
            assert done["status"] == "succeeded"
            assert done["usage"]["model_calls"] == 0
            assert not done["pending_approvals"]
            assert done["agent"] == _AGENT
            calls = await _tool_calls(core, rid)
            assert [c.tool for c in calls] == [
                "jooya.list_jooya_applications",
                "jooya.list_jooya_opportunities",
            ]
            assert all(c.tool_class == "read" and c.status == "executed" for c in calls)
            for group, status, key in expected:
                panel = page.locator(f'.cp-job-tracker[data-group="{group}"]')
                await expect(panel).to_be_visible(timeout=15000)
                row = panel.locator("li a")
                await expect(row).to_have_attribute("href", f"{base}/{group}/{key}")
                await expect(row).to_contain_text(marker)
                await panel.locator("select").select_option(status)
                query = panel.get_by_role("searchbox")
                await query.fill("NoMatch")
                await expect(row).to_have_count(0)
                await query.fill(f"EXAMPLE {marker}")
                await expect(row).to_have_count(1)
                await query.clear()
                await row.focus()
                await expect(row).to_be_focused()
                assert await panel.evaluate("el=>el.scrollWidth <= el.clientWidth+1")
                await _capture(page, f"jooya-{group}-{lang}-{width}")
            rules = page.locator('.cp-job-links a[href$="/settings/rules"]')
            await expect(rules).to_have_attribute("href", f"{base}/settings/rules")
            assert writes == ["POST"]
            await page.context.close()
            print("FLEET_TRACKER", lang, width, "2 reads, zero model calls", flush=True)
        await browser.close()
