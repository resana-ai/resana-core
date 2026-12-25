"""Reconcile product-reported mission costs in a private workspace."""

import asyncio
import os
import secrets
from pathlib import Path

import httpx
import pytest
from harness import Core, accept_invitation, new_org, service, sign_up
from playwright.async_api import async_playwright, expect

pytestmark = pytest.mark.integration
API = "/platform/v1"


async def test_mission_debits_link_the_exact_approval_and_budget(
    core: Core, tmp_path: Path
) -> None:
    manager = await sign_up(core, "Manager")
    tenant = await new_org(core, manager, "Hiring desk")
    viewer = await sign_up(core, "Viewer")
    sent = await core.http.post(
        f"{API}/orgs/{tenant}/invitations",
        json={"email": viewer.email, "role": "viewer"},
        headers=manager.auth(tenant),
    )
    assert sent.status_code == 201
    await accept_invitation(core, viewer)
    agent = await service(core, "ahanroba-api", tenant)

    async def create(ref: str) -> tuple[str, str]:
        started = await core.http.post(
            f"{API}/agents/runs",
            json={
                "kind": "sourcing_mission",
                "product": "ahanroba",
                "subject_ref": ref,
                "requested_by": manager.user_id,
                "title": "Data engineering",
                "budget": {"max_ai_cost": 2_000_000},
            },
            headers={**agent, "Idempotency-Key": f"run:{ref}"},
        )
        assert started.status_code == 201
        card = await core.http.post(
            f"{API}/approvals",
            json={
                "product": "ahanroba",
                "kind": "mission_brief",
                "action_class": "write",
                "subject_ref": ref,
                "title": "Data engineering",
                "summary": "Confidential screening instructions",
                "approver_ids": [manager.user_id],
                "requested_by": "ahanroba-agent",
                "payload": {"queries": ["internal request"]},
            },
            headers={**agent, "Idempotency-Key": f"brief:{ref}"},
        )
        assert card.status_code == 201
        return started.json()["run_id"], card.json()["id"]

    mission = f"msn_{secrets.token_hex(5)}"
    run, approval = await create(mission)
    _, wrong = await create(f"msn_{secrets.token_hex(5)}")
    base = {
        "action": "ai.mission_assessment",
        "run_ref": run,
        "subject_ref": mission,
        "approval_id": approval,
    }
    cost = {
        "kind": "mission_settlement",
        "currency": "IRR",
        "receipt": "line-21",
        "amount": 125_900,
        "refund": 4_500,
    }

    async def post(**changes: object) -> httpx.Response:
        return await core.http.post(
            f"{API}/agents/ledger",
            json={"entries": [{**base, "cost": cost, **changes}]},
            headers=agent,
        )

    for value in (wrong, approval):
        assert (await post(approval_id=value)).status_code == 422
    decision = await core.http.post(
        f"{API}/approvals/{approval}/decision",
        json={"decision": "approve"},
        headers=manager.auth(tenant),
    )
    assert decision.json()["status"] == "approved"
    for key, bad in (
        ("currency", "USD"),
        ("refund", 125_901),
        ("refund", -1),
        ("amount", False),
        ("amount", 12.5),
        ("receipt", "https://invalid.example"),
    ):
        assert (await post(cost={**cost, key: bad})).status_code == 422
    assert (await post(subject_ref="other")).status_code == 422
    assert (await post(approval_id=wrong)).status_code == 422
    first, retry = await asyncio.gather(post(), post())
    assert first.status_code == retry.status_code == 201
    row = first.json()["items"][0]
    assert row["id"] == retry.json()["items"][0]["id"]
    assert row["cost"]["balance_after"] == 1_878_600
    assert (await post(cost={**cost, "amount": 130_000})).status_code == 409
    second = await post(cost={**cost, "receipt": "line-22", "amount": 15_870, "refund": 0})
    assert second.json()["items"][0]["cost"]["balance_after"] == 1_862_730
    assert (await post()).json()["items"][0] == row
    path = f"/orgs/{tenant}/billing/operations"
    link = path + "/" + row["id"]
    assert (await viewer.browser.get(path)).status_code == 404
    assert (await viewer.browser.get(link)).status_code == 404
    stranger = await sign_up(core, "Elsewhere")
    org = await new_org(core, stranger, "Other desk")
    assert (await stranger.browser.get(link.replace(tenant, org))).status_code == 404
    details = await manager.browser.get(link)
    assert details.status_code == 200
    for expected in (run, approval, mission, "IRR", "125,900", "4,500", "121,400", "1,878,600"):
        assert expected in details.text
    for excluded in ("internal request", "Confidential screening instructions", "1,862,730", wrong):
        assert excluded not in details.text
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        try:
            directory = Path(os.environ.get("CAPTURE_WORKSPACE", str(tmp_path)))
            for width, lang in ((1440, "en"), (375, "fa")):
                c = await browser.new_context(
                    base_url=core.base_url,
                    viewport={"width": width, "height": 900},
                    has_touch=True,
                    reduced_motion="reduce",
                )
                await c.add_cookies(
                    [
                        {"name": k, "value": v, "url": core.base_url}
                        for k, v in manager.browser.cookies.items()
                    ]
                )
                page = await c.new_page()
                page.set_default_timeout(8000)
                await page.goto(f"/orgs/{tenant}/billing?lang={lang}&product=ahanroba")
                await page.locator(f'a[href="{path}"]').tap()
                await expect(page.locator("[data-settlement]")).to_have_count(2)
                entry = page.locator(f'a[href="{link}"]')
                if lang == "fa":
                    await entry.tap()
                else:
                    await entry.focus()
                    await page.keyboard.press("Enter")
                await page.wait_for_url(link)
                await page.evaluate("document.fonts.ready")
                for section in ("#operation", "#decision"):
                    await expect(page.locator(section)).to_be_visible()
                assert await page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                await page.screenshot(path=directory / f"core-charge-{lang}.png", full_page=True)
                await c.close()
        finally:
            await browser.close()

    # Two overlapping batches use the same mission locks, even if the producer reversed them.
    next_mission = f"msn_{secrets.token_hex(5)}"
    next_run, _ = await create(next_mission)
    planner = {
        "action": "ai.mission_planner",
        "run_ref": next_run,
        "subject_ref": next_mission,
        "cost": {**cost, "receipt": "planner", "amount": 3000, "refund": 0},
    }
    previous = {**base, "cost": cost}
    forward, backward = await asyncio.gather(
        *(
            core.http.post(f"{API}/agents/ledger", json={"entries": batch}, headers=agent)
            for batch in ([previous, planner], [planner, previous])
        )
    )
    assert forward.status_code == backward.status_code == 201
    entries = forward.json()["items"]
    assert entries == backward.json()["items"][::-1]
    assert entries[0] == row
    assert entries[1]["cost"]["balance_after"] == 1_997_000
