"""The compact product header can prepare a workflow but cannot start one."""

import os
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from harness import Core
from playwright.async_api import Page, async_playwright, expect
from test_agent_runtime import _copilot_person

from resana_core.web.core import HIRE, SHARED, TALENT

pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(not os.getenv("CORE_TEST_CHROMIUM"), reason="requires Chromium"),
]


async def test_copilot_context_and_bilingual_header_navigation(core: Core) -> None:
    owner = await _copilot_person(core, "North Studio")
    org = owner.org_id
    assert org
    errors: list[str] = []
    writes: list[str] = []
    capture = os.getenv("CAPTURE_WORKSPACE")
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        ctx = await browser.new_context(
            has_touch=True, reduced_motion="reduce", color_scheme="dark"
        )
        page = await ctx.new_page()
        page.set_default_timeout(4000)
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on(
            "request",
            lambda req: (
                writes.append(req.method)
                if "/agents/runs" in req.url and req.method != "GET"
                else None
            ),
        )
        action = page.locator("header [data-header-copilot]")
        nav = page.locator("#topnav")
        toggle = page.locator(".nav-toggle")

        async def fits(width: int) -> None:
            await page.set_viewport_size({"width": width, "height": 850})
            clipped = await page.locator(".topbar-inner").evaluate("""header => {
                const buttons = [...header.querySelectorAll("a, summary, button")]
                  .filter(node => !node.closest(".feature-menu,.menu-panel") && node.offsetWidth);
                const rects = buttons.map(node => node.getBoundingClientRect());
                return buttons.filter((node, i) => {
                    const r = rects[i];
                    return r.left < -1 || r.right > innerWidth+1 || r.width < 1 ||
                        rects.slice(i+1).some(b => Math.min(b.right,r.right)-Math.max(b.left,r.left)>1
                            && Math.min(b.bottom,r.bottom)-Math.max(b.top,r.top)>1);
                }).map(node => node.outerHTML.slice(0,64));
            }""")
            assert not clipped, (width, clipped)
            assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth+1")
            await expect(action).to_be_visible()
            box = await action.bounding_box()
            assert box
            assert box["height"] >= 42
            assert box["width"] >= 42

        def params(url: str | None) -> dict[str, list[str]]:
            assert url
            parsed = urlsplit(url)
            assert parsed.path == "/copilot"
            assert not parsed.netloc
            assert not parsed.fragment
            return parse_qs(parsed.query)

        # A product guide starts with an allowlisted task. Never copy user-entered URL values.
        workflows: set[str] = set()
        for product in (*HIRE, *SHARED, *TALENT):
            response = await page.goto(
                f"{core.base_url}/products/{product}?lang=en&org=org_other&task=PRIVATE"
            )
            assert response, product
            assert response.ok, product
            query = params(await action.get_attribute("href"))
            assert set(query) == {"lang", "playbook"}
            assert query["lang"] == ["en"]
            expected = page.locator(".manual article a[href^='/copilot?']").first
            assert params(await expected.get_attribute("href")) == query
            workflows.add(query["playbook"][0])
        assert len(workflows) == len((*HIRE, *SHARED, *TALENT))
        for lang in ("fa", "en"):
            await page.goto(f"{core.base_url}/products?lang={lang}&org=org_other")
            await page.evaluate("document.fonts.ready")
            assert params(await action.get_attribute("href")) == {"lang": [lang]}
            for width in (320, 375, 768, 1371, 1440):
                await fits(width)

        await ctx.add_cookies(
            [
                {"name": k, "value": v, "url": core.base_url}
                for k, v in owner.browser.cookies.items()
            ]
        )
        for lang in ("en", "fa"):
            url = f"{core.base_url}/orgs/{org}?lang={lang}&org=org_other"
            await page.goto(url)
            await page.evaluate("document.fonts.ready")
            assert params(await action.get_attribute("href")) == {"lang": [lang], "org": [org]}
            for width in (320, 768, 1371):
                await fits(width)
            for width in (375, 1440):
                await fits(width)
                mobile = width == 375
                if mobile:
                    await toggle.tap()
                await expect(nav).to_be_visible()
                for menu in ("hiring", "career", "agent", "connect", "doc"):
                    summary = nav.locator(f"#{menu}-menu summary")
                    links = nav.locator(f"#{menu}-menu .feature-menu a")
                    await summary.focus()
                    await summary.press("ArrowDown")
                    await expect(links.first).to_be_focused()
                    await page.keyboard.press("ArrowDown")
                    await expect(links.nth(1)).to_be_focused()
                    await page.keyboard.press("End")
                    await expect(links.last).to_be_focused()
                    await page.keyboard.press("Home")
                    await expect(links.first).to_be_focused()
                    await page.keyboard.press("Escape")
                    await expect(summary).to_be_focused()
                    await expect(links.first).to_be_hidden()
                    await summary.tap()
                    await expect(links.first).to_be_visible()
                    assert await nav.locator("details[open]").count() == 1
                    assert await links.evaluate_all("""nodes => nodes.every(link => {
                        const b = link.getBoundingClientRect();
                        return b.left >= -1 && b.right <= innerWidth+1 && b.height >= 42
                            && link.innerText.trim() && link.scrollWidth <= link.clientWidth+1;
                    })""")
                    if menu == "agent":
                        choices = nav.locator("#agent-menu a[data-workflow]")
                        assert await choices.count() >= 6
                        for link in await choices.all():
                            task = await link.get_attribute("data-workflow")
                            assert task
                            assert params(await link.get_attribute("href")) == {
                                "org": [org],
                                "lang": [lang],
                                "playbook": [task],
                            }
                        if capture:
                            await summary.scroll_into_view_if_needed()
                            await page.screenshot(
                                path=Path(capture) / f"header-tasks-{lang}-{width}.png",
                                animations="disabled",
                            )
                    await summary.tap()
                    await expect(links.first).to_be_hidden()
                if mobile:
                    await page.keyboard.press("Escape")
                    await expect(toggle).to_be_focused()
                    await expect(nav).to_be_hidden()
                account = page.locator("header .menu summary")
                await account.press("ArrowUp")
                await expect(page.locator("header .menu-panel button").last).to_be_focused()
                await page.keyboard.press("Escape")
                await expect(account).to_be_focused()
            await toggle_action(page, lang, org)
        assert errors == []
        assert writes == []
        await browser.close()


async def toggle_action(page: Page, lang: str, org: str) -> None:
    task = "career_plan" if lang == "fa" else "pipeline_snapshot"
    agent = "resana.talent_copilot" if lang == "fa" else "resana.hire_copilot"
    if lang == "fa":
        await page.set_viewport_size({"width": 375, "height": 850})
        await page.locator(".nav-toggle").tap()
    await page.locator("#agent-menu summary").tap()
    await page.locator(f'[data-workflow="{task}"]').tap()
    await expect(page.locator("#cp-agent")).to_have_value(agent, timeout=10000)
    await expect(page.locator("#cp-org")).to_have_value(org)
    await expect(page.locator("#cp-playbook")).to_have_value(task)
    await expect(page.locator("html")).to_have_attribute("lang", lang)


async def test_product_guide_filter_respects_keyboard_focus_and_ime(core: Core) -> None:
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await browser.new_page(has_touch=True, reduced_motion="reduce")
        page.set_default_timeout(5000)
        for lang, width, term in (("fa", 375, "كـادر"), ("en", 1440, "kadr")):
            await page.set_viewport_size({"width": width, "height": 840})
            await page.goto(f"{core.base_url}/guide?lang={lang}")
            box = page.locator("#guide-filter")
            folders = page.locator(".guide-folders details")
            items = page.locator(".guide-folders [data-guide]:visible")
            origin = page.locator(".atlas-toggle").first
            await origin.focus()
            await page.keyboard.press("/")
            await expect(box).to_be_focused()
            await folders.first.locator("summary").click()
            await expect(folders.first).not_to_have_attribute("open", "")
            await box.fill("no guide has this exact phrase")
            await expect(items).to_have_count(0)
            await expect(page.locator("#guide-missing")).to_be_visible()
            await box.press("Enter")
            await expect(box).to_be_focused()
            await box.fill(term)
            await expect(items).to_have_count(1)
            await expect(items.first).to_have_attribute("href", "/products/kadr")
            await expect(page.locator("#guide-count")).to_have_text(
                "۱ راهنما" if lang == "fa" else "1 guide"
            )
            await box.dispatch_event("keydown", {"key": "Enter", "isComposing": True})
            await expect(box).to_be_focused()
            await box.press("ArrowDown")
            await expect(items.first).to_be_focused()
            await page.keyboard.press("Escape")
            await expect(box).to_be_focused()
            await expect(box).to_have_value(term)
            await box.press("Escape")
            await expect(box).to_have_value("")
            await expect(folders.first).not_to_have_attribute("open", "")
            await expect(origin).to_be_focused()
            await page.keyboard.press("/")
            await box.fill(term)
            await box.press("Enter")
            await page.wait_for_url("**/products/kadr")
            await expect(page.locator("article a[href^='/copilot?']").first).to_be_visible()
            assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        await browser.close()
