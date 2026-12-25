"""Check the real signed-in and public navigation maps in Chromium."""

import os
import re
from pathlib import Path

import pytest
from harness import Core, new_org, sign_up
from playwright.async_api import async_playwright, expect

from resana_core.models import Org
from resana_core.web.core import HIRE, SHARED, TALENT

pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(
        not os.getenv("CORE_TEST_CHROMIUM"), reason="Enable the isolated Chromium integration suite"
    ),
]


async def test_section_maps(core: Core) -> None:
    owner = await sign_up(core, "Hiring Team")
    org = await new_org(core, owner, "Studio")
    async with core.rt.sessionmaker() as db:
        company = await db.get(Org, org)
        assert company
        slug = company.slug
    routes = {
        "company": f"/companies/{slug}",
        "landing": "/products",
        "manual": "/guide",
        "discovery": "/discover",
        "jobs": "/jobs",
        **{p: "/products/" + p for p in (*HIRE, *SHARED, *TALENT)},
        "account": "/account",
        **{
            section: "/account/" + section
            for section in [
                "notifications",
                "applications",
                "calendar",
                "apps",
                "resume",
                "security",
                "privacy",
            ]
        },
        **{
            "org-" + section: f"/orgs/{org}/" + section
            for section in [
                "integrations",
                "workflows",
                "billing",
                "members",
                "audit",
                "jobs",
                "verification",
                "destinations",
                "follow-ups",
            ]
        },
    }
    errors: list[str] = []
    output = os.getenv("CAPTURE_ART")
    devices = set()
    product_maps = set()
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
        page.set_default_timeout(6500)
        page.on("pageerror", lambda e: errors.append(str(e)))
        for name, route in routes.items():
            response = await page.goto(core.base_url + route + "?lang=fa")
            assert response, name
            assert response.ok, (name, response.status)
            nodes = page.locator("a[data-device]")  # the headings name a device too
            assert await nodes.count() == 3, name
            objects = await nodes.evaluate_all("list=>list.map(s=>s.dataset.device)")
            assert len(set(objects)) == 3, (route, objects)
            if name in (*HIRE, *SHARED, *TALENT):
                product_maps.add(tuple(objects))
            devices.update(objects)
            # static/iso.js draws the devices; each label is a link to a real place
            drawn = await page.locator("svg[data-iso]").first.evaluate("""svg=>{
                const box=svg.getBBox();
                return svg.querySelectorAll('path,polygon').length>20 && box.width>75 && box.height>60;
            }""")
            assert drawn, name
            assert await nodes.evaluate_all("""nodes=>nodes.every(node=>{
                const href=node.getAttribute('href');
                return href.startsWith('/')||document.querySelector(href);
            })"""), name
            await page.evaluate("document.fonts.ready")
            await page.evaluate("scrollTo(0,0)")
            assert await page.evaluate("document.documentElement.scrollWidth<=innerWidth+1"), name
            if output:
                if name == "landing":
                    await page.locator("#assistant").evaluate(
                        "s=>s.scrollIntoView({block:'center'})"
                    )
                await page.screenshot(
                    path=Path(output) / f"core-art-{name}.png", animations="disabled"
                )
            await nodes.first.hover()
            await expect(nodes.first).to_have_class(re.compile(r"(^|\s)hot(\s|$)"))
            await nodes.first.focus()
            await nodes.first.press("ArrowRight")
            await expect(nodes.nth(1)).to_be_focused()
            zoom = page.locator(".art-zoom")
            await zoom.click()
            await expect(page.locator("dialog[open] .art-sheet")).to_be_visible()
            if output and name in {"org-workflows", "org-integrations", "org-billing", "jobs"}:
                await page.mouse.move(0, 0)
                await page.screenshot(
                    path=Path(output) / f"core-art-{name}-expanded.png", animations="disabled"
                )
            await page.keyboard.press("Escape")
            await expect(zoom).to_be_focused()
            assert await page.locator("dialog[open]").count() == 0
            if name == "org-integrations":
                await nodes.last.click()
                await expect(page.locator("#email-notices")).to_be_focused()
            if name in (*HIRE, *SHARED, *TALENT):
                await nodes.last.click()
                await expect(page.locator("#step-3")).to_be_focused()
            await page.set_viewport_size({"width": 390, "height": 844})
            await page.goto(core.base_url + route + "?lang=en")
            await page.evaluate("document.fonts.ready")
            assert await page.evaluate("document.documentElement.scrollWidth<=innerWidth+1"), name
            if output and name in {
                "org-workflows",
                "org-integrations",
                "org-billing",
                "kadr",
                "manual",
                "calendar",
                "jobs",
                "org-destinations",
                "org-follow-ups",
            }:
                await page.screenshot(
                    path=Path(output) / f"core-art-{name}-mobile.png", animations="disabled"
                )
            if name == "org-workflows":
                # the scene moves only when a person turns it
                scene = page.locator(".art-sheet svg[data-iso]").first
                box, before = await scene.bounding_box(), await scene.inner_html()
                assert box
                middle = (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                await page.mouse.move(*middle)
                await page.mouse.down()
                await page.mouse.move(middle[0] + 90, middle[1], steps=6)
                await page.mouse.up()
                assert await scene.inner_html() != before
                await page.emulate_media(reduced_motion="reduce")
                assert await page.evaluate(
                    "document.querySelector('.art-sheet').getAnimations({subtree:true}).length===0"
                )
                await page.emulate_media(reduced_motion="no-preference")
            await page.set_viewport_size({"width": 1440, "height": 940})
        assert len(product_maps) == len((*HIRE, *SHARED, *TALENT)), product_maps
        assert {
            "microphone",
            "radar",
            "scanner",
            "approval",
            "contract",
            "people",
            "campus",
            "calendar",
            "workflow",
            "compare",
            "report",
            "interview",
            "receipt",
            "certificate",
            "booking",
            "reward",
            "identity",
            "goal",
            "agent",
            "terminal",
            "availability",
            "balance",
            "inbox",
            "cardfile",
        } <= devices
        assert not errors, errors
        await browser.close()
