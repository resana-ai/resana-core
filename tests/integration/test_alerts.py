"""Isolated operator destinations, event routing, revocation, and independent receiver checks."""

import os
import secrets
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from harness import Core, _csrf, new_org, sign_up
from playwright.async_api import async_playwright
from pydantic import SecretStr
from sqlalchemy import select

from resana_core.kit.events import CloudEvent, topic_for
from resana_core.models.integrations import AlertDelivery
from resana_core.services import alerts
from resana_core.workers import events


async def test_event_routing(core: Core, monkeypatch: pytest.MonkeyPatch) -> None:
    owner = await sign_up(core, "Alert Owner")
    outsider = await sign_up(core, "Another Owner")
    org = await new_org(core, owner, "آبان")
    peer = await new_org(core, outsider, "Another Org", install=False)
    route = f"/orgs/{org}/destinations"
    csrf = _csrf((await owner.browser.get(f"/orgs/{org}/products")).text)
    foreign = _csrf((await outsider.browser.get(f"/orgs/{peer}/products")).text)
    slug = "alerts-" + secrets.token_hex(5)
    token = secrets.token_hex(18)
    managed = {"operations": SecretStr(f"ntfys://ntfy.example.test/{token}")}
    live = bool(os.getenv("RESANA_TEST_ALERTS"))
    if live:
        managed = {
            "operations": SecretStr(f"ntfy://127.0.0.1:18185/{slug}?image=no"),
            "support": SecretStr(os.environ["GOTIFY_URL"]),
            "mail": SecretStr(
                f"mailto://127.0.0.1:{core.mailpit.smtp_port}/?from=team%40resana.test&to={slug}%40resana.test&smtp=127.0.0.1&mode=insecure&format=text"
            ),
        }
    monkeypatch.setattr(core.rt.settings, "alert_destinations", {org: managed})
    assert len(alerts.directory()) > 100
    listing = await owner.browser.get(route)
    assert listing.status_code == 200
    assert token not in listing.text
    for value in managed.values():
        assert value.get_secret_value() not in listing.text
    assert (await outsider.browser.get(route)).status_code == 404
    async with core.rt.sessionmaker() as session:
        catalog = await alerts.groups(session, org)
    assert "vaght.booking.created" in catalog["vaght"]
    assert "core.job.published" in catalog["core"]
    names = [e for key in catalog for e in catalog[key]]
    print(
        f"{len(alerts.directory())} destination plugins, {len(names)} declared event types across {len(catalog)} installed products"
    )
    setup = route + "/operations"
    data = {
        "action": "save",
        "event": ["core.job.published", "vaght.booking.created"],
        "revision": "0",
        "csrf": csrf,
    }
    assert (await outsider.browser.post(setup, data={**data, "csrf": foreign})).status_code in (
        403,
        404,
    )
    assert (await owner.browser.post(setup, data={**data, "csrf": "invalid"})).status_code == 403
    assert (await owner.browser.post(setup, data={**data, "event": ["*"]})).status_code == 422
    assert (await owner.browser.post(setup, data=data)).status_code == 303
    assert (await owner.browser.post(setup, data=data)).status_code == 409

    async def emit(event_type: str, tenant: str = org, *, stale: bool = False) -> None:
        now = datetime.now(UTC)
        e = CloudEvent(
            type=event_type,
            tenantid=tenant,
            source="resana/" + event_type.split(".")[0],
            time=now - timedelta(days=1) if stale else now,
            data={"sensitive_marker": token},
        )
        await events.handle(core.rt, topic_for(e.type), e)
        await events.handle(core.rt, topic_for(e.type), e)

    await emit("core.job.published", peer)
    await emit("core.job.published", stale=True)
    await emit("core.job.closed")
    await emit("vaght.booking.created")
    async with core.rt.sessionmaker() as session:
        pending = (
            await session.scalars(select(AlertDelivery).where(AlertDelivery.org_id == org))
        ).all()
    assert len(pending) == 1
    assert (
        await owner.browser.post(setup, data={**data, "action": "pause", "revision": "1"})
    ).status_code == 303
    assert await alerts.dispatch_due(core.rt) == 1
    async with core.rt.sessionmaker() as session:
        assert (
            await session.scalar(select(AlertDelivery.status).where(AlertDelivery.org_id == org))
        ) == "cancelled"
    if live:
        assert (await owner.browser.post(setup, data={**data, "revision": "2"})).status_code == 303
        assert (await owner.browser.post(route + "/mail", data=data)).status_code == 303
        assert (
            await owner.browser.post(route + "/support", data={**data, "event": names})
        ).status_code == 303
        await emit("core.job.published")
        await emit("vaght.booking.created")
        assert await alerts.dispatch_due(core.rt) == 6
        async with httpx.AsyncClient() as http:
            messages = (await http.get(f"http://127.0.0.1:18185/{slug}/json?poll=1")).text
            assert "Booking created" in messages
            assert "Job published" in messages
            assert token not in messages
            gotify = await http.get(
                os.environ["GOTIFY_BASE"] + "/message",
                auth=(os.environ["GOTIFY_USER"], os.environ["GOTIFY_PASSWORD"]),
            )
            assert gotify.is_success
            assert "Job published" in gotify.text
            assert "Booking created" in gotify.text
        emails = await core.mailpit.texts_to(slug + "@resana.test")
        assert len(emails) == 2
        assert token not in str(emails)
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
                page = await ctx.new_page()
                page.set_default_timeout(5500)
                for width, lang, suffix in [
                    (1440, "fa", ""),
                    (390, "fa", "-mobile"),
                    (1440, "en", "-en"),
                ]:
                    await page.set_viewport_size({"width": width, "height": 950})
                    await page.goto(core.base_url + route + "?lang=" + lang)
                    await page.evaluate("document.fonts.ready")
                    await page.locator("#adapter-filter").fill("slack")
                    assert await page.locator("[data-adapter]:visible").count() == 1
                    assert await page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
                    await page.screenshot(
                        path=f"{directory}/core-destinations{suffix}.png", animations="disabled"
                    )
                    await page.locator("#adapters").scroll_into_view_if_needed()
                    await page.screenshot(
                        path=f"{directory}/core-connectors{suffix}.png", animations="disabled"
                    )
                await browser.close()
        if os.getenv("RESANA_TEST_EVENT_MATRIX"):
            for name in names:
                if name not in data["event"]:
                    await emit(name)
            n = await alerts.dispatch_due(core.rt, limit=len(names) + 10)
            assert n == len(names) - 2
            async with core.rt.sessionmaker() as session:
                completed = (
                    await session.scalars(
                        select(AlertDelivery.event).where(
                            AlertDelivery.org_id == org,
                            AlertDelivery.target == "support",
                            AlertDelivery.status == "sent",
                        )
                    )
                ).all()
            assert sorted(completed) == sorted(names)
            print(f"{len(completed)} unique event types accepted by Gotify")
    await owner.browser.aclose()
    await outsider.browser.aclose()
