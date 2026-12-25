"""Review product and seat prices in a signed-in browser without contacting a gateway."""

import os
import re
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest
from harness import Core, Person, new_org, sign_up
from playwright.async_api import Browser, Dialog, Page, async_playwright, expect
from sqlalchemy import func, select

from resana_core.models import Payment
from resana_core.providers.payments import Zarinpal

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.integration,
    pytest.mark.browser,
    pytest.mark.skipif(not os.getenv("CORE_TEST_CHROMIUM"), reason="Enable isolated Chromium"),
]

SCREENS = (("en", 1440), ("fa", 390), ("fa", 1440), ("en", 320))
DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def total(text: str) -> int:
    return int(re.sub("[^0-9]", "", text.translate(DIGITS)))


async def _page(
    core: Core, person: Person, browser: Browser, width: int, faults: list[str]
) -> Page:
    ctx = await browser.new_context(
        base_url=core.base_url,
        viewport={"width": width, "height": 1000},
        color_scheme="dark",
        reduced_motion="reduce",
    )
    await ctx.add_cookies(
        [{"name": k, "value": v, "url": core.base_url} for k, v in person.browser.cookies.items()]
    )
    await ctx.add_init_script("localStorage.setItem('resana.theme','dark')")
    page = await ctx.new_page()
    page.set_default_timeout(6500)
    page.on("pageerror", lambda error: faults.append(str(error)[:80]))
    return page


async def _capture(page: Page, lang: str, width: int, name: str) -> None:
    await page.evaluate("document.fonts.ready")
    await expect(page.locator("html")).to_have_attribute("lang", lang)
    if output := os.getenv("CAPTURE_WORKSPACE"):
        await page.screenshot(
            path=Path(output) / f"{name}-{lang}-{width}.png", animations="disabled"
        )
    overflow = await page.evaluate(
        """() => {
            if(document.documentElement.scrollWidth <= innerWidth + 1) return [];
            const elements = [...document.body.querySelectorAll("*")].filter(el=>{
                const box=el.getBoundingClientRect();
                return box.right > innerWidth+1 || box.left < -1;
            });
            return [document.documentElement.scrollWidth,...elements.slice(0,8)
                .map(el=>el.tagName+"."+el.className+":"+el.clientWidth)];
        }"""
    )
    assert not overflow, (name, lang, width, overflow)


async def test_seat_totals_and_cancelled_checkout(
    core: Core, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await sign_up(core, "Reese Stone")
    org = await new_org(core, owner, "Northlight Studio")
    route = f"/orgs/{org}/billing"
    faults: list[str] = []
    contacts: list[str] = []

    def no_provider(request: httpx.Request) -> httpx.Response:
        contacts.append(request.url.path)
        raise AssertionError("A cancelled checkout contacted the provider")

    async with (
        async_playwright() as pw,
        httpx.AsyncClient(transport=httpx.MockTransport(no_provider)) as client,
    ):
        monkeypatch.setattr(core.rt, "payments", Zarinpal(client, "test-only", sandbox=True))
        browser = await pw.chromium.launch()
        for lang, width in SCREENS:
            page = await _page(core, owner, browser, width, faults)
            await page.goto(f"{route}?product=ahanroba&lang={lang}")
            form = page.locator('form:has(input[value="ahanroba-agency"])')
            seats = form.locator('[name="seats"]')
            period = form.locator('[name="period"]')
            due = form.locator("[data-seat-total]")
            await expect(seats).to_have_value("3")
            assert total(await due.inner_text()) == 237_000_000
            await seats.fill("2")
            await expect(due).to_be_empty()
            await seats.fill("4")
            await period.select_option("year")
            assert total(await due.inner_text()) == 3_033_600_000
            await form.scroll_into_view_if_needed()
            await _capture(page, lang, width, "agency")
            seen: list[str] = []

            async def cancel(dialog: Dialog, messages: list[str] = seen) -> None:
                messages.append(dialog.message)
                await dialog.dismiss()

            async with page.expect_event("dialog") as dialogs:
                page.once("dialog", cancel)
                await form.locator("button[type=submit]").click()
            dialog = await dialogs.value
            assert dialog.type == "confirm"
            assert len(seen) == 1
            assert str(3_033_600_000) in re.sub("[^0-9]", "", seen[0].translate(DIGITS))
            assert urlsplit(page.url).path == route
            await page.locator('a.tab[href$="?product=kadr"]').click()
            team = page.locator('.plan:has(input[value="kadr-team"])')
            await team.locator("summary").click()
            await expect(team.locator("details")).to_have_attribute("open", "")
            await expect(team.locator("option[value=year]")).to_have_attribute(
                "data-irr", "374400000"
            )
            await _capture(page, lang, width, "kadr")
            await page.locator('a.tab[href$="?product=niroo"]').click()
            links = page.locator(f'.plans a[href$="/{lang}/settings/billing"]')
            await expect(links).to_have_count(3)
            await expect(page.locator("[data-checkout]")).to_have_count(0)
            await _capture(page, lang, width, "niroo")
            await expect(
                page.locator('.tabs a[aria-current=page] img[src$="niroo-icon.svg"]')
            ).to_be_visible()
            await page.context.close()
        await browser.close()
    assert not faults
    assert not contacts
    async with core.rt.sessionmaker() as s:
        assert (
            await s.scalar(select(func.count()).select_from(Payment).where(Payment.org_id == org))
            == 0
        )


async def test_find_edit_and_return_to_a_plan(core: Core, staff: Person) -> None:
    faults: list[str] = []
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        for lang, width in SCREENS:
            page = await _page(core, staff, browser, width, faults)
            await page.goto(f"/admin/plans?lang={lang}")
            filters = page.locator("[data-plan-filter]")
            product = filters.locator("select")
            term = filters.locator("input[type=search]")
            plans = page.locator("form[data-product]:visible")
            await expect(filters).to_be_visible()
            await product.select_option("kadr")
            await expect(plans).to_have_count(4)
            await term.fill("ai_screenings_month")
            await expect(plans).to_have_count(4)
            await term.fill("kadr-TEAM")
            await expect(plans).to_have_count(1)
            await expect(plans.locator('[name="price_month_irr"]')).to_have_value("39000000")
            await expect(plans.locator('[name="limit_ai_screenings_month"]')).to_have_value("1000")
            if width == 1440:
                for view in (1371, 1451, 1561, 1920, 1440):
                    await page.set_viewport_size({"width": view, "height": 1000})
                    await expect(page.locator(".menu > summary").first).to_be_in_viewport(
                        ratio=0.99
                    )
                    assert await page.evaluate(
                        "document.documentElement.scrollWidth <= innerWidth + 1"
                    ), (view, lang)
            await _capture(page, lang, width, "operator")
            await term.fill("no-such-plan")
            await expect(plans).to_have_count(0)
            await expect(page.locator("[data-plan-empty]")).to_be_visible()
            await filters.locator("button[type=reset]").click()
            await expect(product).to_have_value("")
            await expect(term).to_have_value("")
            await product.select_option("niroo")
            await term.fill("niroo-project")
            await expect(plans).to_have_count(1)
            await expect(plans.locator('[name="price_once_irr"]')).to_have_value("14900000")
            await expect(plans.locator('[name="price_month_irr"]')).to_have_count(0)
            await plans.locator('button[type="submit"]').click()
            await expect(page.locator('form[action="/admin/plans/niroo-project"]')).to_be_visible()
            assert urlsplit(page.url).path == "/admin/plans"
            await expect(page.locator("[role=status][data-price-saved]")).to_be_visible()
            await page.context.close()
        await browser.close()
    assert not faults
