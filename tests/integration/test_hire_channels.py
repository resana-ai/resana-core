"""Real Core session, database and worker with the outbound provider transport isolated."""

import asyncio
import json
import os
import secrets
from datetime import UTC, datetime
from urllib.parse import parse_qs

import httpx
import pytest
from harness import Core, _csrf, new_org, sign_up
from playwright.async_api import async_playwright
from sqlalchemy import select

from resana_core.kit.ids import new_id
from resana_core.models import Connection, MarketJob, Org, Product
from resana_core.services import bot_updates, marketplace


async def test_vacancy_publish_and_hook_diagnostics(
    core: Core, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await sign_up(core, "Hiring Manager")
    stranger = await sign_up(core, "Not a member")
    org = await new_org(core, owner, "استودیو آبان")
    other = await new_org(core, stranger, "Other company")
    root = "/orgs/" + org
    settings = root + "/integrations"
    csrf = _csrf((await owner.browser.get(settings)).text)
    foreign_csrf = _csrf((await stranger.browser.get("/orgs/" + other + "/integrations")).text)
    job_id = new_id("mjob")
    async with core.rt.sessionmaker() as session, session.begin():
        company = await session.get(Org, org)
        assert company
        company.verified_at = datetime.now(UTC)
        session.add(
            MarketJob(
                id=job_id,
                org_id=org,
                product="core",
                external_id=job_id,
                title="طراح محصول",
                city="تهران",
                description_fa="Role details",
            )
        )
        moaref = await session.get(Product, "moaref")
        assert moaref
        previous = (moaref.manifest, moaref.app_url)
        moaref.manifest = {
            **moaref.manifest,
            "messenger": {"hook_url": "https://moaref.example.test/v1/hooks/messenger"},
        }
        moaref.app_url = "https://moaref.example.test"
    seen = []

    def handle(request: httpx.Request) -> httpx.Response:
        op = request.url.path.rsplit("/", 1)[-1]
        if op == "messenger":
            assert request.headers["Authorization"].startswith("Bearer ")
            assert request.headers["Resana-Event"] == "ping"
            return httpx.Response(204)
        if op == "sendMessage":
            text = (
                json.loads(request.content)["text"]
                if "json" in request.headers["content-type"]
                else parse_qs(request.content.decode())["text"][0]
            )
            seen.append(text)
        data = {
            "getMe": {"id": 88, "username": "careers_bot"},
            "getChat": {"id": 12, "title": "فرصت‌های شغلی", "username": "careers"},
            "getChatMember": {"status": "administrator"},
            "sendMessage": {"message_id": 234},
        }
        return httpx.Response(200, json={"ok": True, "result": data[op]})

    try:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as outbound:
            monkeypatch.setattr(core.rt, "http", outbound)
            for provider in ["telegram", "bale", "eitaa"]:
                result = await owner.browser.post(
                    settings,
                    data={
                        "provider": provider,
                        "channel": "@careers",
                        "bot_token": secrets.token_hex(14),
                        "csrf": csrf,
                    },
                )
                assert result.status_code == 303
            ping = settings + "/check-bot"
            assert (await stranger.browser.post(ping, data={"csrf": foreign_csrf})).status_code in (
                403,
                404,
            )
            assert (await owner.browser.post(ping, data={"csrf": "wrong"})).status_code == 403
            assert (await owner.browser.post(ping, data={"csrf": csrf})).status_code == 303
            await bot_updates.dispatch_due(core.rt)
            page = await owner.browser.get(settings)
            assert "HTTP 204" in page.text
            assert "/settings/bots" in page.text
            route = root + "/jobs/" + job_id + "/broadcast"
            async with core.rt.sessionmaker() as session:
                ids = (
                    await session.scalars(select(Connection.id).where(Connection.org_id == org))
                ).all()
            assert len(ids) == 3
            text = "طراح محصول · استودیو آبان · تهران\n" + marketplace.job_url(
                core.rt.settings.public_url, job_id
            )
            fields = {"csrf": csrf, "channel": ids[0], "preview": text}
            assert (
                await stranger.browser.post(route, data={**fields, "csrf": foreign_csrf})
            ).status_code in (403, 404)
            assert (
                await owner.browser.post(route, data={**fields, "csrf": "invalid"})
            ).status_code == 403
            assert (
                "changed"
                in (await owner.browser.post(route, data={**fields, "preview": "forged"})).headers[
                    "location"
                ]
            )
            assert not seen
            if directory := os.getenv("CAPTURE_PLAN"):
                async with async_playwright() as pw:
                    browser = await pw.chromium.launch()
                    ctx = await browser.new_context()
                    await ctx.add_cookies(
                        [
                            {"name": k, "value": v, "url": core.base_url}
                            for k, v in owner.browser.cookies.items()
                        ]
                    )
                    tab = await ctx.new_page()
                    tab.set_default_timeout(6000)
                    for width, lang, suffix in [
                        (1440, "fa", ""),
                        (390, "fa", "-mobile"),
                        (1200, "en", "-en"),
                    ]:
                        await tab.set_viewport_size({"width": width, "height": 960})
                        await tab.goto(core.base_url + settings + "?lang=" + lang)
                        await tab.evaluate("document.fonts.ready")
                        assert await tab.evaluate(
                            "document.documentElement.scrollWidth<=innerWidth+1"
                        )
                        await tab.screenshot(
                            path=f"{directory}/core-channels{suffix}.png",
                            full_page=True,
                            animations="disabled",
                        )
                        if width < 1170:
                            await tab.locator(".nav-toggle").click()
                        for menu in ["hiring", "agent", "doc", "connect"]:
                            trigger = tab.locator(f"#{menu}-menu summary")
                            await trigger.click()
                            assert await tab.locator("#topnav details[open]").count() == 1
                            assert await tab.locator(".feature-menu a:visible").count() >= 6
                            if width == 1440:
                                await tab.screenshot(
                                    path=f"{directory}/core-{menu}-nav.png", animations="disabled"
                                )
                            if menu != "connect":
                                await tab.keyboard.press("Escape")
                                assert await tab.locator("#topnav details[open]").count() == 0
                                assert await tab.locator("#topnav").is_visible()
                        assert await tab.locator(".feature-menu a").count() >= 33
                        assert await tab.evaluate(
                            "document.documentElement.scrollWidth<=innerWidth+1"
                        )
                        await tab.screenshot(
                            path=f"{directory}/core-menu{suffix}.png", animations="disabled"
                        )
                        await tab.locator('.feature-menu a[href*="item=bot"]').click()
                        await tab.locator("#list > details[open] [role=tabpanel]").wait_for()
                        await tab.screenshot(
                            path=f"{directory}/core-handbook{suffix}.png", animations="disabled"
                        )
                        await tab.goto(
                            core.base_url + root + "/jobs?job=" + job_id + "&lang=" + lang
                        )
                        await tab.locator("#broadcast summary").click()
                        await tab.evaluate("document.fonts.ready")
                        assert await tab.evaluate(
                            "document.documentElement.scrollWidth<=innerWidth+1"
                        )
                        await tab.screenshot(
                            path=f"{directory}/core-broadcast{suffix}.png",
                            full_page=True,
                            animations="disabled",
                        )
                    tab.on("dialog", lambda d: d.accept())
                    await tab.locator("#broadcast button[name=channel]").first.click()
                    await tab.locator("#broadcast [role=status]").wait_for()
                    await browser.close()
            responses = await asyncio.gather(
                *(
                    owner.browser.post(route, data={**fields, "channel": conn})
                    for conn in [*ids, *ids]
                )
            )
            assert all("receipt" in r.headers["location"] for r in responses)
            assert seen == [text] * 3
            close = await owner.browser.post(
                root + "/jobs/" + job_id, data={"csrf": csrf, "stage": "paused"}
            )
            assert close.is_redirect
            assert "changed" in (await owner.browser.post(route, data=fields)).headers["location"]
    finally:
        async with core.rt.sessionmaker() as session, session.begin():
            moaref = await session.get(Product, "moaref")
            assert moaref
            moaref.manifest, moaref.app_url = previous
        await owner.browser.aclose()
        await stranger.browser.aclose()
