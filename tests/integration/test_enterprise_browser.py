"""Bilingual manager checks against running Core. Set CAPTURE_WORKSPACE for review images."""

import os
import secrets
from datetime import UTC, datetime
from pathlib import Path

import pytest
from harness import Core, new_org, sign_up
from playwright.async_api import Page, async_playwright, expect

from resana_core.models import Membership, User
from resana_core.services import ai_guide, automations, webhooks

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.browser,
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("CORE_TEST_CHROMIUM"), reason="Enable isolated Chromium"),
]


async def _evidence(page: Page, lang: str, name: str, selector: str) -> None:
    await page.evaluate("document.fonts.ready")
    el = page.locator(selector)
    await expect(el).to_be_visible()
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth+1"), name
    output = os.getenv("CAPTURE_WORKSPACE")
    if output:
        await el.screenshot(path=Path(output) / f"core-{name}-{lang}.png", animations="disabled")


@pytest.mark.parametrize(("lang", "width"), [("en", 1440), ("fa", 390)])
async def test_manager_recovery_controls(core: Core, lang: str, width: int) -> None:
    reviewer = await sign_up(core, "Ava")
    other = await sign_up(core, "Sara")
    org = await new_org(core, reviewer, f"Atlas {secrets.token_hex(3)}", install=False)
    base = f"/orgs/{org}"
    fa = lang == "fa"
    async with core.rt.sessionmaker() as session, session.begin():
        session.add(
            Membership(
                org_id=org, user_id=other.user_id, role="admin", created_at=datetime.now(UTC)
            )
        )
        await session.flush()
        actor = await session.get_one(User, other.user_id)
        for name in (
            ["مرور مصاحبه‌ها", "پیشنهادهای شغلی"] if fa else ["Interview review", "Pending offers"]
        ):
            spec = {
                "name": name,
                "trigger": {"type": "schedule", "days": ["mon", "thu"], "at": "10:00"},
                "actions": [{"type": "notify", "to": "owner", "text": name}],
            }
            await automations.save(session, core.rt, org_id=org, actor=actor, raw=spec, active=True)
        for version, days in enumerate([20, 25]):
            facts = f"{days} روز مرخصی با حقوق" if fa else f"{days} days of paid leave"
            body = {
                "facts": [facts],
                "wording": [("ساعت کاری شناور" if fa else "Flexible hours")] if version else [],
            }
            await ai_guide.save(
                session, org_id=org, actor_id=reviewer.user_id, body=body, version=version
            )
            await session.flush()
        sub, _ = await webhooks.create(
            session,
            core.rt,
            org_id=org,
            product="core",
            url="http://127.0.0.1:9/receipts",
            events=["core.job.closed"],
            actor={"type": "user", "id": reviewer.user_id},
        )
        failed = await webhooks.send_test(session, core.rt, sub)
        assert failed.status == "failed"
        hook = base + f"/webhooks/{sub.id}"
    faults: list[str] = []
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        context = await browser.new_context(
            viewport={"width": width, "height": 915}, base_url=core.base_url
        )
        await context.add_cookies(
            [
                {"name": k, "value": v, "url": core.base_url}
                for k, v in reviewer.browser.cookies.items()
            ]
        )
        await context.add_init_script("localStorage.setItem('resana.theme','dark')")
        page = await context.new_page()
        page.set_default_timeout(12000)
        page.on("pageerror", lambda e: faults.append(str(e)[:80]))
        page.on("dialog", lambda d: d.accept())
        await page.goto(base + f"/ai?lang={lang}")
        await page.locator('a[href^="?compare=1"]').click()
        await _evidence(page, lang, "guide", "#compare")
        await expect(page.locator("#compare ins")).to_contain_text("20")
        await page.locator("[data-guide-cancel]").click()
        await expect(page.locator('input[name="version"]').first).to_have_value("2")
        await page.locator('a[href^="?compare=1"]').click()
        await page.locator('button[value="restore"]').click()
        await expect(page.locator('input[name="version"]').first).to_have_value("3")

        await page.goto(base + "/ai/usage")
        await page.locator('[name="monthly_tokens"]').fill("10000")
        await page.locator('[name="warning_percent"]').select_option("80")
        await page.locator(f'[name="warning_recipient"][value="{reviewer.user_id}"]').check()
        await page.locator('form:has([name="monthly_tokens"]) button[type="submit"]').click()
        await page.wait_for_url("**/ai/usage?saved=1")
        await expect(page.locator('[name="warning_percent"]')).to_have_value("80")
        await _evidence(page, lang, "allowance", 'section.card:has([name="monthly_tokens"])')

        await page.goto(hook)
        await _evidence(page, lang, "webhook", "#log")
        await page.locator('#log button[value="retry"]').click()
        await page.wait_for_url("**?saved=retry#log")
        await expect(page.locator("#log [data-next-attempt]")).to_be_visible()
        await expect(page.locator("#log button")).to_have_count(0)

        await page.goto(base + "/members")
        await page.locator(f'form[action$="/{other.user_id}/remove"] button').click()
        await expect(page.locator("[data-next-run]")).to_have_count(2)
        await page.locator('select[name^="owner_"]').first.select_option(reviewer.user_id)
        await _evidence(page, lang, "transfer", "form:has([data-next-run])")
        await page.locator('form:has([data-next-run]) button[type="submit"]').click()
        await page.wait_for_url("**/members")
        await expect(page.locator(f'form[action$="/{other.user_id}/remove"]')).to_have_count(0)
        await browser.close()
    assert not faults
