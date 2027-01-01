"""Use the signed-in menus, colleague search and weekly schedule in a fresh browser."""

import os
import re

import pytest
from harness import Core
from playwright.async_api import Page, expect
from test_guide_navigation import _diagram, _focus, _reader, _visit, _zoom
from test_workspace import _member, _owner

from resana_core.i18n import Translator

pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(not os.getenv("CORE_TEST_CHROMIUM"), reason="needs Chromium"),
]
VIEWS = [("en", 375), ("fa", 375), ("en", 1440), ("fa", 1440)]


async def _layout(page: Page, lang: str) -> None:
    await expect(page.locator("html")).to_have_attribute("lang", lang)
    await expect(page.locator("html")).to_have_attribute("dir", Translator(lang).dir)
    await page.evaluate("document.fonts.ready")
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")


async def test_account_menu_and_colleague_result_return(core: Core) -> None:
    for lang, width in VIEWS:
        await _account_menu_and_colleague_result_return(core, lang, width)


async def _account_menu_and_colleague_result_return(core: Core, lang: str, width: int) -> None:
    owner, workspace = await _owner(core, "Calendar Manager")
    # The results deliberately share the same destination.
    await _member(core, owner, workspace, "viewer", "Aria Morris")
    colleague = "Zara Morris"
    await _member(core, owner, workspace, "viewer", colleague)
    async with _reader(core, owner) as page:
        await _visit(page, core, "/account", lang, width)
        menu = page.locator(".topbar details.menu")
        trigger = menu.locator("summary")
        home = menu.locator('a[href="/home"]')
        search = menu.locator('a[href="/search"]')
        await expect(trigger).to_have_accessible_name(Translator(lang)("nav.account_menu"))
        await trigger.press("ArrowDown")
        await _focus(home)
        await page.keyboard.press("Tab")
        await _focus(search)
        await page.keyboard.press("Escape")
        await expect(search).to_be_hidden()
        await _focus(trigger)

        await trigger.tap()
        await search.tap()
        await expect(page).to_have_url(core.base_url + "/search")
        await _layout(page, lang)
        form = page.get_by_role("search")
        query = form.get_by_role("searchbox")
        await _focus(query)
        await query.fill("Morris")
        await page.keyboard.press("Tab")
        submit = form.get_by_role("button", name="جست‌وجو" if lang == "fa" else "Search")
        await _focus(submit)
        await page.keyboard.press("Tab")
        org = form.locator("select[name=org]")
        if await org.count():
            await _focus(org)
            await org.select_option(workspace)
            await page.keyboard.press("Tab")
        scope = form.locator("select[name=kind]")
        await _focus(scope)
        await scope.select_option("people")
        await submit.tap()
        # Several colleagues match and all point at the same URL. Back must restore
        # the selected person, even when the first match has the same destination.
        results = page.locator('a[data-result^="core:people:"]')
        picked = results.filter(has_text=colleague)
        await expect(picked).to_have_count(1)
        await expect(results.first).not_to_have_text(re.compile(re.escape(colleague)))
        members = f"/orgs/{workspace}/members"
        await expect(results.first).to_have_attribute("href", members)
        await expect(picked).to_have_attribute("href", members)
        await _layout(page, lang)
        before = page.url
        if width == 375:
            await picked.tap()
        else:
            await picked.focus()
            await _focus(picked)
            await page.keyboard.press("Enter")
        await expect(page).to_have_url(core.base_url + members)
        await _layout(page, lang)
        row = page.locator("#roster tbody tr").filter(has_text=colleague)
        await expect(row.locator("strong")).to_have_text(colleague)
        selected = row.get_by_role("checkbox", name=re.compile(re.escape(colleague)))
        await selected.tap()
        await expect(selected).to_be_checked()
        await selected.press("Space")
        await expect(selected).not_to_be_checked()
        await page.go_back()
        await expect(page).to_have_url(before)
        await _focus(picked)
        await expect(scope).to_have_value("people")
        await expect(query).to_have_value("Morris")


async def test_calendar_dialog_returns_to_the_right_table_cell(core: Core) -> None:
    for lang, width in VIEWS:
        await _calendar_dialog_returns_to_the_right_table_cell(core, lang, width)


async def _calendar_dialog_returns_to_the_right_table_cell(
    core: Core, lang: str, width: int
) -> None:
    owner, _ = await _owner(core, "Weekly Schedule")
    async with _reader(core, owner) as page:
        await _visit(page, core, "/account", lang, width)
        side = page.locator("#sections")
        if width == 375:
            await page.locator(".panel-menu").tap()
            await expect(side).to_be_visible()
        calendar = side.locator('a[href="/account/calendar"]')
        if width == 375:
            await calendar.tap()
        else:
            await side.locator('a[href="/account/notifications"]').focus()
            await page.keyboard.press("Tab")
            await _focus(calendar)
            await page.keyboard.press("Enter")
        await expect(page).to_have_url(core.base_url + "/account/calendar")
        await _layout(page, lang)
        figure = page.locator("main .art-map")
        await _diagram(figure, 3)
        await _zoom(page, figure, touch=width == 375)
        await figure.locator(".art-zoom").tap()
        dialog = figure.get_by_role("dialog")
        await expect(dialog).to_have_accessible_name(Translator(lang)("suite.scene"))
        settings = dialog.locator('a[href="#schedule"]')
        await expect(settings).to_have_accessible_name("تنظیمات" if lang == "fa" else "Settings")
        await settings.tap()
        await expect(dialog).to_be_hidden()
        schedule = page.locator("#schedule")
        await expect(schedule).to_be_focused()
        rows = schedule.get_by_role("row")
        await expect(rows).to_have_count(7)
        first = rows.first
        day = first.get_by_role("checkbox")
        start, end = first.locator(".when").first, first.locator(".when").last
        await page.keyboard.press("Tab")
        await _focus(day)
        await expect(day).to_have_accessible_name(Translator(lang)("weekday.sat"))
        await page.keyboard.press("Tab")
        await _focus(start)
        await page.keyboard.press("Enter")
        picker = page.get_by_role("dialog")
        await expect(picker).to_have_accessible_name(Translator(lang)("calendar.from"))
        await _focus(picker.locator('.h [aria-pressed="true"]'))
        await page.keyboard.press("Escape")
        await expect(picker).to_be_hidden()
        await _focus(start)
        await page.keyboard.press("Tab")
        await _focus(end)

        # Edit only the second field of the day. No availability is submitted.
        inputs = schedule.locator('input[type="time"]')
        before = await inputs.evaluate_all("nodes => nodes.map(n => n.value)")
        assert len(before) == 14
        hour = 16 if before[1] != "16:35" else 17
        await end.tap()
        await expect(picker).to_have_accessible_name(Translator(lang)("calendar.to"))
        await picker.locator(".h button").nth(hour).tap()
        await picker.locator(".m").get_by_text("۳۵" if lang == "fa" else "35", exact=True).tap()
        await picker.get_by_role("button", name="تأیید" if lang == "fa" else "Done").tap()
        await expect(picker).to_be_hidden()
        await _focus(end)
        before[1] = f"{hour}:35"
        await expect(end).to_contain_text(Translator(lang).num(before[1]))
        assert await end.locator(".when-value").evaluate("e => e.scrollWidth <= e.clientWidth + 1")
        assert await inputs.evaluate_all("nodes => nodes.map(n => n.value)") == before
        await page.keyboard.press("Shift+Tab")
        await _focus(start)
        await _layout(page, lang)


async def test_mobile_sections_escape_returns_to_menu(core: Core) -> None:
    for lang in ("en", "fa"):
        await _mobile_sections_escape_returns_to_menu(core, lang)


async def _mobile_sections_escape_returns_to_menu(core: Core, lang: str) -> None:
    owner, _ = await _owner(core, "Mobile Account")
    async with _reader(core, owner) as page:
        await _visit(page, core, "/account", lang, 375)
        opener = page.locator("button.panel-menu")
        sections = page.locator("#sections")
        await expect(opener).to_have_attribute("aria-controls", "sections")
        await opener.tap()
        await expect(opener).to_have_attribute("aria-expanded", "true")
        await page.keyboard.press("Tab")
        await _focus(sections.locator('a[href="/account"]'))
        await page.keyboard.press("Escape")
        await expect(opener).to_have_attribute("aria-expanded", "false")
        await expect(sections).to_be_hidden()
        await _focus(opener)
