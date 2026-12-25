"""The support text from a disputed invitation contains only operational facts."""

import os
import secrets
from datetime import UTC, datetime
from pathlib import Path

import pytest
from harness import Core, new_org, sign_up
from playwright.async_api import async_playwright, expect
from sqlalchemy import select

from resana_core.models import AuditEvent, Message

pytestmark = pytest.mark.integration


async def test_private_support_receipt_from_audit(core: Core, tmp_path: Path) -> None:
    owner = await sign_up(core, "Team manager")
    other = await sign_up(core, "Other manager")
    tenant = await new_org(core, owner, "Support desk")
    org2 = await new_org(core, other, "Other workspace")
    target = f"private-{secrets.token_hex(5)}@resana.test"

    async def invite(email: str, name: str) -> str:
        response = await core.http.post(
            f"/platform/v1/orgs/{tenant}/invitations",
            json={"email": email, "name": name, "role": "viewer"},
            headers=owner.auth(tenant),
        )
        assert response.status_code == 201
        return str(response.json()["invitation_id"])

    adjacent = await invite(f"another-{secrets.token_hex(4)}@resana.test", "Other invitation")
    await core.deliver_mail()
    ref = await invite(target, "Lila Sensitive")
    async with core.mailpit.refusing(451):
        await core.deliver_mail()
    async with core.rt.sessionmaker() as session, session.begin():
        event = (
            await session.scalars(
                select(AuditEvent).where(
                    AuditEvent.subject == ref,
                    AuditEvent.action == "member.invited",
                )
            )
        ).one()
        event_id = event.id
        message = (await session.scalars(select(Message).where(Message.ref == ref))).one()
        assert message.status == "retrying"
        message_id = message.id
        token = message.reply_token
        message.next_attempt_at = datetime.now(UTC)
        message.error = "Internal information: " + target
    audit = f"/orgs/{tenant}/audit"
    route = f"{audit}/{event_id}/delivery"
    assert route in (await owner.browser.get(audit)).text
    waiting = await owner.browser.get(route)
    assert waiting.status_code == 200
    assert "retrying" in waiting.text
    assert target not in waiting.text
    await core.deliver_mail()
    assert len(await core.mailpit.texts_to(target)) == 1
    assert (await other.browser.get(route)).status_code == 404
    assert (await other.browser.get(f"/orgs/{org2}/audit/{event_id}/delivery")).status_code == 404
    for value in (0, -1, 2**76):
        assert (await owner.browser.get(f"{audit}/{value}/delivery")).status_code == 404
    private = (
        target,
        "Lila Sensitive",
        "Internal information",
        owner.email,
        token,
        adjacent,
        "Other invitation",
        "/invitations/",
        "http://",
        "https://",
        "@",
        owner.user_id,
    )
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        try:
            directory = Path(os.environ.get("CAPTURE_WORKSPACE", str(tmp_path)))
            for width, lang in ((1440, "en"), (375, "fa")):
                context = await browser.new_context(
                    base_url=core.base_url,
                    viewport={"width": width, "height": 920},
                    has_touch=True,
                    permissions=["clipboard-read", "clipboard-write"],
                    reduced_motion="reduce",
                )
                await context.add_cookies(
                    [
                        {"name": k, "value": v, "url": core.base_url}
                        for k, v in owner.browser.cookies.items()
                    ]
                )
                page = await context.new_page()
                page.set_default_timeout(7000)
                await page.goto(f"{audit}?lang={lang}&q={ref}")
                link = page.locator(f'a[href="{route}"]')
                await expect(link).to_have_count(1)
                if lang == "en":
                    await link.focus()
                    await page.keyboard.press("Enter")
                else:
                    await link.tap()
                await page.wait_for_url(route)
                box = page.locator("#support-summary")
                await expect(box).to_be_visible()
                summary = await box.input_value()
                for expected in (
                    ref,
                    message_id,
                    f"event={event_id}",
                    "product=core",
                    "member.invited",
                    "attempt=1",
                    "retrying",
                    "attempt=2",
                    "smtp_accepted",
                    "Z",
                ):
                    assert expected in summary
                assert all(item not in summary for item in private)
                assert summary.index("attempt=1") < summary.index("attempt=2")
                assert summary.count("attempt=") == 2
                await expect(page.locator("[data-delivery-step]")).to_have_count(2)
                button = page.locator('[data-copy="support-summary"]')
                await expect(button).to_be_visible()
                await page.evaluate("document.fonts.ready")
                assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                height = await button.evaluate("el=>el.getBoundingClientRect().height")
                assert height >= 44, (lang, height)
                await page.screenshot(
                    path=directory / f"core-invitation-{lang}.png", full_page=True
                )
                await button.tap()
                await expect(button).to_have_attribute("data-busy", "1")
                assert await page.evaluate("navigator.clipboard.readText()") == summary
                await context.close()
        finally:
            await browser.close()


async def test_cancelled_invitation_is_not_retried(core: Core) -> None:
    owner = await sign_up(core, "Manager")
    tenant = await new_org(core, owner, "Ops")
    address = f"revoked-{secrets.token_hex(6)}@resana.test"
    path = f"/platform/v1/orgs/{tenant}/invitations"
    headers = owner.auth(tenant)
    invited = await core.http.post(path, json={"email": address}, headers=headers)
    ref = invited.json()["invitation_id"]
    async with core.mailpit.refusing(451):
        await core.deliver_mail()
    assert (await core.http.delete(path + "/" + ref, headers=headers)).status_code == 204
    async with core.rt.sessionmaker() as session, session.begin():
        message = (await session.scalars(select(Message).where(Message.ref == ref))).one()
        assert message.status == "retrying"
        message.next_attempt_at = datetime.now(UTC)
    await core.deliver_mail()
    assert not await core.mailpit.texts_to(address)
    async with core.rt.sessionmaker() as session:
        message = (await session.scalars(select(Message).where(Message.ref == ref))).one()
        assert message.status == "suppressed"
        assert message.failure_reason == "invitation_closed"
        assert message.attempts == len(message.delivery_attempts) == 1


async def test_invitation_receipt_requires_manager_and_correct_subject(core: Core) -> None:
    from harness import accept_invitation

    manager = await sign_up(core, "People manager")
    tenant = await new_org(core, manager, "Private workspace")
    member = await sign_up(core, "Reviewer")
    path = f"/platform/v1/orgs/{tenant}/invitations"
    invite = await core.http.post(
        path, json={"email": member.email, "role": "viewer"}, headers=manager.auth(tenant)
    )
    ref = invite.json()["invitation_id"]
    await accept_invitation(core, member)
    async with core.rt.sessionmaker() as session:
        event_id = await session.scalar(select(AuditEvent.id).where(AuditEvent.subject == ref))
        other_event = await session.scalar(
            select(AuditEvent.id).where(
                AuditEvent.org_id == tenant, AuditEvent.action == "member.joined"
            )
        )
    assert other_event
    trace = f"/orgs/{tenant}/audit/{event_id}/delivery"
    assert (await manager.browser.get(trace)).status_code == 200
    assert (await member.browser.get(trace)).status_code == 404
    other = f"/orgs/{tenant}/audit/{other_event}/delivery"
    assert (await manager.browser.get(other)).status_code == 404
    address = f"rejected-{secrets.token_hex(6)}@resana.test"
    second = await core.http.post(path, json={"email": address}, headers=manager.auth(tenant))
    ref = second.json()["invitation_id"]
    async with core.mailpit.refusing(550):
        await core.deliver_mail()
    async with core.rt.sessionmaker() as session, session.begin():
        event_id = await session.scalar(select(AuditEvent.id).where(AuditEvent.subject == ref))
        post = (await session.scalars(select(Message).where(Message.ref == ref))).one()
        assert post.attempts == 1
        assert post.status == "failed"
        assert post.next_attempt_at is None
        # Older deployments had the counter, but no per-attempt timestamps.
        post.delivery_attempts = []
    legacy = await manager.browser.get(f"/orgs/{tenant}/audit/{event_id}/delivery?lang=en")
    assert "status=failed attempts=1" in legacy.text
    assert "earlier attempts were not recorded" in legacy.text
    assert address not in legacy.text
    assert "attempt=1 result=failed" not in legacy.text
