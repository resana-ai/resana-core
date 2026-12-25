"""An interview is one thread. An unrelated invitation to the same person remains independent."""

import asyncio
import os
import secrets
from pathlib import Path

import pytest
from harness import Core, _csrf, new_org, service, sign_up
from playwright.async_api import async_playwright, expect
from sqlalchemy import select

from resana_core.models import Notification

pytestmark = pytest.mark.integration
API = "/platform/v1/notifications"
INBOX = "/account/notifications"


async def test_interview_thread_order_links_and_read_boundary(core: Core, tmp_path: Path) -> None:
    person = await sign_up(
        core, "Sara Moradi", email=f"workforce.review.{secrets.token_hex(7)}@resana.test"
    )
    tenant = await new_org(core, person, "Staffing team")
    kadr = await service(core, "kadr", tenant)
    titles = [
        "Interview scheduled for Sunday",
        "Interview moved to Wednesday",
        "Interview cancelled",
    ]
    kinds = ["applicant_interview", "applicant_interview_moved", "applicant_interview_cancelled"]

    async def publish(ref: str, revision: int, title: str) -> None:
        note = {
            "user_ids": [person.user_id],
            "kind": kinds[revision - 1],
            "title": title,
            "body": "Operations coordinator",
            "link": "/scheduled/" + ref + "?v=" + str(revision),
            "interview": {"id": ref, "version": revision},
        }
        response = await core.http.post(
            API, json=note, headers={**kadr, "Idempotency-Key": secrets.token_hex(16)}
        )
        assert response.status_code == 202, response.text

    await publish("int_weekend", 1, titles[0])
    first = (await core.http.get(API, headers=person.auth(tenant))).json()["items"]
    original = next(x["id"] for x in first if x["title"] == titles[0])
    await publish("int_midweek", 1, "Second interview")
    await publish("int_weekend", 2, titles[1])
    await publish("int_weekend", 3, titles[2])
    inbox = (await core.http.get(API, headers=person.auth(tenant))).json()
    shown = [n for n in inbox["items"] if n["kind"] in kinds]
    assert [n["title"] for n in shown] == [titles[2], "Second interview"]
    current, other = shown
    assert current["link"] is None
    assert other["link"] == "/scheduled/int_midweek?v=1"
    assert [item["title"] for item in current["history"]] == [titles[1], titles[0]]
    assert "/scheduled/int_weekend" not in str(inbox)
    blank = await core.http.post(API + "/read", json={"ids": []}, headers=person.auth(tenant))
    assert blank.status_code == 204
    stale = await person.browser.get(f"{INBOX}/{original}/open")
    assert stale.headers["location"] == INBOX
    other_person = await sign_up(core, "Second person")
    assert (await other_person.browser.get(f"{INBOX}/{original}/open")).status_code == 404
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        try:
            directory = Path(os.environ.get("CAPTURE_WORKSPACE", str(tmp_path)))
            for width, lang in ((1440, "en"), (375, "fa")):
                context = await browser.new_context(
                    base_url=core.base_url,
                    viewport={"width": width, "height": 880},
                    has_touch=True,
                    reduced_motion="reduce",
                )
                await context.add_cookies(
                    [
                        {"name": k, "value": v, "url": core.base_url}
                        for k, v in person.browser.cookies.items()
                    ]
                )
                page = await context.new_page()
                page.set_default_timeout(6500)
                await page.goto(INBOX + "?unread=1&lang=" + lang)
                thread = page.locator("article").filter(has_text=titles[2]).first
                await expect(thread).to_be_visible()
                await expect(thread.locator("a")).to_have_count(0)
                history = thread.locator("[data-thread] summary")
                if width == 375:
                    await history.tap()
                else:
                    await history.focus()
                    await page.keyboard.press("Enter")
                await expect(thread.locator("[data-thread] li bdi")).to_have_text(titles[1::-1])
                await page.evaluate("document.fonts.ready")
                assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                if width == 1440:
                    assert await page.locator(".shell .side").evaluate(
                        "el => el.scrollWidth <= el.clientWidth"
                    )
                    assert await page.locator(".org-card .one-line").evaluate(
                        "el => el.scrollWidth > el.clientWidth && getComputedStyle(el).textOverflow === 'ellipsis'"
                    )
                assert await thread.locator("button[name=target]").evaluate(
                    "el => el.offsetHeight >= 44"
                )
                await page.evaluate("scrollTo({top:0,behavior:'instant'})")
                await page.screenshot(path=directory / f"core-thread-{lang}.png", full_page=True)
                await page.locator('section[aria-labelledby="inbox-title"]').screenshot(
                    path=directory / f"core-conversation-{lang}.png", animations="disabled"
                )
                if width == 375:
                    await thread.locator("button[name=target]").tap()
                    await expect(page.get_by_text(titles[2], exact=True)).to_have_count(0)
                    await expect(page.get_by_text("Second interview", exact=True)).to_be_visible()
                await context.close()
        finally:
            await browser.close()
    async with core.rt.sessionmaker() as session:
        rows = (
            await session.scalars(
                select(Notification).where(
                    Notification.user_id == person.user_id, Notification.kind.in_(kinds)
                )
            )
        ).all()
        assert len(rows) == 4
        assert [n.id for n in rows if n.read_at is None] == [other["id"]]
        assert not any(n.link for n in rows if n.id != other["id"])

    # Old receipts from a delayed queue cannot put a join link back. Duplicates stay singular.
    await asyncio.gather(
        publish("int_late", 3, titles[2]),
        publish("int_late", 2, titles[1]),
        publish("int_late", 1, titles[0]),
    )
    await publish("int_late", 2, titles[1])
    later = (await core.http.get(API, headers=person.auth(tenant))).json()
    latest = next(
        row for row in later["items"] if row["title"] == titles[2] and row["id"] != current["id"]
    )
    assert latest["link"] is None
    assert [item["title"] for item in latest["history"]] == [titles[1], titles[0]]
    org2 = await new_org(core, person, "Other team")
    kadr = await service(core, "kadr", org2)
    await publish("int_weekend", 1, "Other organization's booking")
    other_org = (await core.http.get(API, headers=person.auth(org2))).json()
    assert any(x["title"] == "Other organization's booking" for x in other_org["items"])
    assert titles[2] not in str(other_org)
    # A stale tab marking an earlier receipt must not acknowledge a newer change.
    kadr = await service(core, "kadr", tenant)
    await publish("int_midweek", 2, "New date for interview two")
    csrf = _csrf((await person.browser.get(INBOX)).text)
    ack = await person.browser.post(INBOX + "/read", data={"csrf": csrf, "target": other["id"]})
    assert ack.status_code == 303
    latest_page = (await person.browser.get(INBOX + "?unread=1")).text
    assert "New date for interview two" in latest_page
    assert "Other organization" in latest_page


async def test_kadr_private_actions_use_the_candidate_origin(
    core: Core, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Kadr's public applicant app runs separately from its recruiter dashboard."""
    person = await sign_up(core, "Applicant")
    tenant = await new_org(core, person, "Hiring")
    kadr = await service(core, "kadr", tenant)
    url = "https://careers.example.test"
    token = secrets.token_urlsafe(24)
    private = f"{url}/fa/p/{token}/schedule"
    monkeypatch.setattr(core.rt.settings, "kadr_careers_url", url + "/")
    response = await core.http.post(
        API,
        json={
            "user_ids": [person.user_id],
            "kind": "applicant_interview",
            "title": "Second interview",
            "link": private,
            "interview": {"id": "int_careers", "version": 1},
        },
        headers={**kadr, "Idempotency-Key": secrets.token_hex(16)},
    )
    assert response.status_code == 202, response.text
    rows = (await core.http.get(API, headers=person.auth(tenant))).json()["items"]
    first = next(x["id"] for x in rows if x["title"] == "Second interview")
    open_url = f"{INBOX}/{first}/open"
    html = (await person.browser.get(INBOX)).text
    assert token not in html
    assert open_url in html
    opened = await person.browser.get(open_url)
    assert opened.headers["location"] == private
    assert opened.headers["cache-control"] == "no-store"
    assert opened.headers["referrer-policy"] == "no-referrer"
    other = await sign_up(core, "Other person")
    assert (await other.browser.get(open_url)).status_code == 404
    monkeypatch.setattr(core.rt.settings, "kadr_careers_url", "")
    assert (await person.browser.get(open_url)).headers["location"] == INBOX


async def test_separate_careers_origin_is_not_a_general_redirect(
    core: Core, monkeypatch: pytest.MonkeyPatch
) -> None:
    from resana_core.services import person_chats

    base = "https://careers.example.test"
    token = "Ab_9" * 8
    booking = f"{base}/p/{token}"
    monkeypatch.setattr(core.rt.settings, "kadr_careers_url", base)
    assert await person_chats.onward(core.rt, booking) is None

    async def target(
        link: str, kind: str = "applicant_interview", product: str = "kadr"
    ) -> str | None:
        notice = Notification(product=product, kind=kind, link=link)
        return await person_chats.notice_target(core.rt, notice)

    assert await target(booking) == booking
    assert await target(booking, "applicant_interview_moved") == booking
    assert await target(booking + "/schedule", "applicant_interview_pending")
    assert await target(booking + "/offer", "applicant_offer")
    assert await target(booking, product="pazira") is None
    assert await target(booking, "applicant_interview_cancelled") is None
    assert await target(booking, "applicant_interview_pending") is None
    for bad in (
        base + ".example.org/p/" + token,
        booking[:-1],
        booking + "/offer",
        booking + "?next=/somewhere",
        booking + "#fragment",
        booking + "/../admin",
        booking + "/%2e%2e",
        booking + "/schedule/",
        base + "/account",
    ):
        assert await target(bad) is None
    for bad_origin in ("http://example.test", "https://[", "https://x@test", base + "/any"):
        monkeypatch.setattr(core.rt.settings, "kadr_careers_url", bad_origin)
        assert await target(f"{bad_origin}/p/{token}") is None
    local = "http://localhost:27193"
    monkeypatch.setattr(core.rt.settings, "kadr_careers_url", local)
    assert await target(f"{local}/p/{token}")
    monkeypatch.setattr(core.rt.settings, "env", "production")
    assert await target(f"{local}/p/{token}") is None
