"""Core's date and time fields in the reader's calendar (web/static/when.js), and without scripts."""

import os
from datetime import UTC, datetime

import pytest
from harness import Core, sign_up
from playwright.async_api import async_playwright, expect
from test_workspace_browser import Eyes

pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(
        not os.getenv("CORE_TEST_CHROMIUM"), reason="Enable the isolated Chromium integration suite"
    ),
]


async def test_dates_are_chosen_in_the_readers_calendar(core: Core) -> None:
    person = await sign_up(core, "Sara Ahmadi")
    cookies = {c.name: c.value or "" for c in person.browser.cookies.jar}
    async with async_playwright() as play:
        browser = await play.chromium.launch(args=["--no-sandbox"])
        eyes = Eyes(core, browser, cookies)
        page = await eyes.page({"width": 390, "height": 844}, "dark")
        await eyes.go(page, "/account/calendar", "fa")
        plain, face = page.locator('input[name="start"]'), page.locator("#start")
        await expect(plain).to_be_hidden()

        # a required field that is empty opens instead of sending the form
        await page.locator('form[action$="/time-off"] button[type="submit"]').click()
        await expect(page.locator(".when-box")).to_be_visible()
        assert page.url.split("?")[0].endswith("/account/calendar")
        await page.keyboard.press("Escape")
        await expect(page.locator(".when-box")).to_have_count(0)

        await face.click()
        # the first of Mordad 1405 is 23 July 2026
        await plain.evaluate("(e) => { e.value = '2026-07-23T09:00' }")
        await page.keyboard.press("Escape")
        await face.click()
        box = page.locator(".when-box")
        await expect(box.locator(".when-head strong")).to_contain_text("مرداد ۱۴۰۵")
        await expect(box.locator('[data-day="2026-07-23"]')).to_have_text("۱")
        await expect(box.locator('[role="columnheader"]').first).to_have_attribute(
            "aria-label", "شنبه"
        )
        await box.locator('[data-day="2026-07-25"]').click()
        await box.locator(".h button").nth(14).click()
        await box.locator(".m button").nth(6).click()
        assert await plain.input_value() == "2026-07-25T14:30"
        await expect(face).to_contain_text("۱۴:۳۰")
        # keys: one week on, then to the next month, and Escape gives the focus back
        await box.locator('[data-day="2026-07-25"]').focus()
        await page.keyboard.press("ArrowDown")
        await expect(box.locator('[data-day="2026-08-01"]')).to_be_focused()
        await page.keyboard.press("ArrowLeft")  # onward, in a page read from the right
        await expect(box.locator('[data-day="2026-08-02"]')).to_be_focused()
        await page.keyboard.press("PageDown")
        await expect(box.locator(".when-head strong")).to_contain_text("شهریور ۱۴۰۵")
        await page.keyboard.press("Escape")
        await expect(face).to_be_focused()

        await eyes.go(page, "/account/calendar", "en")
        await page.locator("#start").click()
        now = datetime.now(UTC)
        await expect(page.locator(".when-head strong")).to_have_text(f"{now:%B %Y}")
        await expect(page.locator('.when-box [role="columnheader"]').first).to_have_attribute(
            "aria-label", "Monday"
        )
        assert not eyes.faults, eyes.faults

        simple = await browser.new_context(java_script_enabled=False)
        await simple.add_cookies(
            [{"name": k, "value": v, "url": core.base_url} for k, v in cookies.items()]
        )
        bare = await simple.new_page()
        await bare.goto(f"{core.base_url}/account/calendar?lang=fa")
        await expect(bare.locator('input[name="start"]')).to_be_visible()
        await browser.close()
