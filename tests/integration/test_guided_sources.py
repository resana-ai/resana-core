"""Use a signed-in Core and persisted synthetic read events to check the browser.

The controlled events below are not live inference receipts. The connected fleet
suite verifies the same response projection with real tool results separately.
"""

import json
import os
from pathlib import Path

import pytest
from harness import Core, Person
from playwright.async_api import async_playwright, expect
from test_agent_runtime import V1, _copilot_person, _run

from resana_core.agents import service
from resana_core.models import AgentRun

CHANNEL = [
    ("kadr.list_jobs", {"returned": 5, "headcount": 9, "hired_count": 2, "more_pages": True}),
    ("moaref.list_referable_jobs", {"returned": 3, "with_personal_link": 1}),
    ("ahanroba.list_pools", {"returned": 4, "members": 27}),
]
SAVED = [
    ("jaryan.list_saved_jobs", {"returned": 11, "closed": 3, "open": 8}),
    ("jaryan.list_tracked_applications", {"returned": 6, "interview": 2, "with_next_action": 4}),
]


async def report(
    core: Core, person: Person, *, talent: bool = False, failed: bool = False, cut: bool = False
) -> str:
    agent = "resana.talent_copilot" if talent else "resana.hire_copilot"
    response = await core.http.post(
        V1 + "/agents/runs",
        headers=person.auth(),
        json={
            "agent": agent,
            "playbook": "jaryan_saved" if talent else "channel_review",
            "inputs": {} if talent else {"job": "Support"},
            "locale": "fa",
            "input": {"guidance": "risks"},
        },
    )
    assert response.status_code == 201
    key = response.json()["id"]
    assert isinstance(key, str)
    assert key
    async with core.rt.sessionmaker() as session, session.begin():
        run = await session.get_one(AgentRun, key)
        for index, (tool, values) in enumerate(SAVED if talent else CHANNEL):
            call_id = f"measured-{index}"
            await service.add_step(
                session,
                run,
                "assistant",
                {"source": "plan", "tool_calls": [{"id": call_id, "name": tool, "arguments": {}}]},
            )
            await service.add_step(
                session,
                run,
                "tool_result",
                {
                    "call_id": call_id,
                    "tool": tool,
                    "tool_class": "read",
                    "status": "ok",
                    "outcome": {
                        "result": {
                            **values,
                            "internal_label": "ignore-this",
                            "unrelated": 12345678,
                        },
                        **({"cut": True} if cut and index == 1 else {}),
                    },
                },
            )
        if failed:
            await service.finish(session, run, "failed", error="The report was incomplete.")
        else:
            await service.finish(
                session,
                run,
                "succeeded",
                output={"answer": "Review the selected records before following up."},
            )
    return key


async def test_projection_comes_from_complete_read_steps_only(core: Core) -> None:
    person = await _copilot_person(core, "Review desk")
    for talent, count in [(False, 3), (True, 2)]:
        key = await report(core, person, talent=talent, failed=True)
        details = await _run(core, person, key)
        sources = details["guided_sources"]
        assert len(sources) == count
        assert [s["product"] for s in sources] == (
            ["jaryan", "jaryan"] if talent else ["kadr", "moaref", "ahanroba"]
        )
        assert all(s["fields"] for s in sources)
        dump = json.dumps(sources, ensure_ascii=False)
        assert all(x not in dump for x in ("ignore-this", "unrelated", "12345678"))
        simple = await core.http.get(f"{V1}/agents/runs/{key}?steps=false", headers=person.auth())
        assert simple.status_code == 200
        assert "guided_sources" not in simple.json()
        partial = await report(core, person, talent=talent, failed=True, cut=True)
        assert not (await _run(core, person, partial)).get("guided_sources")


@pytest.mark.anyio
@pytest.mark.browser
@pytest.mark.skipif(not os.getenv("CORE_TEST_CHROMIUM"), reason="OpenSandbox Chromium required")
@pytest.mark.parametrize("talent", [True, False])
async def test_review_checked_sources_without_repeating_work(core: Core, talent: bool) -> None:
    person = await _copilot_person(core, "Product walkthrough")
    success = await report(core, person, talent=talent)
    failure = await report(core, person, talent=talent, failed=True)
    output = os.getenv("CAPTURE_SOURCES")
    errors = []
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        ctx = await browser.new_context(
            has_touch=True, reduced_motion="reduce", color_scheme="dark"
        )
        await ctx.add_cookies(
            [
                {"name": k, "value": v, "url": core.base_url}
                for k, v in person.browser.cookies.items()
            ]
        )
        page = await ctx.new_page()
        page.set_default_timeout(5700)
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        writes = []
        page.on(
            "request",
            lambda r: (
                writes.append(r.method)
                if r.method not in ("GET", "HEAD") and "/agents/runs" in r.url
                else None
            ),
        )
        for lang, width in (
            ("fa", 375),
            ("en", 1440),
            ("en", 320),
            ("fa", 1440),
            ("en", 375),
            ("fa", 320),
        ):
            await page.set_viewport_size({"width": width, "height": 960})
            for rid in (success, failure):
                await page.goto(
                    f"{core.base_url}/copilot?org={person.org_id}&run={rid}&lang={lang}"
                )
                await expect(page.locator("#cp-run")).to_have_attribute(
                    "data-status", "succeeded" if rid == success else "failed"
                )
                reserve = page.locator("#cp-reserve")
                if rid == failure:
                    await expect(page.locator("#cp-brief")).to_be_hidden()
                    recovery = page.locator("#cp-recovery")
                    await expect(recovery).to_be_visible()
                    assert not await recovery.evaluate("""el=>Array.from(el.childNodes).some(node=>
                       node.nodeType===Node.TEXT_NODE && /^(null|undefined)$/.test(node.nodeValue.trim()))""")
                    assert await recovery.evaluate("""el=>Array.from(el.querySelectorAll('button,summary')).every(c=>{
                        const b=c.getBoundingClientRect()
                        return !b.width || (b.height>=44 && b.left>=-1 && b.right<=innerWidth+1)
                    })""")
                elif talent:
                    await expect(reserve).to_be_hidden()
                    await expect(page.locator("#cp-calendar")).to_have_attribute(
                        "href", f"/account/calendar?lang={lang}"
                    )
                else:
                    await expect(reserve).to_have_attribute(
                        "href", f"/orgs/{person.org_id}/focus/{rid}?lang={lang}"
                    )
                    await expect(page.locator("#cp-calendar")).to_be_hidden()
                panel = page.locator("#cp-sources")
                await expect(panel).to_be_visible()
                summary = panel.locator("summary")
                if rid == success:
                    assert not await panel.evaluate("el=>el.open")
                    if width < 480:
                        await summary.tap()
                    else:
                        await summary.focus()
                        await summary.press("Enter")
                tabs = panel.locator("button[data-source]")
                await expect(tabs).to_have_count(2 if talent else 3)
                await expect(tabs.first).to_have_attribute("aria-pressed", "true")
                if width < 480:
                    await tabs.last.tap()
                else:
                    await tabs.first.focus()
                    await tabs.first.press("End")
                    await expect(tabs.last).to_be_focused()
                await expect(tabs.last).to_have_attribute("aria-pressed", "true")
                await expect(panel.locator("dl")).to_contain_text(
                    ("۴" if talent else "۲۷") if lang == "fa" else ("4" if talent else "27")
                )
                product = "jaryan" if talent else "ahanroba"
                await expect(panel.locator("a[data-guide]")).to_have_attribute(
                    "href", f"/products/{product}?lang={lang}"
                )
                await page.evaluate("document.fonts.ready")
                assert await panel.evaluate("""el=>el.scrollWidth<=el.clientWidth+1 &&
                    [...el.querySelectorAll('button,a,summary')].every(c=>{
                    let b=c.getBoundingClientRect();return b.height>=44 && b.left>=-1 && b.right<=innerWidth+1})""")
                if output and width in (375, 1440) and rid == failure:
                    file = Path(output) / f"{'talent' if talent else 'hire'}-{lang}-{width}.png"
                    await panel.evaluate("el=>el.scrollIntoView({block:'center'})")
                    await page.screenshot(path=file, animations="disabled")
                await tabs.last.press("Home")
                await expect(tabs.first).to_be_focused()
                await expect(tabs.first).to_have_attribute("aria-pressed", "true")
                if not talent:
                    await expect(panel.locator("[data-pages]")).to_be_visible()
                await tabs.first.press("ArrowLeft" if lang == "fa" else "ArrowRight")
                await expect(tabs.nth(1)).to_be_focused()
                await expect(tabs.nth(1)).to_have_attribute("aria-pressed", "true")
                if width == 1440:
                    links = [panel.locator("a[data-guide]")]
                    if rid == success:
                        links.append(page.locator("#cp-calendar") if talent else reserve)
                    for link in links:
                        target = await link.get_attribute("href")
                        assert target
                        response = await ctx.request.get(core.base_url + target, max_redirects=0)
                        assert response.status == 200, (target, response.status)
                await page.locator("#cp-new").click()
                await expect(panel).to_be_hidden()
                await expect(tabs).to_have_count(0)
        await browser.close()
    assert not writes
    assert not errors
