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
