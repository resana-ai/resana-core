"""Verified billing receipts, retries and boundaries on real PostgreSQL."""

import asyncio
import os
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from harness import Core, _csrf, new_org, sign_up
from playwright.async_api import async_playwright
from sqlalchemy import select
from stack import Stack

from resana_core.kit.ids import new_id
from resana_core.models import Membership, Payment, Subscription
from resana_core.providers.payments import Zarinpal
from resana_core.services import billing


async def test_history_and_verified_receipt_scope(core: Core, stack: Stack) -> None:
    owner = await sign_up(core, "Finance director")
    org = await new_org(core, owner, f"Finance {secrets.token_hex(4)}")
    path = f"/orgs/{org}/billing"
    other = await sign_up(core, "Finance viewer")
    now = datetime.now(UTC)
    async with core.rt.sessionmaker() as session, session.begin():
        session.add(Membership(org_id=org, user_id=other.user_id, role="viewer", created_at=now))
        for n in range(24):
            p = Payment(
                id=new_id("pay"),
                org_id=org,
                product="kadr" if n != 22 else "tik",
                period="month",
                item="assessment",
                amount_irr=100000,
                gateway="zarinpal",
                status="paid" if n < 23 else "pending",
                reference_id=f"receipt-{n:02}",
                verified_at=now if n < 23 else None,
                created_at=now - timedelta(hours=24 - n),
                created_by=owner.user_id,
            )
            if n == 0:
                first = p.id
            if n == 22:
                different = p.id
            session.add(p)
        waiting = p.id

    async def page(**params: str) -> str:
        got = await owner.browser.get(path, params={"product": "kadr", "lang": "en", **params})
        assert got.status_code == 200
        return got.text

    shown = await page(paid="1")
    assert "Payment verified" not in shown
    assert "Payment verified" not in await page(receipt=different)
    assert "Payment verified" not in await page(receipt=waiting)
    assert "Payment verified" in await page(receipt=first)
    assert "receipt-22" not in shown
    assert "receipt-00" not in shown
    paid = await page(state="paid", page="2")
    assert "receipt-00" in paid
    assert "receipt-23" not in paid
    assert 'rel="prev"' in paid
    pending = await page(state="pending")
    assert "receipt-23" in pending
    assert "receipt-00" not in pending
    assert 'rel="next"' not in pending
    assert "72 hours" not in await page(failed="1")
    assert "Online payment is not enabled" in await page(failed="payments_unavailable")
    blocked = await other.browser.get(
        path, params={"receipt": first, "lang": "en", "product": "kadr"}
    )
    assert 'id="payments"' not in blocked.text
    assert "Payment verified" not in blocked.text
    assert "receipt-23" not in blocked.text
    assert _csrf(shown)
    if os.getenv("CORE_TEST_CHROMIUM"):
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(args=["--no-sandbox"])
            for lang, width in (("fa", 390), ("en", 1440)):
                context = await browser.new_context(viewport={"width": width, "height": 930})
                await context.add_cookies(
                    [
                        {"name": k, "value": v, "url": core.base_url}
                        for k, v in owner.browser.cookies.items()
                    ]
                )
                tab = await context.new_page()
                await tab.goto(core.base_url + path + "?lang=" + lang + "&product=kadr#payments")
                await tab.locator('#payments a[href*="state=paid"]').click()
                await tab.locator('#payments [rel="next"]').click()
                await tab.locator("#payments td").filter(has_text="receipt-00").wait_for()
                await tab.evaluate("document.fonts.ready")
                assert await tab.evaluate("document.documentElement.scrollWidth <= innerWidth+1")
                assert await tab.locator("#payments .table-wrap").evaluate(
                    "el => el.scrollWidth <= el.clientWidth+1"
                )
                if folder := os.getenv("CAPTURE_RECEIPTS"):
                    await tab.locator("#payments").screenshot(
                        path=Path(folder) / f"receipts-{lang}.png"
                    )
                await tab.locator('#payments a[href*="state=pending"]').click()
                assert await tab.locator("#payments tbody tr").count() == 1
                await context.close()
            await browser.close()


async def test_verification_outage_and_concurrent_renewals(
    core: Core, stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    account = await sign_up(core, "Account owner")
    org = await new_org(core, account, f"Billing {secrets.token_hex(4)}")
    now = datetime.now(UTC)
    receipts = []
    async with core.rt.sessionmaker() as session, session.begin():
        for _ in range(2):
            p = Payment(
                id=new_id("pay"),
                org_id=org,
                product="kadr",
                plan_id="kadr-team",
                period="month",
                amount_irr=100000,
                gateway="zarinpal",
                status="pending",
                authority=secrets.token_hex(14),
                created_by=account.user_id,
            )
            session.add(p)
            receipts.append(p)
    p = receipts[0]
    callback = f"/billing/callback/{p.id}?Authority={p.authority}&Status=OK&lang=en"
    outage = await account.browser.get(callback)
    assert outage.status_code == 503
    assert "Payment verification is pending" in outage.text
    async with core.rt.sessionmaker() as session:
        assert (await session.get_one(Payment, p.id)).status == "pending"

    gate = asyncio.Barrier(2)

    async def response(request: httpx.Request) -> httpx.Response:
        await gate.wait()
        return httpx.Response(200, json={"data": {"code": 100, "ref_id": secrets.token_hex(10)}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(response)) as client:
        monkeypatch.setattr(core.rt, "payments", Zarinpal(client, "trial", sandbox=True))

        async def verify(p: Payment) -> None:
            async with core.rt.sessionmaker() as session, session.begin():
                # Both workers may already have read the old term before verification.
                keep = await session.get(Subscription, (org, "kadr"))
                result = await billing.finish_checkout(
                    session, core.rt, payment_id=p.id, authority=p.authority or "", status="OK"
                )
                assert result.status == "paid"
                assert keep is None or keep.plan_id == "kadr-team"

        async with asyncio.timeout(20):
            await asyncio.gather(*(verify(item) for item in receipts))
        again = await account.browser.get(callback)
        assert again.status_code == 303
        assert f"product=kadr&receipt={p.id}#payments" in again.headers["location"]
    async with core.rt.sessionmaker() as session:
        sub = await session.scalar(
            select(Subscription).where(Subscription.org_id == org, Subscription.product == "kadr")
        )
        assert sub is not None
        assert sub.current_period_end is not None
        assert sub.current_period_end >= now + timedelta(days=60)
