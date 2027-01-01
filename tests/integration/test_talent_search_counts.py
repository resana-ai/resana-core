"""Browser checks for whole-search counts and page-local filters on first-party receipts."""

import os
from pathlib import Path

import pytest
from playwright.async_api import async_playwright, expect

pytestmark = [
    pytest.mark.browser,
    pytest.mark.anyio,
    pytest.mark.skipif(not os.getenv("CORE_TEST_CHROMIUM"), reason="needs Chromium"),
]


async def test_search_totals_are_distinct_from_the_current_page() -> None:
    script = Path(__file__).parents[2] / "src/resana_core/web/static/studio-rich.js"
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(
            executable_path=os.environ["CORE_TEST_CHROMIUM"], args=["--no-sandbox"]
        )
        try:
            for locale in ("fa", "en"):
                page = await browser.new_page(locale=locale)
                await page.set_content(
                    '<script id="copilot-config" type="application/json">{"locale":"'
                    + locale
                    + '"}</script>'
                )
                await page.add_script_tag(path=script)
                await page.evaluate(
                    """() => {
                      function add(id, total, tool = "separ.search_records", flags = {}) {
                        const result = {items:[{title:"Oak"},{title:"Pine"}],total,next_cursor:"2"};
                        const receipt = {status:"ok",tool,tool_class:"read",
                          outcome:{status:"ok",result,...flags}};
                        const card = window.resanaRich.result(result,receipt);
                        card.id = id;
                        document.body.append(card);
                      }
                      add("paged", 10000);
                      add("small", 1);
                      add("imprecise", 2.1);
                      add("fake", "10000");
                      add("other", 10000, "other.search_records");
                      add("cut", 10000, "vitrin.search_records", {cut:true});
                      add("truncated", 10000, "tajrobe.search_records", {truncated:true});
                      add("denied", 10000, "separ.find_lawyers", {status:"denied"});
                    }"""
                )
                note = page.locator("[data-search-total]")
                await expect(note).to_have_count(1)
                await expect(note).to_have_attribute("data-search-total", "10000")
                await expect(note).to_contain_text(
                    "۱۰٬۰۰۰ نتیجه" if locale == "fa" else "10,000 matches"
                )
                await page.locator("#paged").get_by_role("searchbox").fill("Pine")
                await expect(page.locator("#paged tbody tr")).to_have_count(1)
                await expect(note).to_have_attribute("data-search-total", "10000")
                await page.close()
        finally:
            await browser.close()


@pytest.mark.parametrize(("locale", "width"), [("en", 1440), ("fa", 375)])
async def test_tracker_prioritises_next_action_and_sorts_by_instant(
    locale: str, width: int
) -> None:
    """Keep the follow-up visible when both applied time and posting data exist."""
    script = Path(__file__).parents[2] / "src/resana_core/web/static/studio-rich.js"
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(
            executable_path=os.environ["CORE_TEST_CHROMIUM"], args=["--no-sandbox"]
        )
        try:
            page = await browser.new_page(
                locale=locale, viewport={"width": width, "height": 820}, timezone_id="Asia/Tehran"
            )
            await page.set_content(
                '<script id="copilot-config" type="application/json">{"locale":"'
                + locale
                + '"}</script>'
            )
            await page.add_script_tag(path=script)
            await page.evaluate(
                """() => {
                const row = (title,when) => ({
                  title, company_name:"Studio", stage:"applied", city:"Tabriz", source:"referral",
                  created_at:"2026-02-07T02:00:00Z", applied_at:"2026-02-08T02:00:00Z",
                  next_action_at:when
                });
                const result = {items:[
                  row("Later","2026-02-10T07:00:00Z"), row("No date",null),
                  row("Earlier","2026-02-10T09:00:00+03:30")
                ],total:3};
                const receipt = {status:"ok",tool:"jaryan.list_tracked_applications",tool_class:"read",
                    outcome:{status:"ok",result}};
                document.body.append(window.resanaRich.result(result,receipt));
                }"""
            )
            sort = page.locator('[data-order="next_action_at"]')
            await expect(sort).to_have_accessible_name(
                "Next action" if locale == "en" else "اقدام بعدی"
            )
            await expect(page.locator('[data-order="company_name"]')).to_be_visible()
            rows = page.locator("tbody tr")
            await sort.press("Enter")
            await expect(rows.nth(0)).to_contain_text("Earlier")
            await expect(rows.nth(1)).to_contain_text("Later")
            await expect(rows.last).to_contain_text("No date")
            rendered = await page.evaluate(
                """locale => new Intl.DateTimeFormat(locale,
                  {dateStyle:"medium", timeStyle:"short"}).format(new Date("2026-02-10T05:30:00Z"))""",
                "en-GB" if locale == "en" else "fa-IR",
            )
            follow_up = rows.first.locator('time[datetime="2026-02-10T09:00:00+03:30"]')
            await expect(follow_up).to_have_text(rendered)
            await expect(sort).to_be_focused()
            await sort.press("Space")
            await expect(rows.first).to_contain_text("Later")
            await expect(rows.last).to_contain_text("No date")
            await page.get_by_role("searchbox").fill("Studio")
            await expect(rows).to_have_count(3)
            await page.get_by_role("searchbox").fill(rendered)
            await expect(rows).to_have_count(1)
            await expect(rows.first).to_contain_text("Earlier")
        finally:
            await browser.close()
