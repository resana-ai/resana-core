"""Open the shipped viewer and check what each product selection actually loads."""

import os
import re
from pathlib import Path
from urllib.parse import urlencode

import pytest
from playwright.async_api import async_playwright, expect

ROOT = Path(__file__).resolve().parents[2]
VIEWER = ROOT / "src/resana_core/web/static/reference/index.html"


@pytest.mark.anyio
@pytest.mark.integration
@pytest.mark.browser
async def test_reference_switches_catalogue_and_tools_in_both_languages() -> None:
    products = sorted(path.stem for path in (ROOT / "deploy/products").glob("*.yaml"))
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(executable_path=os.getenv("PW_CHROMIUM_PATH"))
        try:
            page = await browser.new_page()
            faults: list[str] = []
            page.on("pageerror", lambda error: faults.append(str(error)))
            for language, direction in (("en", "ltr"), ("fa", "rtl")):
                query = urlencode({"product": products[0], "lang": language})
                await page.goto(f"{VIEWER.as_uri()}?{query}")
                select = page.locator("#product")
                await expect(select).to_be_visible()
                options = await select.locator("option").evaluate_all(
                    "opts => opts.map(o => o.value)"
                )
                assert sorted(options) == sorted(["core", *products])
                for product in [*products, "core"]:
                    if product != products[0]:
                        await select.select_option(product)
                        await page.wait_for_url(re.compile(rf"[?&]product={product}(?:&|$)"))
                    await expect(select).to_have_value(product)
                    await expect(page.locator("html")).to_have_attribute("dir", direction)
                    await expect(page.locator("#modes [data-section=api]")).to_be_visible()
                    scripts = await page.locator("script[src]").evaluate_all(
                        "items => items.map(el => el.getAttribute('src'))"
                    )
                    assert f"{product}.js" in scripts
                    if product != "core":
                        assert f"{product}.tools.js" in scripts
                        assert await page.evaluate("window.ResanaToolSchema.product") == product
                    else:
                        assert not any(src.endswith(".tools.js") for src in scripts)
                    assert not faults
        finally:
            await browser.close()
