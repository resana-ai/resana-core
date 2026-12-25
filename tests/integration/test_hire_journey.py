"""The self-serve recruiter, applicant, and consent-gated Pazira integration on a live Core."""

import os
import re
import secrets
import shutil
from pathlib import Path
from typing import Any

from harness import Core, Person, _csrf, new_org, service, sign_up
from playwright.async_api import async_playwright

from resana_core.services.orgs import valid_national_id


def national_id() -> str:
    while True:
        prefix = f"{secrets.randbelow(10**10):010d}"
        for digit in "0123456789":
            if valid_national_id(prefix + digit):
                return prefix + digit


async def check_interview_snapshot(core: Core, owner: Person, output: str) -> None:
    """Inspect a live applicant using the same Copilot owner and environment."""
    import asyncio

    from harness import authorize
    from test_agent_runtime import _check_canvas, _run, _stream

    from resana_core.agents.runtime import AgentWorker

    previous = owner.token
    owner.token = await authorize(
        core,
        owner.browser,
        core.rt.settings.copilot_client_id,
        redirect=f"{core.base_url}/copilot/callback",
    )
    worker = AgentWorker(core.rt, worker_id="journey-" + secrets.token_hex(3), concurrency=2)
    stop = asyncio.Event()
    task = asyncio.create_task(worker.run(stop))
    try:
        parent = ""
        for days in (7, 30):
            data = {
                "agent": "resana.hire_copilot",
                "playbook": "pipeline_snapshot",
                "locale": "fa",
                "inputs": {"days": days},
            }
            if parent:
                data["parent_run_id"] = parent
            res = await core.http.post("/platform/v1/agents/runs", headers=owner.auth(), json=data)
            assert res.status_code == 201, res.text
            run_id = res.json()["id"]
            _, status = await _stream(core, owner, run_id)
            assert status == "succeeded"
            run = await _run(core, owner, run_id)
            assert run["facts"][0]["metrics"]["interview"] == 1
            assert run["facts"][0]["metrics"]["received"] == 1
            assert "Nima" not in str(run["facts"])
            parent = parent or run_id
        await _check_canvas(core, owner, parent, output)
    finally:
        stop.set()
        await asyncio.wait_for(task, 60)
        owner.token = previous


async def capture(core: Core, owner: Person, person: Person, org: str) -> None:
    output = Path(os.environ["RESANA_CAPTURE"])
    errors: list[str] = []
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        for user, route, name in [
            (None, "/products", "landing"),
            (None, "/signup", "signup"),
            (None, "/guide", "guides"),
            (None, "/products/kadr", "product"),
            (owner, f"/orgs/{org}", "dashboard"),
            (owner, f"/orgs/{org}/jobs", "workspace"),
            (owner, f"/orgs/{org}/workflows", "workflows"),
            (owner, f"/orgs/{org}/jobs?edit=true", "questions"),
            (owner, f"/orgs/{org}/billing?product=pazira", "billing"),
            (owner, f"/orgs/{org}/products", "catalog"),
            (person, "/jobs", "jobs"),
            (owner, f"/copilot?org={org}&playbook=pipeline_snapshot&days=7", "playbook"),
            (person, "/account/applications", "candidate"),
            (owner, f"/copilot?org={org}&task=pipeline&days=7", "copilot"),
            (
                owner,
                "/discover"
                + ("?source=iran-jobs&q=python" if os.getenv("CORE_MARKET_STDIO") else ""),
                "discovery",
            ),
        ]:
            context = await browser.new_context(viewport={"width": 1440, "height": 940})
            if user:
                await context.add_cookies(
                    [
                        {"name": k, "value": v, "url": core.base_url}
                        for k, v in user.browser.cookies.items()
                    ]
                )
            page = await context.new_page()
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            response = await page.goto(
                core.base_url + route + ("&" if "?" in route else "?") + "lang=fa", timeout=80000
            )
            assert response
            assert response.ok, route
            await page.evaluate("document.fonts.ready")
            if name == "landing":
                await page.screenshot(path=output / "core-hero.png", animations="disabled")
                assert await page.locator(".scene-pause").count() == 0
                await page.emulate_media(reduced_motion="reduce")
                await page.locator(".studio.sleep").first.wait_for()
                await page.locator(".scene-expand").click()
                assert await page.locator(".scene-figure.expanded").count() == 1
                await page.keyboard.press("Escape")
                assert await page.locator(".scene-figure.expanded").count() == 0
                await page.emulate_media(reduced_motion="no-preference")
                for stage in ("ahanroba", "kadr", "vaght", "pazira"):
                    # The renderer draws a group of polygons. Its center may be
                    # transparent or behind another part. Use an actual painted pixel.
                    part = page.locator(f'.studio[data-live] .iso-piece[data-part="{stage}"]')
                    control = page.locator(f'[data-stage="{stage}"]')
                    await page.locator("svg.studio").scroll_into_view_if_needed(timeout=5000)
                    point = await part.evaluate_all("""groups => {
                        const area = g => { const r = g.getBoundingClientRect(); return r.width*r.height; };
                        for (const g of groups.sort((a,b) => area(b)-area(a))) {
                            const r = g.getBoundingClientRect();
                            for (const u of [.5,.35,.65,.2,.8]) {
                                for (const v of [.5,.35,.65,.2,.8]) {
                                    const x = r.x + u*r.width, y = r.y + v*r.height;
                                    const hit = document.elementFromPoint(x,y)?.closest(".iso-piece");
                                    if (groups.includes(hit)) return [x,y];
                                }
                            }
                        }
                    }""")
                    assert point, stage
                    await page.mouse.move(*point)
                    await page.locator(f'.studio[data-part="{stage}"]').wait_for(timeout=3000)
                    assert "lit" in (await control.get_attribute("class") or "")
                    await page.mouse.click(*point)
                    assert await control.get_attribute("aria-pressed") == "true"
                    await control.press("Escape")
                    assert await control.get_attribute("aria-pressed") == "false"
                    await control.press("Enter")
                    assert await control.get_attribute("aria-pressed") == "true"
                await page.mouse.move(0, 0)
                await page.evaluate("scrollTo(0,0)")
                for track in ("branch", "small", "team"):
                    await page.locator(f'[data-track="{track}"]').click(timeout=3000)
                    assert await page.locator(f'[data-track-body="{track}"] a:visible').count() == 4
                await page.locator("#hiring-menu summary").click()
                assert await page.locator("#hiring-menu .feature-menu a:visible").count() == 10
                await page.locator("#career-menu summary").click()
                assert await page.locator("#career-menu .feature-menu a:visible").count() == 11
                await page.keyboard.press("Escape")
                await page.evaluate("document.activeElement.blur()")
                await page.mouse.move(0, 0)
            if name == "guides":
                await page.keyboard.press("/")
                assert await page.evaluate("document.activeElement.id") == "guide-filter"
                await page.keyboard.type("vaght")
                assert await page.locator(".manual-menu [data-guide]:visible").count() == 1
                await page.keyboard.press("Escape")
                await page.locator(".atlas-toggle").first.click()
                assert await page.locator(".atlas.compact").count() == 1
                await page.locator(".atlas-toggle").first.click()
                await page.mouse.move(0, 0)
                await page.evaluate("document.activeElement.blur()")
            if name == "copilot":
                await page.locator('[data-suggestion="pipeline"]').wait_for(
                    state="visible", timeout=12000
                )
                assert "۷" in await page.locator("#cp-message").input_value()
                await page.locator('[data-suggestion="market"]').click(timeout=8000)
                assert "پایتون" in await page.locator("#cp-message").input_value()
                assert not await page.locator("#cp-run").is_visible()
                await page.evaluate("document.activeElement.blur()")
                await page.mouse.move(0, 0)
            if name == "playbook":
                await page.locator("#cp-in-days").wait_for(state="visible", timeout=12000)
                assert await page.locator("#cp-in-days").input_value() == "7"
                assert await page.locator(".cp-steps li").count() == 2
                assert not await page.locator("#cp-run").is_visible()
                await page.locator("#cp-playbook").select_option("market_comparison")
                assert await page.locator("#cp-in-job").get_attribute("maxlength") == "100"
                await page.locator("#cp-playbook").select_option("pipeline_snapshot")
            if name == "dashboard":
                await page.locator(".scene-expand").click()
                assert await page.locator(".scene-figure.expanded").count() == 1
                assert await page.locator("#sections").evaluate("s=>s.inert")
                await page.keyboard.press("Escape")
                assert not await page.locator("#sections").evaluate("s=>s.inert")
                await page.locator('[data-stage="kadr"]').click()
                assert (
                    await page.locator(".scene-note a").get_attribute("href") == f"/orgs/{org}/jobs"
                )

                await page.locator('a[href="?days=7"]').click(timeout=5000)
                assert (
                    await page.locator(".period a[aria-current]").get_attribute("href") == "?days=7"
                )
                assert await page.locator(".role-line").count() >= 1
                assert (
                    await page.locator(".mark-interview meter").first.get_attribute("value") == "1"
                )
                stage_key = page.locator('[data-index-stage="interview"]')
                await stage_key.click()
                assert await stage_key.get_attribute("aria-pressed") == "true"
                link = await page.locator(".role-line a").first.get_attribute("href")
                assert link
                assert "days=7" in link
                assert "stage=interview" in link
                async with page.expect_download() as download:
                    await page.locator(".export").click()
                exported = (await (await download.value).path()).read_text()
                assert "interview" in exported
                assert "Nima" not in exported
                await page.locator(".clear-stage").click()
                await page.mouse.move(0, 0)
                detail = await context.new_page()
                result = await detail.goto(link)
                assert result
                assert result.ok
                assert await detail.locator('[data-filter="interview"][aria-pressed=true]').count()
                assert await detail.locator(".candidate:visible").count() == 1
                await detail.close()
            if name == "workflows":
                assert await page.locator("[data-plan]").count() == 22
                assert await page.locator("[data-plan=invite_teammate]").count() == 1
                await page.locator('[data-type="multi"]').click()
                assert await page.locator("[data-plan]:visible").count() == 4
                await page.locator("#workflow-query").fill("shafaf")
                assert await page.locator("[data-plan]:visible").count() == 1
                await page.locator("#workflow-query").fill("")
                await page.locator('[data-type="all"]').click()
                await page.select_option("#workflow-product", "core")
                await page.select_option("#workflow-ready", "available")
                assert await page.locator("[data-plan=pipeline_snapshot]:visible").count() == 1
                await page.click("#workflow-reset")
                assert await page.locator("[data-plan]:visible").count() == 22
            if name == "questions":
                assert await page.locator("#screening").input_value()
                await page.locator(".kit").evaluate("el => el.scrollIntoView({block:'center'})")
                if os.getenv("RESANA_CAPTURE_KIT"):
                    await page.locator("#prepare-kit").click()
                    await page.locator("#kit-results").wait_for(timeout=72000)
                    assert await page.locator("#kit-list article").count() == 3
                    await page.locator("#kit-list button").first.click()
                    assert len((await page.locator("#screening").input_value()).splitlines()) == 2
                    async with page.expect_download() as guide:
                        await page.locator("#kit-download").click()
                    assert len((await (await guide.value).path()).read_text()) > 100
                    await page.locator("#kit-results").evaluate("el=>el.scrollIntoView()")
                else:
                    await page.locator("#prepare-kit").click()
                    await page.wait_for_function(
                        "()=>!document.getElementById('prepare-kit').disabled", timeout=71000
                    )
                    assert await page.locator("#screening").input_value()
            if name == "jobs":
                await page.click("#market-refine summary")
                await page.fill("[name=min_pay_toman]", "۴۰۰۰۰۰۰")
                await page.select_option("[name=posted_days]", "7")
                await page.check("[name=verified]")
                await page.select_option("[name=order]", "pay")
                await page.click("#market-refine button")
                await page.wait_for_url("**posted_days=7**")
                await page.locator(".jobs .job-card").first.wait_for(timeout=5000)
                await page.screenshot(path=output / "core-pay-filters.png")
                await page.locator(".facet-tags a").last.click()
            if name == "billing":
                compare = page.locator(".bill-compare summary")
                assert await compare.count() > 0
                await compare.first.click()
            if name == "workspace":
                await page.click("#refine-candidates summary")
                await page.select_option("[data-criterion=cv]", "yes")
                await page.select_option("[data-criterion=letter]", "yes")
                await page.select_option("[data-criterion=answers]", "yes")
                await page.select_option("[data-criterion=pending]", "yes")
                await page.check("#stack-stages")
                await page.click("[data-filter=interview]")
                await page.click("[data-filter=offer]")
                assert await page.locator(".candidate:visible").count() == 1
                await page.fill("#find", "Nima")
                await page.click("#keep-view")
                await page.select_option("[data-criterion=cv]", "no")
                assert not await page.locator(".candidate:visible").count()
                await page.reload()
                await page.click("#refine-candidates summary")
                await page.click("#restore-view")
                assert await page.input_value("#find") == ""
                assert await page.locator(".candidate:visible").count() == 1
                assert await page.locator("#active-criteria button").count() == 7
                for width, suffix in [(390, "-mobile"), (1440, "")]:
                    await page.set_viewport_size({"width": width, "height": 940})
                    await page.locator("#refine-candidates").evaluate(
                        "e=>e.scrollIntoView({block:'center'})"
                    )
                    assert await page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
                    await page.screenshot(path=output / f"core-candidate-filters{suffix}.png")
                await page.click("#forget-view")
                await page.locator("#active-criteria button").last.click()
                await page.click("#refine-candidates summary")
                await page.locator("#sort-apps").select_option("waiting")
                await page.locator("#review").click()
                await page.locator("#find").fill("Nobody")
                assert await page.locator(".candidate:visible").count() == 0
                await page.locator("#find").fill("")
                await page.locator('[data-filter="offer"]').click(timeout=3000)
                assert await page.locator(".candidate:visible").count() == 0
                await page.locator('[data-filter="interview"]').click()
                await page.locator(".candidate summary").first.click(timeout=3000)
            if name == "catalog":
                await page.locator("#kadr summary").click()
                await page.locator("#kadr").evaluate("el => el.scrollIntoView({block:'center'})")
            if name == "discovery" and os.getenv("CORE_MARKET_STDIO"):
                assert await page.locator(".job-card").count() > 0
            for width in (1440, 390):
                await page.set_viewport_size(
                    {"width": width, "height": 940 if width > 400 else 844}
                )
                if width == 390 and name in ("landing", "workspace", "guides"):
                    await page.locator(".nav-toggle").click()
                    assert await page.locator("#topnav").is_visible()
                    await page.keyboard.press("Escape")
                    assert not await page.locator("#topnav").is_visible()
                    if name == "workspace":
                        await page.locator(".panel-menu").click()
                        assert await page.locator("#sections").is_visible()
                        await page.locator(".panel-menu").click()
                    await page.mouse.move(0, 0)
                    await page.evaluate("document.activeElement.blur()")
                await page.wait_for_timeout(360)
                if name not in ("catalog", "questions"):
                    await page.evaluate("scrollTo(0,0)")
                await page.screenshot(
                    path=output / f"core-{name}{'-mobile' if width == 390 else ''}.png",
                    full_page=name in ("landing", "signup", "billing")
                    or (width == 390 and name == "workspace"),
                    animations="disabled",
                )
                if not await page.evaluate("document.documentElement.scrollWidth <= innerWidth+1"):
                    errors.append(f"{name} overflows {width}")
            if name in ("landing", "product", "guides", "workspace", "dashboard"):
                assert (
                    await page.evaluate("getComputedStyle(document.documentElement).colorScheme")
                    == "dark"
                )
                await page.locator(".theme-switch").click()
                await page.reload()
                assert (
                    await page.evaluate("getComputedStyle(document.documentElement).colorScheme")
                    == "light"
                )
                await page.set_viewport_size({"width": 1440, "height": 940})
                await page.goto(core.base_url + route + "?lang=en")
                await page.evaluate("document.fonts.ready")
                await page.wait_for_timeout(300)
                await page.screenshot(
                    path=output / f"core-{name}-en-light.png", animations="disabled"
                )
            await context.close()
        await browser.close()
    assert not errors, errors


async def invitations(
    core: Core, owner: Person, person: Person, org: str, ref: str, csrf: str, own_csrf: str
) -> str:
    from resana_core.models import Product
    from resana_core.models.marketplace import CandidateStep

    async with core.rt.sessionmaker() as session:
        product = await session.get(Product, "vaght")
        assert product
        original = product.app_url
        product.app_url = "https://schedule.example.test"
        await session.commit()
    panel = f"/orgs/{org}"
    assert (
        await owner.browser.post(
            panel + "/products/vaght", data={"csrf": csrf, "action": "install"}
        )
    ).is_redirect
    share = panel + f"/applications/{ref}/invitations"
    dest = "https://schedule.example.test/l/" + "a" * 32
    data = {"product": "vaght", "csrf": csrf, "link": dest}
    assert (await person.browser.post(share, data={**data, "csrf": own_csrf})).status_code in (
        403,
        404,
    )
    assert (await owner.browser.post(share, data={**data, "csrf": "wrong"})).status_code == 403
    invalid = await owner.browser.post(share, data={**data, "link": dest + "?next=outside"})
    assert "invite_error" in invalid.headers["location"]
    sent = await owner.browser.post(share, data=data)
    assert sent.status_code == 303, sent.text[:180]
    where = sent.headers["location"]
    assert "invite_error" not in where
    assert "invite_error" in (await owner.browser.post(share, data=data)).headers["location"]
    account = "/account/applications"
    html = await person.browser.get(account)
    assert html.status_code == 200
    assert dest not in html.text
    found = re.search(r"/invitations/(step_[A-Z0-9]+)", html.text)
    assert found, html.text[-260:]
    key = found.group(1)
    async with core.rt.sessionmaker() as session:
        step = await session.get(CandidateStep, key)
        assert step
        assert dest not in step.sealed_url
    reply = account + f"/{ref}/invitations/{key}"
    form = {"action": "open", "csrf": own_csrf}
    assert (await owner.browser.post(reply, data={**form, "csrf": csrf})).status_code == 404
    assert (await person.browser.post(reply, data={**form, "csrf": "bad"})).status_code == 403
    opened = await person.browser.post(reply, data=form)
    assert opened.status_code == 303
    assert opened.headers["location"] == dest
    assert opened.headers["referrer-policy"] == "no-referrer"
    for choice in ["help", "help", "done", "decline", "help"]:
        res = await person.browser.post(reply, data={**form, "action": choice})
        assert res.status_code == 303
        async with core.rt.sessionmaker() as session:
            step = await session.get(CandidateStep, key)
            assert step
            assert step.opened_at
            assert step.reply == choice
    review = await owner.browser.get(where)
    assert review.status_code == 200
    assert dest not in review.text
    queue = panel + "/follow-ups"
    assert (await person.browser.get(queue)).status_code == 404
    assert (await owner.browser.get(queue + "?view=unknown")).status_code == 422
    review_page = await owner.browser.get(queue + "?view=help")
    assert review_page.status_code == 200, review_page.text[:170]
    assert key in review_page.text
    combined = "?source=vaght&answer=help&stage=interview&owner=free&sort=recent"
    assert key in (await owner.browser.get(queue + combined)).text
    assert key not in (await owner.browser.get(queue + combined.replace("vaght", "tavan"))).text
    assert key not in (await owner.browser.get(queue + combined.replace("free", "assigned"))).text
    assert (await owner.browser.get(queue + "?deadline=yesterday")).status_code == 422
    assert dest not in review_page.text
    revision_field = re.search(r'name="revision" value="(\d+)"', review_page.text)
    assert revision_field
    revision = int(revision_field.group(1))
    address = queue + "/" + key
    fields = {"csrf": csrf, "action": "claim", "revision": str(revision)}
    assert (await owner.browser.post(address, data={**fields, "csrf": "wrong"})).status_code == 403
    assert (await person.browser.post(address, data={**fields, "csrf": own_csrf})).status_code in (
        403,
        404,
    )
    claimed = await owner.browser.post(address + combined, data=fields)
    assert claimed.is_redirect
    assert "source=vaght" in claimed.headers["location"]
    assert key not in (await owner.browser.get(queue + combined)).text
    assert key in (await owner.browser.get(queue + combined.replace("free", "assigned"))).text
    stale = await owner.browser.post(address, data={**fields, "action": "review"})
    assert "stale=1" in stale.headers["location"]
    assert key in (await owner.browser.get(queue + "?view=mine")).text
    for action in ("release", "later", "review", "reopen", "review"):
        revision += 1
        acted = await owner.browser.post(
            address, data={**fields, "action": action, "revision": str(revision)}
        )
        assert acted.is_redirect
        assert "stale" not in acted.headers["location"]
    assert key in (await owner.browser.get(queue + "?view=reviewed")).text
    assert key not in (await owner.browser.get(queue)).text
    for answer in ("done", "help"):
        assert (await person.browser.post(reply, data={**form, "action": answer})).is_redirect
    assert key in (await owner.browser.get(queue + "?view=due")).text
    assert key not in (await owner.browser.get(queue + "?view=reviewed")).text
    from resana_core.agents.guidance import evidence
    from resana_core.services import marketplace

    async with core.rt.sessionmaker() as session:
        counts = await marketplace.hiring_overview(session, org_id=org, installed={"vaght"}, days=7)
        brief = evidence("core.hiring_overview", counts)
        assert brief["followups"] == 1
        assert brief["help_requested"] == 1
        assert brief["unassigned"] == 0
        assert person.email not in str(brief)
    if output := os.getenv("CAPTURE_INVITES"):
        async with async_playwright() as pw:
            browser = await pw.chromium.launch()
            for user, route, name in [
                (owner, queue, "followups"),
                (person, account, "next"),
                (person, "/account/notifications", "inbox"),
                (owner, where, "invite"),
            ]:
                ctx = await browser.new_context()
                await ctx.add_cookies(
                    [
                        {"name": k, "value": v, "url": core.base_url}
                        for k, v in user.browser.cookies.items()
                    ]
                )
                page = await ctx.new_page()
                for width, lang, suffix in [
                    (1440, "fa", ""),
                    (390, "fa", "-mobile"),
                    (1440, "en", "-en"),
                ]:
                    await page.set_viewport_size({"width": width, "height": 940})
                    base = route.split("#")[0]
                    await page.goto(
                        core.base_url + base + ("&" if "?" in base else "?") + "lang=" + lang
                    )
                    target = page.locator(
                        "[data-entry]"
                        if name == "followups"
                        else "#inbox-title"
                        if name == "inbox"
                        else ".invite-set"
                    ).first
                    await target.wait_for()
                    if name == "inbox":
                        await page.locator("#inbox-refine summary").click()
                    await page.evaluate("document.fonts.ready")
                    await page.wait_for_timeout(240)
                    assert await page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
                    await page.screenshot(
                        path=f"{output}/core-{name}{suffix}.png",
                        full_page=True,
                        animations="disabled",
                    )
                if name == "invite" and os.getenv("CAPTURE_PLAN"):
                    await page.locator("details.candidate[open] .case-plan").first.screenshot(
                        path=f"{output}/core-checklist.png"
                    )
                if name == "followups":
                    await page.click("#queue-refine summary")
                    await page.select_option("#queue-refine [name=source]", "vaght")
                    await page.select_option("#queue-refine [name=answer]", "help")
                    await page.select_option("#queue-refine [name=stage]", "interview")
                    await page.click("#queue-refine button")
                    await page.wait_for_url("**source=vaght**")
                    assert await page.locator("[data-entry]").count() == 1
                    await page.screenshot(path=f"{output}/core-review-filters.png")
                    await page.locator("#queue-refine a").click()
                    await page.locator('.queue-filters a[href="?view=help"]').click()
                    await page.locator(".queue-context a").click()
                    await page.locator("details.candidate[open]").wait_for()
                if name == "next":
                    # Inspect the first outbound request under the page CSP. The synthetic
                    # destination is deliberately unroutable, so never wait for its DOM.
                    async with ctx.expect_event(
                        "request", predicate=lambda req: req.url == dest, timeout=5000
                    ) as outbound:
                        await page.locator('.invite-set button[value="open"]').click()
                    request = await outbound.value
                    assert request.method == "GET"
                    assert not request.headers.get("referer")
                    await page.locator('.invite-set button[value="done"]').click()
                    await page.locator(
                        '.invite-set button[value="done"][aria-pressed="true"]'
                    ).wait_for()
                await ctx.close()
            await browser.close()
    assert (
        await owner.browser.post(share, data={"product": "vaght", "csrf": csrf, "remove": key})
    ).is_redirect
    assert (await person.browser.post(reply, data=form)).status_code == 404
    assert (await owner.browser.post(share, data=data)).is_redirect
    new = re.search(r"/invitations/(step_[A-Z0-9]+)", (await person.browser.get(account)).text)
    assert new
    assert new.group(1) != key
    assert (
        await owner.browser.post(
            panel + "/products/vaght", data={"csrf": csrf, "action": "uninstall"}
        )
    ).is_redirect
    assert (
        await person.browser.post(reply.replace(key, new.group(1)), data=form)
    ).status_code == 404
    async with core.rt.sessionmaker() as session:
        assert await session.get(CandidateStep, new.group(1)) is None
        product = await session.get(Product, "vaght")
        assert product
        product.app_url = original
        await session.commit()
    return key


async def test_recruit_from_the_board_and_share_with_consent(core: Core, staff: Person) -> None:
    owner = await sign_up(core, "Sara Mehr")
    person = await sign_up(core, "Nima Azad")
    org = await new_org(core, owner, "آبان", install=False)
    panel = f"/orgs/{org}"
    catalog = await owner.browser.get(panel + "/products")
    assert catalog.status_code == 200
    csrf = _csrf(catalog.text)
    assert (
        await owner.browser.post(
            panel + "/products/pazira", data={"action": "install", "csrf": csrf}
        )
    ).is_redirect
    asked = await core.http.post(
        f"/platform/v1/orgs/{org}/verification",
        headers=owner.auth(org),
        json={"legal_name": "Aban Digital", "national_id": national_id()},
    )
    assert asked.status_code == 201, asked.text
    verified = await core.http.post(
        f"/platform/v1/admin/orgs/{org}/verification",
        headers=staff.auth(),
        json={"approve": True, "note": "Reviewed"},
    )
    assert verified.status_code == 200, verified.text
    assert (await person.browser.get(panel + "/workflows")).status_code in (403, 404)
    inspected = await owner.browser.post(panel + "/workflows", data={"csrf": csrf}, timeout=20)
    assert inspected.status_code == 200
    assert 'data-plan="pipeline_snapshot"' in inspected.text
    assert "playbook=pipeline_snapshot" in inspected.text
    assert "playbook=staffing" not in inspected.text
    vacancy = {
        "csrf": csrf,
        "title": "طراح محصول",
        "city": "تهران",
        "skills": "Figma, UI",
        "screening": "یک نمونه از فرایند طراحی خود را شرح دهید.",
        "require_answers": "yes",
        "description": "طراحی و توسعه تجربه کاربری محصولات برای تیم ما در تهران با امکان دورکاری.",
        "minimum": "40000000",
        "maximum": "60000000",
    }
    if os.getenv("RESANA_LIVE_DRAFT"):
        draft = await owner.browser.post(
            panel + "/draft?lang=fa", data={**vacancy, "mode": "hybrid"}, timeout=180
        )
        assert draft.is_success, draft.text[:120]
        assert len(draft.json()["draft"]) >= 30, draft.text[:200]
        assert draft.json()["model"].endswith(":free")
        assert re.search("[آ-ی]", draft.json()["draft"])
    if os.getenv("RESANA_LIVE_KIT"):
        guide = await owner.browser.post(
            panel + "/draft?lang=fa",
            data={**vacancy, "mode": "hybrid", "task": "interview_kit"},
            timeout=75,
        )
        assert guide.status_code == 200, guide.text[:180]
        assert guide.json()["model"].endswith(":free")
        questions = guide.json()["kit"]["questions"]
        assert len(questions) == 3
        assert all(
            re.search("[آ-ی]", q["question"]) and q["evidence"] and q["follow_up"]
            for q in questions
        )
    invalid_job = await owner.browser.post(
        panel + "/jobs", data={**vacancy, "screening": "same\nsame"}
    )
    assert not invalid_job.is_redirect
    created = await owner.browser.post(panel + "/jobs", data=vacancy)
    assert created.is_redirect, created.text[-350:]
    pipeline = created.headers["location"]
    job = pipeline.split("?job=")[1]
    url = f"/jobs/{job}"
    assert (await person.browser.get(panel + "/jobs")).status_code in (403, 404)
    assert job in (await person.browser.get("/jobs", params={"q": vacancy["title"]})).text
    editor = await owner.browser.get(pipeline + "&edit=true")
    tag = re.search(r'name="revision" value="([^"]+)"', editor.text)
    assert tag
    changes = {**vacancy, "revision": tag.group(1), "editing": job, "city": "اصفهان"}
    bad = await owner.browser.post(panel + "/jobs", data={**changes, "minimum": "75000000"})
    assert 'value="75000000"' in bad.text
    saved = await owner.browser.post(panel + "/jobs", data=changes)
    assert saved.is_redirect
    stale = await owner.browser.post(panel + "/jobs", data={**changes, "city": "قم"})
    assert not stale.is_redirect
    assert "اصفهان" in (await person.browser.get(url)).text
    for state in ("paused", "published"):
        changed = await owner.browser.post(panel + url, data={"stage": state, "csrf": csrf})
        assert changed.is_redirect
        assert (job in (await person.browser.get("/jobs")).text) == (state == "published")
        if shutil.which("espeak-ng"):
            audio = await person.browser.get(url + "/preview.wav?lang=fa")
            if state == "paused":
                assert audio.status_code == 404
            else:
                assert audio.headers["content-type"] == "audio/wav"
                assert audio.content[:4] == b"RIFF"
                assert len(audio.content) > 10000
                assert int.from_bytes(audio.content[4:8], "little") == len(audio.content) - 8
    picks: dict[str, Any] = {
        "employer": "آبان",
        "min_pay_toman": 4000000,
        "posted_days": 7,
        "order": "pay",
        "verified": True,
    }
    matched = await core.http.get("/platform/v1/search/jobs", params=picks, headers=owner.auth(org))
    assert matched.status_code == 200, matched.text
    assert job in [j["id"] for j in matched.json()["items"]]
    assert (
        job
        in (
            await person.browser.get(
                "/jobs", params={**picks, "verified": "1", "min_pay_toman": "۴٬۰۰۰٬۰۰۰"}
            )
        ).text
    )
    negatives: list[dict[str, Any]] = [
        {"employer": "NoSuchTeam"},
        {"min_pay_toman": 4000001},
        {"employment": "internship"},
    ]
    for negative in negatives:
        assert job not in (await person.browser.get("/jobs", params={**picks, **negative})).text
    assert (await person.browser.get("/jobs?posted_days=-1")).status_code == 422
    own_csrf = _csrf((await person.browser.get(url)).text)
    pdf = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"
    incomplete = await person.browser.post(
        url + "/apply",
        data={"consent": "yes", "csrf": own_csrf, "q_0": "  "},
        files={"resume": ("portfolio.pdf", pdf, "application/pdf")},
    )
    assert incomplete.status_code == 422
    submitted = await person.browser.post(
        url + "/apply",
        data={
            "consent": "yes",
            "csrf": own_csrf,
            "q_0": "از بررسی نیازهای کاربران شروع کردم.",
            "cover_letter": "با تجربه پنج سال طراحی محصول و ساخت سیستم‌های طراحی.",
        },
        files={"resume": ("portfolio.pdf", pdf, "application/pdf")},
    )
    assert submitted.is_redirect, submitted.text[-300:]
    from test_mcp_gateway import Browser, Storage, body, mcp_client

    async with mcp_client(core, owner, Storage(), Browser(owner)) as client:
        found_jobs = body(await client.call_tool("core.search_jobs", picks))
        assert any(
            row["id"] == job and row["min_pay_toman"] == 4000000 for row in found_jobs["items"]
        )
        summary = body(await client.call_tool("core.hiring_overview", {"days": 30}))
        assert summary["totals"] == {"submitted": 1}
        assert summary["roles"][0]["title"] == vacancy["title"]
        assert "Nima" not in str(summary)
    inbox = await owner.browser.get(pipeline)
    assert "بررسی نیازهای کاربران" in inbox.text
    match = re.search(r'name="application" value="([^"]+)"', inbox.text)
    assert match, inbox.text[-500:]
    ref = match.group(1)
    build = panel + url + "/pipeline"
    check = panel + url + "/checks"
    config = {
        "csrf": csrf,
        "version": "0",
        "intent": "save",
        "product": ["core", "vaght", "core", "pazira"],
        "phase": ["in_review", "interview", "offer", "hired"],
        "title": ["مرور نمونه‌کار", "مصاحبه با تیم طراحی", "بررسی پیشنهاد نهایی", "آغاز همکاری"],
        "rule": ["required"] * 4,
    }
    assert (await person.browser.post(build, data={**config, "csrf": own_csrf})).status_code in (
        403,
        404,
    )
    assert (await owner.browser.post(build, data={**config, "csrf": "bad"})).status_code == 403
    assert "issue=invalid" in (await owner.browser.post(build, data=config)).headers["location"]

    async def add_vaght() -> None:
        assert (
            await owner.browser.post(
                panel + "/products/vaght", data={"csrf": csrf, "action": "install"}
            )
        ).is_redirect

    await add_vaght()
    assert (await owner.browser.get(build)).status_code == 200
    propose = build + "/proposal"
    intent = {"csrf": csrf, "goal": "Create a one-day first review"}
    assert (await owner.browser.post(propose, data={**intent, "csrf": "bad"})).status_code == 403
    assert (await person.browser.post(propose, data={**intent, "csrf": own_csrf})).status_code in (
        403,
        404,
    )
    assert (await owner.browser.post(propose, data={**intent, "goal": "x"})).status_code == 422
    if not core.rt.llm.configured:
        assert (await owner.browser.post(propose, data=intent)).status_code == 503
    if output := os.getenv("CAPTURE_PLAN"):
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
            page.set_default_timeout(5500)
            await page.goto(core.base_url + build + "?lang=fa")
            if os.getenv("CAPTURE_AI_PLAN"):
                await page.locator("[data-goal]").nth(1).click()
                async with page.expect_response(
                    lambda r: "/pipeline/proposal" in r.url, timeout=75000
                ) as response:
                    await page.locator("#plan-compose").click()
                result = await response.value
                assert result.status == 200, result.status
                suggestion = await result.json()
                assert 2 <= len(suggestion["steps"]) <= 8
                assert suggestion["model"].endswith(":free")
                assert re.search("[آ-ی]", suggestion["rationale"])
                # Kadr was installed by the sign-up client when the owner created the org.
                enabled = set(
                    await page.locator("[data-add]:enabled").evaluate_all(
                        "list=>list.map(b=>b.dataset.add)"
                    )
                )
                assert enabled == {"core", "kadr", "vaght", "pazira"}
                assert all(s["product"] in enabled for s in suggestion["steps"])
                await page.locator("#plan-suggestion").wait_for()
                assert await page.locator(".step-edit").count() == 0
                await page.evaluate("window.scrollTo(0,0)")
                await page.screenshot(
                    path=f"{output}/core-ai-plan.png", full_page=True, animations="disabled"
                )
                await page.set_viewport_size({"width": 390, "height": 844})
                assert await page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
                await page.evaluate("window.scrollTo(0,0)")
                await page.screenshot(
                    path=f"{output}/core-ai-plan-mobile.png", full_page=True, animations="disabled"
                )
                await page.set_viewport_size({"width": 1440, "height": 940})
                await page.locator("#plan-use").click()
                assert await page.locator(".step-edit").count() == len(suggestion["steps"])
                await page.locator("#plan-undo").click()
                await page.reload()
                assert await page.locator(".step-edit").count() == 0
            await page.locator("#plan-starter").click()
            assert await page.locator(".step-edit").count() >= 3
            rows = page.locator(".step-edit")
            total = await rows.count()
            assert await page.locator("[data-plan-jump]").count() == 4
            await page.locator("[data-plan-jump=interview]").click()
            assert await page.locator("#lane-interview h3:focus").count() == 1
            assert await page.locator("#plan-motion").count() == 0
            await page.locator("#plan-filter").fill("vaght")
            assert await page.locator("[data-add]:visible").count() == 1
            await page.locator("#plan-filter").fill("")
            await page.locator("#plan-available").check()
            assert await page.locator("[data-add]:disabled:visible").count() == 0
            await page.locator("#plan-available").uncheck()
            await page.locator("#plan-undo").click()
            assert await rows.count() == 0
            await page.locator("#plan-redo").click()
            assert await rows.count() == total
            async with page.expect_download() as download:
                await page.locator("#plan-export").click()
            saved_file = await (await download.value).path()
            await page.locator(".step-edit [data-move=remove]").first.click()
            assert await rows.count() == total - 1
            await page.locator("#plan-file").set_input_files(saved_file)
            await page.locator("#plan-use").wait_for()
            assert await rows.count() == total - 1
            await page.locator("#plan-use").click()
            assert await rows.count() == total
            await page.locator("#plan-file").set_input_files(
                {
                    "name": "bad.json",
                    "mimeType": "application/json",
                    "buffer": b'{"version":1,"steps":[{"product":"pazira","phase":"offer","title":"x","rule":"optional"}]}',
                }
            )
            await page.wait_for_function(
                'document.getElementById("plan-feedback").textContent.includes("معتبر نیست")'
            )
            assert await rows.count() == total
            while await page.locator(".step-edit").count():
                await page.locator(".step-edit [data-move=remove]").first.click()
            for tool in ["core", "vaght", "pazira"]:
                await page.locator(f"[data-add={tool}]").click()
            await page.locator("[data-add=core]").click()
            await page.locator(".step-edit [data-move=up]").nth(1).click()
            await page.locator(".step-edit [data-move=remove]").first.click()
            await page.locator("[data-add=core]").click()
            await page.locator(".step-edit select[name=phase]").nth(1).select_option("offer")
            for i, title in enumerate(config["title"]):
                await page.locator(".step-edit [name=title]").nth(i).fill(title)
            await page.locator("#plan-publish").click()
            await page.wait_for_url("**published=1")
            for width, lang, suffix in [
                (1440, "fa", ""),
                (390, "fa", "-mobile"),
                (1440, "en", "-en"),
            ]:
                await page.set_viewport_size({"width": width, "height": 940})
                await page.goto(core.base_url + build + "?lang=" + lang)
                await page.locator(".step-edit").nth(3).wait_for()
                assert (
                    await page.locator(".step-edit [name=title]").nth(1).input_value()
                    == "مصاحبه با تیم طراحی"
                )
                await page.evaluate("document.fonts.ready")
                assert await page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
                await page.screenshot(
                    path=f"{output}/core-pipeline{suffix}.png",
                    full_page=True,
                    animations="disabled",
                )
            await browser.close()
    else:
        assert "published=1" in (await owner.browser.post(build, data=config)).headers["location"]
    assert "issue=changed" in (await owner.browser.post(build, data=config)).headers["location"]

    async def move(stage: str, *, blocked: bool = False) -> None:
        update = await owner.browser.post(
            panel + url, data={"csrf": csrf, "application": ref, "stage": stage}
        )
        assert update.is_redirect, update.text[:200]
        assert ("issue=blocked" in update.headers["location"]) == blocked

    async def confirm(pos: int, revision: int, action: str = "verify", expected: int = 303) -> str:
        result = await owner.browser.post(
            check,
            data={
                "csrf": csrf,
                "application": ref,
                "version": "1",
                "revision": str(revision),
                "position": str(pos),
                "action": action,
            },
        )
        assert result.status_code == expected, result.text[:200]
        return str(result.headers.get("location", ""))

    await move("hired", blocked=True)
    await move("in_review")
    await confirm(1, 0, expected=422)
    assert "issue=" not in await confirm(0, 0)
    assert "issue=changed" in await confirm(0, 0)
    await confirm(0, 1, "reopen")
    await move("interview", blocked=True)
    await confirm(0, 2)
    await move("offer", blocked=True)
    await move("interview")
    if studio := os.getenv("CAPTURE_RECRUITING"):
        await check_interview_snapshot(core, owner, studio)
    if os.getenv("RESANA_CAPTURE"):
        await capture(core, owner, person, org)
    await invitations(core, owner, person, org, ref, csrf, own_csrf)
    await confirm(1, 3, expected=403)
    await add_vaght()
    await confirm(1, 3)
    await move("hired", blocked=True)
    await move("offer")
    await confirm(2, 4)
    await move("hired")
    await confirm(3, 5, expected=403)
    applications = await person.browser.get("/account/applications")
    path = f"/account/applications/{ref}/onboard"
    assert path in applications.text
    read = f"/platform/v1/products/core/hires/{ref}"
    pazira = await service(core, "pazira-api", org)
    assert (await core.http.get(read, headers=pazira)).status_code == 404
    fields = {"mobile": "09120000000", "csrf": own_csrf}
    await person.browser.post(path, data=fields)
    assert (await core.http.get(read, headers=pazira)).status_code == 404
    consent = await person.browser.post(path, data={**fields, "agree": "yes"})
    assert consent.is_redirect
    record = await core.http.get(read, headers=pazira)
    assert record.status_code == 200, record.text
    assert record.json()["resana_user_id"] == person.user_id
    assert "issue=" not in await confirm(3, 5)
    cancelled = await person.browser.post(path + "/revoke", data={"csrf": own_csrf})
    assert cancelled.is_redirect
    await confirm(3, 7, expected=403)
    assert (await core.http.get(read, headers=pazira)).status_code == 403
    await person.browser.aclose()
    await owner.browser.aclose()
