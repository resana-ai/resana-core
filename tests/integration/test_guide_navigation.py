"""Acceptance checks for the Core guide, directory, workspace and member list.

Everything after test fixture creation is read-only. Both input modes run at
both widths. The second pass over a product's steps hides the pictured devices,
leaving the actual links and corresponding written instructions in place.
"""

import asyncio
import os
import re
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from harness import Core, Person, service
from playwright.async_api import Locator, Page, Route, async_playwright, expect
from sqlalchemy import select
from test_agent_runtime import _copilot_person
from test_guided_sources import report
from test_workspace import _member, _owner

from resana_core.i18n import Translator
from resana_core.models import AuditEvent, Org
from resana_core.web.core import HIRE, SHARED, TALENT

pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(not os.getenv("CORE_TEST_CHROMIUM"), reason="needs Chromium"),
]

_VIEWS = (("en", 375), ("fa", 375), ("en", 1440), ("fa", 1440))
_STAGES = ("ahanroba", "kadr", "vaght", "pazira")
_LABEL = re.compile(r"[A-Za-zآ-غف-ی]")


@asynccontextmanager
async def _reader(core: Core, owner: Person | None = None) -> AsyncIterator[Page]:
    blocked: list[str] = []
    errors: list[str] = []

    async def local(route: Route) -> None:
        request = route.request
        if request.method != "GET" or not request.url.startswith(core.base_url + "/"):
            blocked.append(f"{request.method} {request.resource_type}")
            await route.abort()
        else:
            await route.continue_()

    async with async_playwright() as pw:
        executable = pw.chromium.executable_path
        if not await asyncio.to_thread(Path(executable).is_file):
            executable = "/usr/bin/chromium"
        browser = await pw.chromium.launch(executable_path=executable)
        try:
            ctx = await browser.new_context(
                color_scheme="dark",
                reduced_motion="reduce",
                has_touch=True,
                service_workers="block",
            )
            await ctx.route("**/*", local)
            if owner:
                await ctx.add_cookies(
                    [
                        {"name": k, "value": v, "url": core.base_url}
                        for k, v in owner.browser.cookies.items()
                    ]
                )
            page = await ctx.new_page()
            page.set_default_timeout(5000)
            page.on("pageerror", lambda exc: errors.append(type(exc).__name__))
            yield page
            assert not errors, errors
            assert not blocked, blocked
        finally:
            await browser.close()


async def _visit(page: Page, core: Core, path: str, lang: str, width: int) -> None:
    await page.set_viewport_size({"width": width, "height": 844 if width == 375 else 960})
    joint = "&" if "?" in path else "?"
    response = await page.goto(f"{core.base_url}{path}{joint}lang={lang}", timeout=20000)
    assert response, (path, lang, width)
    assert response.ok, (path, lang, width, response.status)
    assert urlsplit(page.url).path == urlsplit(path).path, (path, lang, width)
    await expect(page.locator("html")).to_have_attribute("lang", lang)
    await expect(page.locator("html")).to_have_attribute("dir", "rtl" if lang == "fa" else "ltr")
    await page.evaluate("document.fonts.ready")
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), (
        path,
        lang,
        width,
    )


async def _focus(node: Locator) -> None:
    """Do not scroll on the user's behalf when checking keyboard reach."""
    await expect(node).to_be_focused()
    await expect(node).to_be_in_viewport()
    await expect(node).to_have_accessible_name(_LABEL)
    assert await node.evaluate("""e => {
        const r = e.getBoundingClientRect();
        const hit = document.elementFromPoint(r.x+r.width/2, r.y+r.height/2);
        return e.contains(hit) && r.left >= -1 && r.right <= innerWidth+1;
    }"""), await node.evaluate("e => [e.tagName, e.getBoundingClientRect().toJSON()]")


async def _activate(control: Locator, touch: bool) -> None:
    if touch:
        await control.tap()
    else:
        await control.focus()
        await _focus(control)
        await control.press("Enter")


async def _diagram(figure: Locator, count: int) -> None:
    await figure.scroll_into_view_if_needed()
    image = figure.locator("svg.iso-scene[data-live]")
    await expect(image).to_be_visible()
    await expect(figure.locator("a[data-pin]")).to_have_count(count)
    # Observe the rendered geometry while idle, including JS-driven motion.
    assert await image.evaluate("""async svg => {
        const frame = () => new Promise(done => requestAnimationFrame(done));
        await frame(); await frame();
        const pose = () => Array.from(svg.querySelectorAll("path,polygon,[transform]"),
          n => [n.getAttribute("d"), n.getAttribute("points"), n.getAttribute("transform")].join()
        ).join("|");
        const before = pose();
        await new Promise(done => setTimeout(done, 100));
        return matchMedia("(prefers-reduced-motion: reduce)").matches
          && before.length > 30 && before === pose()
          && !svg.getAnimations({subtree:true}).some(a => a.playState === "running");
    }""")
    for pin in await figure.locator("a[data-pin]").all():
        await expect(pin).to_have_accessible_name(_LABEL)
        await pin.tap(trial=True)


async def _zoom(page: Page, figure: Locator, touch: bool) -> None:
    zoom = figure.locator(".art-zoom,.scene-expand")
    expanded = page.locator(".art-map dialog[open],.scene-figure.expanded")
    await _activate(zoom, touch)
    await expect(expanded).to_have_count(1)
    await expect(zoom).to_have_attribute("aria-expanded", "true")
    await _focus(zoom)
    await page.keyboard.press("Shift+Tab")
    await _focus(figure.locator("a[data-pin]").last)
    await page.keyboard.press("Escape")
    await expect(expanded).to_have_count(0)
    await expect(zoom).to_have_attribute("aria-expanded", "false")
    await _focus(zoom)


async def test_all_product_guides_reach_the_written_steps(core: Core) -> None:
    for lang, width in _VIEWS:
        async with _reader(core) as page:
            t = Translator(lang)
            labels = ("شروع", "انجام", "مرور") if lang == "fa" else ("Start", "Work", "Review")
            for product in (*HIRE, *SHARED, *TALENT):
                await _visit(page, core, f"/products/{product}", lang, width)
                sheet = page.locator(".manual-intro .art-map")
                await _diagram(sheet, 3)
                pins = sheet.locator("a[data-pin]")
                await pins.first.focus()
                await page.keyboard.press("ArrowUp")
                await _focus(pins.last)
                await page.keyboard.press("ArrowDown")
                await _focus(pins.first)
                await _zoom(page, sheet, touch=width == 375)
                steps = page.locator("article li[id^=step-]")
                await expect(steps).to_have_count(3)
                keys = [f"guide.{product}{n}" for n in range(1, 4)]
                assert all(t.has(key) for key in keys)
                await expect(steps.locator("span")).to_have_text([t(key) for key in keys])
                for hide_image in (False, True):
                    if hide_image:
                        await sheet.locator("svg.iso-scene").evaluate(
                            "svg => svg.style.visibility = 'hidden'"
                        )
                        await expect(sheet.locator("svg.iso-scene")).to_be_hidden()
                    for index, label in enumerate(labels):
                        pin = pins.nth(index)
                        fragment = f"#step-{index + 1}"
                        await expect(pin).to_have_attribute("href", fragment)
                        await expect(pin).to_have_accessible_name(re.compile(label))
                        await _activate(pin, touch=(width == 375) != hide_image)
                        step = steps.nth(index)
                        await expect(step).to_be_focused()
                        await expect(step.locator("span")).to_be_in_viewport()
                        assert page.url.endswith(fragment), (product, lang, width, fragment)


async def test_guide_directory_search_and_recovery(core: Core) -> None:
    async with _reader(core) as page:
        for lang, width in _VIEWS:
            for touch in (True, False):
                await _visit(page, core, "/guide", lang, width)
                diagram = page.locator(".manual-intro .art-map")
                await _diagram(diagram, 3)
                await _zoom(page, diagram, touch)
                for group in ("hire", "shared"):
                    anchor = f"#{group}-guides"
                    await _activate(diagram.locator(f'a[href="{anchor}"]'), touch)
                    target = page.locator(anchor)
                    await expect(target).to_be_focused()
                    await expect(target.locator("h2")).to_be_in_viewport()
                    await expect(target.locator("a").first).to_be_visible()
                box = page.locator("#guide-filter")
                folder = page.locator(".guide-folders details").first
                if touch:
                    await box.tap()
                else:
                    await box.focus()
                await expect(folder).to_be_visible()
                await _activate(folder.locator("summary"), touch)
                await expect(folder).not_to_have_attribute("open", "")
                origin = page.locator(".atlas-toggle").first
                await origin.focus()
                await page.keyboard.press("/")
                await _focus(box)
                await box.fill("missing directory 20331")
                await expect(page.locator("#guide-missing")).to_be_in_viewport()
                await box.press("Enter")
                await _focus(box)
                term = "كـادر" if lang == "fa" else "Kadr"
                await box.fill(term)
                result = page.locator(".guide-folders [data-guide]:visible")
                await expect(result).to_have_count(1)
                await expect(result).to_have_attribute("href", "/products/kadr")
                await expect(page.locator("#guide-count[role=status]")).to_have_text(
                    "۱ راهنما" if lang == "fa" else "1 guide"
                )
                await box.dispatch_event("keydown", {"key": "Enter", "isComposing": True})
                await _focus(box)
                await box.press("ArrowDown")
                await _focus(result)
                await page.keyboard.press("Escape")
                await _focus(box)
                await expect(box).to_have_value(term)
                await box.press("Escape")
                await expect(box).to_have_value("")
                await expect(folder).not_to_have_attribute("open", "")
                await _focus(origin)
                if touch:
                    await box.tap()
                else:
                    await page.keyboard.press("/")
                await box.fill(term)
                if touch:
                    await result.tap()
                else:
                    await box.press("Enter")
                await page.wait_for_url("**/products/kadr")
                await expect(page.locator(".manual-intro h1")).to_have_text(
                    "کادر" if lang == "fa" else "Kadr"
                )


async def _journey(page: Page, core: Core, path: str, lang: str, width: int) -> None:
    await _visit(page, core, path, lang, width)
    figure = page.locator(".scene-figure")
    # On the desk the caption sits above the scene on phones. A longer
    # caption must not move a link away from the person's finger on focus.
    if path != "/products":
        offsets = []
        for pin in await figure.locator("a[data-marker]").all():
            await pin.focus()
            offsets.append(
                await figure.evaluate("e => Math.round(scrollY + e.getBoundingClientRect().top)")
            )
        assert max(offsets) - min(offsets) <= 1, (lang, width, offsets)
    await _diagram(figure, 4)
    await _zoom(page, figure, touch=width == 375)
    # Each pictured marker is a direct link to the guide, even on the desk.
    for touch in (False, True):
        for stage in _STAGES:
            guide = f"/products/{stage}"
            marker = figure.locator(f'a[data-marker="{stage}"]')
            await expect(marker).to_have_attribute("href", guide)
            await _activate(marker, touch)
            await page.wait_for_url(core.base_url + guide)
            await expect(page.locator(".manual-intro h1")).to_be_visible()
            await expect(page.locator("article #step-1")).to_be_visible()
            await _visit(page, core, path, lang, width)

    # The separate text controls lead to descriptions on the directory.
    # On a desk they lead to the workspace task instead.
    await figure.locator("svg.iso-scene").evaluate("svg => svg.style.visibility = 'hidden'")
    stages = page.locator("button[data-stage]")
    await stages.first.focus()
    await page.keyboard.press("ArrowLeft" if lang == "fa" else "ArrowRight")
    await _focus(stages.nth(1))
    await page.keyboard.press("End")
    await _focus(stages.last)
    await page.keyboard.press("Home")
    await _focus(stages.first)
    note = page.locator(".scene-note a")
    for index, stage in enumerate(_STAGES):
        button = stages.nth(index)
        await expect(button).to_have_attribute("data-stage", stage)
        await _activate(button, touch=width == 375)
        await expect(button).to_have_attribute("aria-pressed", "true")
        caption = await button.get_attribute("data-info")
        assert caption
        await expect(page.locator(".scene-note span")).to_have_text(caption)
        if path == "/products":
            await expect(note).to_have_attribute("href", f"#{stage}")
            await _activate(note, touch=width == 375)
            panel = page.locator(f"details.product#{stage}")
            await _focus(panel.locator("summary"))
            destination = f"/products/{stage}"
            link = panel.locator(f'a[href="{destination}"]')
            await expect(link).to_be_visible()
            await expect(link).to_have_accessible_name(_LABEL)
            await _activate(link, touch=width == 375)
        else:
            target = await button.get_attribute("data-destination")
            expected = {
                "ahanroba": {"/discover"},
                "kadr": {f"{path}/jobs", "/products/kadr"},
                "vaght": {"/products/vaght"},
                "pazira": {"/products/pazira"},
            }
            assert target
            assert target in expected[stage]
            destination = target
            await expect(note).to_have_attribute("href", destination)
            await _activate(note, touch=width == 375)
        await page.wait_for_url(core.base_url + destination)
        await expect(page.locator("main h1").first).to_be_visible()
        await _visit(page, core, path, lang, width)
        await figure.locator("svg.iso-scene").evaluate("svg => svg.style.visibility = 'hidden'")


async def test_public_journey_and_assistant_routes(core: Core) -> None:
    for lang, width in _VIEWS:
        async with _reader(core) as page:
            await _journey(page, core, "/products", lang, width)
            choices = page.locator("#assistant .art-map")
            await _diagram(choices, 3)
            await _zoom(page, choices, touch=width == 375)
            # Confirm the handoff link only. Starting a Copilot session is outside this test.
            await expect(choices.locator("a[data-pin=agent]")).to_have_attribute(
                "href", f"/copilot?lang={lang}"
            )
            for key, section in (("tools", "tools"), ("workflow", "workflows")):
                pin = choices.locator(f'a[data-pin="{key}"]')
                destination = f"/static/reference/index.html?section={section}&lang={lang}"
                await expect(pin).to_have_attribute("href", destination)
                await _activate(pin, touch=width == 375)
                await page.wait_for_url(core.base_url + destination)
                await expect(
                    page.locator(f'#modes button[data-section="{section}"]')
                ).to_have_attribute("aria-pressed", "true")
                await expect(page.locator("#list > details > summary").first).to_be_visible()
                await _visit(page, core, "/products", lang, width)


async def test_workspace_desk_and_account_routes(core: Core) -> None:
    owner, org = await _owner(core, "Directory Editor")
    desk = f"/orgs/{org}"
    for lang, width in _VIEWS:
        async with _reader(core, owner) as page:
            await _journey(page, core, desk, lang, width)
            for path, task, inbox, home in (
                (f"{desk}/members", "#roster", "/account/notifications", desk),
                ("/account/security", "#password-change", "/account/apps", "/account"),
            ):
                await _visit(page, core, path, lang, width)
                diagram = page.locator(".art-map")
                await _diagram(diagram, 3)
                await _zoom(page, diagram, touch=width == 375)
                for touch in (False, True):
                    await _activate(diagram.locator(f'a[href="{task}"]'), touch)
                    await expect(page.locator(task)).to_be_focused()
                    await expect(page.locator(task)).to_be_in_viewport()
                    for target in (inbox, home):
                        await _activate(diagram.locator(f'a[href="{target}"]'), touch)
                        await page.wait_for_url(core.base_url + target)
                        await expect(page.locator("main h1").first).to_be_visible()
                        await _visit(page, core, path, lang, width)


async def test_members_keep_row_actions_reachable_after_search(core: Core) -> None:
    owner, org = await _owner(core, "Members Desk")
    colleague = "Alexandra Morgan Stone"
    await _member(core, owner, org, "viewer", colleague)
    async with _reader(core, owner) as page:
        for lang, width in _VIEWS:
            await _visit(page, core, f"/orgs/{org}/members", lang, width)
            roster = page.locator("#roster")
            rows = roster.locator("tbody tr")
            await expect(rows).to_have_count(2)
            form = roster.locator(".facet-fields")
            search = form.locator("input[type=search]")
            await search.fill("Morgan")
            for control in ("select[name=status]", "select[name=sort]", "button[type=submit]"):
                await page.keyboard.press("Tab")
                await _focus(form.locator(control))
            await page.keyboard.press("Enter")
            await expect(rows).to_have_count(1)
            row = rows.first
            await expect(row.locator("strong")).to_have_text(colleague)
            mark = row.get_by_role("checkbox", name=re.compile(colleague))
            role = row.get_by_role("combobox", name=re.compile(colleague))
            review = row.locator("form[action$='/role-review'] button")
            remove = row.locator("form[action$='/remove'] button")
            await mark.focus()
            await mark.press("Space")
            await expect(mark).to_be_checked()
            await mark.tap()
            await expect(mark).not_to_be_checked()
            await mark.focus()
            for target in (role, review, remove):
                await page.keyboard.press("Tab")
                await _focus(target)
            for target in (review, role, mark):
                await page.keyboard.press("Shift+Tab")
                await _focus(target)
            # Hit-test both actions without submitting a role change or removal.
            await review.tap(trial=True)
            await remove.tap(trial=True)
            await expect(role).to_have_value("viewer")
            assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
            await search.fill("No matching member")
            await form.locator("button[type=submit]").tap()
            await expect(rows).to_have_count(0)
            clear = form.locator("a[href='?']")
            await _activate(clear, touch=width == 375)
            await expect(rows).to_have_count(2)
            await expect(search).to_have_value("")


def _section_links(org: str, slug: str, lang: str) -> dict[str, dict[str, tuple[str, ...]]]:
    desk = f"/orgs/{org}"
    chat = f"/copilot?org={org}"
    risks = f"{chat}&playbook=pipeline_snapshot&guidance=risks&lang={lang}"
    compare = f"/copilot?playbook=market_comparison&lang={lang}"
    reference = "/static/reference/index.html?section="
    products = (
        f"/copilot?lang={lang}",
        f"{reference}tools&lang={lang}",
        f"{reference}workflows&lang={lang}",
    )
    inbox = "/account/notifications"
    team = f"{desk}/members"
    return {
        "public": {
            "/products": products,
            "/guide": ("/copilot", "#hire-guides", "#shared-guides"),
            f"/companies/{slug}": ("#open-roles", "/jobs", "/account/resume"),
            "/jobs": ("#market-refine", "/discover", "/account/applications"),
            "/discover": ("#sites", "/jobs", compare),
            "/discover?source=linkedin": ("#sources", "/jobs", compare),
        },
        "account": {
            "/account": ("#teams", "/account/calendar", "/account/security"),
            inbox: ("#inbox-title", "#email-settings", "/account/applications"),
            "/account/applications": ("/jobs", "/account/resume", inbox),
            "/account/calendar": ("#schedule", inbox, "/account/apps"),
            "/account/apps": ("#permissions", "/account/privacy", "/guide"),
            "/account/resume": ("/account/applications", "/jobs", "/account/privacy"),
            "/account/security": ("#password-change", "/account/apps", "/account"),
            "/account/privacy": ("/account/security", "/account", "/account/apps"),
            "/account/network": ("#profile", "#requests", "#blocked"),
            "/account/assistant": ("#notes", "#limits", "/copilot"),
        },
        "workspace": {
            f"{desk}/jobs": ("#role-list", risks, f"{desk}/follow-ups"),
            f"{desk}/products": products,
            f"{desk}/integrations": ("#channels", "#bot-delivery", "#email-notices"),
            f"{desk}/workflows": (f"{chat}&lang={lang}", "#workflow-query", f"{desk}/integrations"),
            f"{desk}/billing": ("#pricing", "#payments", f"{desk}/products"),
            f"{desk}/billing/operations": ("#receipts", f"{desk}/ai/usage", f"{desk}/audit"),
            team: ("#roster", inbox, desk),
            f"{desk}/audit": ("#audit-filter", "/account/security", team),
            f"{desk}/verification": ("#verification", team, desk),
            f"{desk}/destinations": (f"{desk}/integrations", inbox, "#adapters"),
            f"{desk}/follow-ups": ("#requests", f"{desk}/jobs", risks),
        },
    }


async def _section(
    page: Page, core: Core, path: str, targets: tuple[str, ...], lang: str, width: int
) -> None:
    await _visit(page, core, path, lang, width)
    figure = page.locator(".art-map")
    await _diagram(figure, len(targets))
    await _zoom(page, figure, touch=width == 375)
    pins = figure.locator("a[data-pin]")
    await pins.first.focus()
    await page.keyboard.press("ArrowUp")
    await _focus(pins.last)
    await page.keyboard.press("ArrowDown")
    await _focus(pins.first)
    for hidden in (False, True):
        for index, href in enumerate(targets):
            if hidden:
                svg = figure.locator("svg.iso-scene")
                await svg.evaluate("svg => svg.style.visibility = 'hidden'")
                await expect(svg).to_be_hidden()
            pin = pins.nth(index)
            await expect(pin).to_have_attribute("href", href)
            await expect(pin).to_have_accessible_name(_LABEL)
            await _activate(pin, touch=(width == 375) != hidden)
            if href.startswith("#"):
                section_link = page.locator(href)
                await expect(section_link).to_be_focused()
                await expect(section_link).to_be_in_viewport()
                assert page.url.endswith(href)
                box = await section_link.evaluate("""async target => {
                    await new Promise(resolve => requestAnimationFrame(resolve));
                    const b = target.getBoundingClientRect();
                    const bar = document.querySelector('.topbar')?.getBoundingClientRect();
                    return [b.top, b.height, bar?.bottom ?? 0];
                }""")
                assert box[1] > 0, (href, box)
                assert box[0] >= box[2] - 1, (href, box)
                continue
            await page.wait_for_url(core.base_url + href)
            if href.startswith("/copilot"):
                # Only load the same-origin handoff page. No login or agent action.
                await expect(page.locator("#copilot")).to_be_visible()
            elif href.startswith("/static/reference/"):
                section = href.split("section=", 1)[1].split("&", 1)[0]
                await expect(
                    page.locator(f'#modes button[data-section="{section}"]')
                ).to_have_attribute("aria-pressed", "true")
                await expect(page.locator("#list > details > summary").first).to_be_visible()
            else:
                await expect(page.locator("main h1").first).to_be_visible()
            await expect(page.locator("html")).to_have_attribute("lang", lang)
            await _visit(page, core, path, lang, width)


async def _section_group(core: Core, group: str) -> None:
    owner, org = await _owner(core, "Design Studio")
    async with core.rt.sessionmaker() as db:
        company = await db.get(Org, org)
        assert company
        slug = company.slug
    for lang, width in _VIEWS:
        async with _reader(core, owner) as page:
            # Stop before the separate assistant client starts its own OAuth flow.
            await page.route(core.base_url + "/static/copilot.js", lambda route: route.abort())
            for path, targets in _section_links(org, slug, lang)[group].items():
                try:
                    await _section(page, core, path, targets, lang, width)
                except Exception as exc:
                    exc.add_note(f"{group} {path.split('?')[0].split('/')[-1]} {lang} {width}")
                    raise


async def test_public_section_links_and_text_only_navigation(core: Core) -> None:
    await _section_group(core, "public")


async def test_account_section_links_and_text_only_navigation(core: Core) -> None:
    await _section_group(core, "account")


async def test_workspace_section_links_and_text_only_navigation(core: Core) -> None:
    await _section_group(core, "workspace")


async def _zero_cost_record(core: Core, manager: Person, org: str) -> str:
    """A synthetic planning receipt without a charge, approval, worker, or model."""
    auth = await service(core, "ahanroba-api", org)
    mission = f"msn_{secrets.token_hex(5)}"
    response = await core.http.post(
        "/platform/v1/agents/runs",
        json={
            "kind": "sourcing_mission",
            "product": "ahanroba",
            "subject_ref": mission,
            "requested_by": manager.user_id,
            "title": "Planning a design role",
            "budget": {"max_ai_cost": 0},
        },
        headers={**auth, "Idempotency-Key": f"run:{mission}"},
    )
    assert response.status_code == 201
    receipt = {
        "action": "ai.mission_planner",
        "run_ref": response.json()["run_id"],
        "subject_ref": mission,
        "cost": {
            "kind": "mission_settlement",
            "currency": "IRR",
            "receipt": "planning",
            "amount": 0,
            "refund": 0,
        },
    }
    result = await core.http.post(
        "/platform/v1/agents/ledger", json={"entries": [receipt]}, headers=auth
    )
    assert result.status_code == 201
    line = result.json()["items"][0]
    assert line["cost"]["net"] == 0
    return str(line["id"])


async def test_detail_section_links_and_text_only_navigation(core: Core) -> None:
    owner, org = await _owner(core, "Planning Studio")
    await _member(core, owner, org, "viewer", "Design Reviewer")
    async with core.rt.sessionmaker() as db:
        event = await db.scalar(
            select(AuditEvent.id).where(
                AuditEvent.org_id == org, AuditEvent.action == "member.invited"
            )
        )
        assert event
    entry = await _zero_cost_record(core, owner, org)
    desk = f"/orgs/{org}"
    for lang, width in _VIEWS:
        async with _reader(core, owner) as page:
            await _section(
                page,
                core,
                f"{desk}/audit/{event}/delivery",
                ("#arrival", "#support-copy", f"{desk}/members"),
                lang,
                width,
            )
            await _section(
                page,
                core,
                f"{desk}/billing/operations/{entry}",
                ("#receipt", "#operation", "#decision"),
                lang,
                width,
            )


async def test_focus_section_links_and_text_only_navigation(core: Core) -> None:
    person = await _copilot_person(core, "Calendar Studio")
    # Use completed local read fixtures. There is no model or worker.
    run = await report(core, person)
    desk = f"/orgs/{person.org_id}"
    for lang, width in _VIEWS:
        async with _reader(core, person) as page:
            await _section(
                page,
                core,
                f"{desk}/focus/{run}",
                ("#brief", "/account/calendar", desk),
                lang,
                width,
            )
