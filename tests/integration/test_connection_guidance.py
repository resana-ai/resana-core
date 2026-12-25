"""Connection health from the organization's own verification attempts and job source contract."""

import os
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from harness import Core, _csrf, new_org, sign_up
from playwright.async_api import async_playwright, expect

from resana_core.kit.ids import new_id
from resana_core.models import Connection, Membership, WebhookSubscription
from resana_core.providers.messengers import MessengerError
from resana_core.services import connectors

pytestmark = [pytest.mark.anyio, pytest.mark.integration]


@pytest.fixture(autouse=True)
def agreement_required(core: Core, monkeypatch: pytest.MonkeyPatch) -> None:
    # Exercise the actual contract gate. No source-fetching worker is running.
    disabled = [s for s in core.rt.settings.job_sources_off if s != "arbeitnow"]
    monkeypatch.setattr(core.rt.settings, "job_sources_off", disabled)


async def _team(core: Core):
    owner = await sign_up(core, "Mina")
    viewer = await sign_up(core, "Sara")
    org = await new_org(core, owner, "Estuary " + secrets.token_hex(4))
    now = datetime.now(UTC)
    async with core.rt.sessionmaker() as session, session.begin():
        session.add(Membership(org_id=org, user_id=viewer.user_id, role="viewer", created_at=now))
        session.add(
            WebhookSubscription(
                id=new_id("wh"),
                product="kadr",
                org_id=org,
                events=["core.application.created"],
                url="https://hooks.example.com/private-route?token=do-not-render",
                secret_sealed="test",
            )
        )
        rows = []
        for label, provider in [
            ("Interview updates", "telegram"),
            ("Offer reviews", "bale"),
            ("New roles", "slack"),
        ]:
            row = Connection(
                id=new_id("conn"),
                org_id=org,
                kind=connectors.CHANNEL_KIND,
                provider=provider,
                display_name=label,
                status="active",
                config={"chat_id": "private-handle", "bot_username": "localbot"},
                verified_at=now - timedelta(days=1),
                created_by=owner.user_id,
            )
            session.add(row)
            rows.append(row)
    for row, code in zip(rows, ("bot_not_admin", "invalid_token", "provider_error"), strict=True):
        failure = MessengerError(
            "private provider response", code=code, permanent=code != "provider_error"
        )
        await connectors.mark_broken(core.rt, row, failure, "kadr")
    return owner, viewer, org, rows


async def test_no_setup_or_provider_details_for_an_ordinary_member(core: Core) -> None:
    owner, viewer, org, rows = await _team(core)
    path = f"/orgs/{org}/integrations"
    page = await owner.browser.get(path + "?lang=en")
    assert page.status_code == 200
    assert "do-not-render" not in page.text
    assert "private provider response" not in page.text
    assert "hooks.example.com" in page.text
    for reason in ("permission", "credentials", "outage", "agreement"):
        assert f'data-connection-state="{reason}"' in page.text
    assert page.text.count("Last successful check") >= 3
    assert "bot_token" in page.text
    member = await viewer.browser.get(path + "?lang=en")
    assert member.status_code == 200
    assert "Request help from a workspace admin" in member.text
    for hidden in (
        "bot_token",
        "/settings/bots",
        "hooks.example.com",
        "private-handle",
        "private provider response",
        "/health/test",
        "do-not-render",
    ):
        assert hidden not in member.text
    response = await viewer.browser.post(
        path,
        data={
            "csrf": _csrf(member.text),
            "channel": "test",
            "bot_token": "not-a-key",
            "provider": "telegram",
        },
    )
    assert response.status_code == 403
    assert "bot_token" not in response.text
    assert "private-handle" not in response.text
    async with core.rt.sessionmaker() as session:
        outage = await session.get_one(Connection, rows[-1].id)
        assert outage.status == "active"  # a transient error should never disable it
        assert outage.verified_at == rows[-1].verified_at
        assert "private provider response" not in (outage.last_error or "")


@pytest.mark.browser
@pytest.mark.skipif(not os.getenv("CORE_TEST_CHROMIUM"), reason="Enable isolated Chromium")
@pytest.mark.parametrize(("lang", "width"), [("en", 1440), ("fa", 375)])
async def test_connection_guidance_on_screen(core: Core, lang: str, width: int) -> None:
    owner, _, org, _ = await _team(core)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        context = await browser.new_context(
            viewport={"width": width, "height": 920}, base_url=core.base_url
        )
        await context.add_cookies(
            [
                {"name": k, "value": v, "url": core.base_url}
                for k, v in owner.browser.cookies.items()
            ]
        )
        page = await context.new_page()
        page.set_default_timeout(5000)
        await page.goto(f"/orgs/{org}/integrations?lang={lang}#channels")
        await page.evaluate("document.fonts.ready")
        area = page.locator("#channels")
        await expect(area.locator("[data-connection-state]")).to_have_count(4)
        assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
        assert await area.evaluate("(a) => a.scrollWidth <= a.clientWidth + 1")
        output = os.getenv("CAPTURE_WORKSPACE")
        if output:
            await area.screenshot(
                path=Path(output) / f"core-connection-recovery-{lang}.png", animations="disabled"
            )
        await area.locator('[data-connection-state="permission"] a').first.click()
        await expect(page.locator("#channel-setup")).to_be_in_viewport()
        await browser.close()
