"""Rehearse two recruiting tabs that remain open during a real membership removal."""

import os
from pathlib import Path

import pytest
from harness import Core, _csrf, new_org, sign_up
from playwright.async_api import async_playwright, expect

from resana_core.kit.ids import new_id
from resana_core.models import MarketJob

from .test_people_page import _joins, _post

pytestmark = pytest.mark.integration


async def test_recruiter_removal_closes_both_tabs_and_denies_the_old_form(
    core: Core, tmp_path: Path
) -> None:
    output = Path(os.getenv("CAPTURE_WORKSPACE", str(tmp_path)))
    owner = await sign_up(core, "Hiring owner")
    company = "Ivory Maritime"
    title = "Private warehouse opening"
    org = await new_org(core, owner, company)
    recruiter = await _joins(core, owner, org, "Recruiter Reese", "recruiter")
    job = new_id("mjob")
    async with core.rt.sessionmaker() as session, session.begin():
        session.add(
            MarketJob(
                id=job,
                org_id=org,
                product="core",
                external_id=job,
                title=title,
                city="Tehran",
                description_fa="Private description",
            )
        )
    url = f"/orgs/{org}/jobs?job={job}"
    original = await recruiter.browser.get(url)
    assert original.status_code == 200
    assert original.headers["cache-control"] == "no-store"
    old_form = {"csrf": _csrf(original.text), "stage": "paused"}
    access = f"/orgs/{org}/access"
    headers = {"X-Page-User": recruiter.user_id, "X-Page-Role": "recruiter"}
    ok = await recruiter.browser.head(access, headers=headers)
    assert ok.status_code == 204
    assert "no-store" in ok.headers["cache-control"]
    assert (await owner.browser.head(access, headers=headers)).status_code == 404
    wrong = {**headers, "X-Page-Role": "admin"}
    assert (await recruiter.browser.head(access, headers=wrong)).status_code == 404
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        context = await browser.new_context(base_url=core.base_url, reduced_motion="reduce")
        await context.add_cookies(
            [
                {"name": k, "value": v, "url": core.base_url}
                for k, v in recruiter.browser.cookies.items()
            ]
        )
        tabs = []
        for lang, width in (("en", 1440), ("fa", 375)):
            tab = await context.new_page()
            tab.set_default_timeout(6500)
            await tab.set_viewport_size({"width": width, "height": 844})
            await tab.goto(f"{url}&lang={lang}")
            await expect(tab.locator("main")).to_contain_text(title)
            tabs.append((lang, tab))

        response = await _post(owner, org, f"/members/{recruiter.user_id}/remove", {})
        assert response.status_code == 303
        assert (await recruiter.browser.head(access, headers=headers)).status_code == 404
        for _ in range(2):
            denied = await recruiter.browser.post(f"/orgs/{org}/jobs/{job}", data=old_form)
            assert denied.status_code == 404
            assert title not in denied.text
            assert company not in denied.text
            assert 'href="/home"' in denied.text
        for lang, tab in tabs:
            await tab.bring_to_front()
            await tab.evaluate("window.dispatchEvent(new Event('focus'))")
            await expect(tab.locator("main")).not_to_contain_text(title)
            await expect(tab.locator("[data-workspace-return]")).to_be_visible()
            assert company not in await tab.locator("body").inner_text()
            assert not await tab.locator("main form").count()
            back = await tab.goto(f"{url}&lang={lang}")
            assert back
            assert back.status == 404
            visible = await tab.locator("body").inner_text()
            assert title not in visible
            assert company not in visible
            assert not await tab.locator("main form").count()
            await tab.evaluate("document.fonts.ready")
            assert await tab.evaluate("document.documentElement.scrollWidth <= innerWidth")
            await tab.screenshot(path=output / f"core-access-return-{lang}.png", full_page=True)
            await tab.locator("[data-workspace-return]").click()
            await tab.wait_for_url("**/home")
            await expect(tab.locator("main")).not_to_contain_text(company)
        await browser.close()
    async with core.rt.sessionmaker() as session:
        current = await session.get_one(MarketJob, job)
        assert current.status != "paused"
