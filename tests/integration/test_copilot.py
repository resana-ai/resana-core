"""The Copilot page in a real Chrome, driven by Playwright.

A person signs up through the web forms with the code Core mails them, creates an organization
and opens /copilot. The page signs in through Core's own OIDC (authorization code with PKCE, as
the first-party public client ``resana-copilot``), then starts the test product's ``send_offer``
playbook. A real ``resana-core agents`` process runs it against the test product's MCP server.
The approval card appears in the page; the person raises the salary and approves; the run
finishes and the test product holds the offer as the person approved it. The same page is then
read in Persian, right to left, from the link an approval notification carries.
"""

import asyncio
import contextlib
import os
import re
import secrets
import shutil
import sys
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from harness import Core, free_port
from harness import authorize as authorize_code
from playwright.async_api import Browser, ConsoleMessage, Page, Route, async_playwright, expect
from sqlalchemy import select

from resana_core.mcp.gateway import Principal
from resana_core.models import AgentRun, Approval, Invitation, Membership, OAuthConsent, User
from resana_core.services import orgs

pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(
        not os.getenv("CORE_TEST_CHROMIUM")
        and shutil.which("google-chrome") is None
        and shutil.which("google-chrome-stable") is None,
        reason="no Chrome on this machine for Playwright to drive",
    ),
]

AGENT = "testprod.offer_bot"


@pytest.fixture
async def browser() -> AsyncIterator[Browser]:
    async with async_playwright() as playwright:
        chrome = await playwright.chromium.launch(
            channel=None if os.getenv("CORE_TEST_CHROMIUM") else "chrome", headless=True
        )
        try:
            yield chrome
        finally:
            await chrome.close()


@pytest.fixture
async def agents(core_env: dict[str, str], tmp_path: Path) -> AsyncIterator[None]:
    """A real ``resana-core agents`` process on the test Core's database."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("CORE_")}
    env.pop("OPENROUTER_API_KEY", None)  # a playbook of fixed steps never calls a model
    env.update(core_env)
    env.update({"CORE_AGENTS_POLL_SECONDS": "0.3", "CORE_AGENTS_SHUTDOWN_SECONDS": "2"})
    port = free_port()
    log = tmp_path / "agents.log"
    with log.open("wb") as out:
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "resana_core",
            "agents",
            "--port",
            str(port),
            "--concurrency",
            "2",
            env=env,
            stdout=out,
            stderr=out,
        )
    try:
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}") as http:
            for _ in range(300):
                with contextlib.suppress(httpx.HTTPError):
                    if (await http.get("/readyz")).status_code == 200:
                        break
                if process.returncode is not None:
                    break
                await asyncio.sleep(0.1)
            else:
                raise AssertionError("the agents process did not get ready")
        if process.returncode is not None:
            output = await asyncio.to_thread(log.read_text)
            raise AssertionError(f"the agents process exited: {output[-2000:]}")
        yield
    finally:
        if process.returncode is None:
            process.terminate()
            try:
                await asyncio.wait_for(process.wait(), 15)
            except TimeoutError:
                process.kill()


async def _sign_up(core: Core, page: Page, name: str, email: str) -> None:
    """The sign-up form, the mailed code typed into its boxes, then the new-organization form."""
    await page.goto(f"{core.base_url}/signup?lang=en")
    await page.fill("#name", name)
    await page.fill("#email", email)
    await page.fill("#password", secrets.token_urlsafe(18) + "Aa1!")
    await page.check("input[name=accept]")
    await page.click("button[type=submit]")
    await expect(page.locator(".code-inputs input").first).to_be_visible()
    await core.deliver_mail()
    code = await core.mailpit.code_for(email)
    await page.locator(".code-inputs input").first.focus()
    await page.keyboard.type(code)  # the sixth digit submits the form
    await page.wait_for_url("**/orgs/new**")
    await page.fill("#name", f"{name} Co")
    await page.fill("#name_en", f"{name} Co")
    await page.click("button[type=submit]")
    await page.wait_for_url("**/orgs/org_*")


async def _person(core: Core, email: str) -> tuple[str, str]:
    async with core.rt.sessionmaker() as session:
        user = await session.scalar(select(User).where(User.email == email))
        assert user is not None
        org_id = await session.scalar(
            select(Membership.org_id).where(Membership.user_id == user.id)
        )
    assert org_id is not None
    return user.id, org_id


async def _offers(core: Core, user_id: str, org_id: str) -> list[dict[str, Any]]:
    principal = Principal(user_id=user_id, org_id=org_id, agent=AGENT, client_id="kadr-web")
    outcome = await core.rt.ai.tools.call(principal, "testprod.list_offers", {})
    assert outcome.status == "ok", outcome
    return list(outcome.result["offers"])


async def test_reviewed_team_invitation_survives_a_lost_response_and_reopens_on_a_phone(
    core: Core, browser: Browser, agents: None
) -> None:
    assert core.mailpit.smtp_host in {"localhost", "127.0.0.1", "::1"}
    context = await browser.new_context(viewport={"width": 1440, "height": 920})
    page = await context.new_page()
    errors = []
    page.on("pageerror", lambda issue: errors.append(str(issue)[:90]))
    owner = f"inviter-{secrets.token_hex(5)}@resana.test"
    guest = f"team-{secrets.token_hex(5)}@resana.test"
    await _sign_up(core, page, "Training", owner)
    inviter_id, org = await _person(core, owner)
    await page.goto(f"{core.base_url}/copilot?lang=en&org={org}&playbook=invite_teammate")
    email, role = page.locator("#cp-in-email"), page.locator("#cp-in-role")
    await expect(email).to_be_visible(timeout=20000)
    await expect(role).to_have_value("")
    await email.fill(guest)
    assert not await role.evaluate("e => e.validity.valid")
    await role.select_option("recruiter")
    if captures := os.getenv("CAPTURE_INVITE"):
        await page.screenshot(path=Path(captures) / "invite-form.png", animations="disabled")
    first_run = []

    async def dropped_response(route: Route) -> None:
        if route.request.method != "POST" or first_run:
            await route.continue_()
            return
        response = await route.fetch()
        first_run.append((await response.json()).get("id"))
        await route.abort()

    await page.route("**/agents/runs", dropped_response)
    start = page.locator("#cp-start-button")
    await start.click()
    await expect(start).to_be_enabled(timeout=20000)
    assert len(first_run) == 1
    assert first_run[0]
    await start.click()
    card = page.locator(".cp-approval")
    await expect(card).to_be_visible(timeout=30000)
    assert first_run[0] in page.url
    await expect(card.locator("[data-field=email]")).to_have_value(guest)
    await expect(card.locator("[data-field=role]")).to_have_value("recruiter")
    # Hold back the preview while the reviewer changes a field. A late
    # preview must neither race another decision nor confirm the new role.
    preview_ready = asyncio.Event()
    release_preview = asyncio.Event()

    async def delayed_preview(route: Route) -> None:
        response = await route.fetch()
        preview_ready.set()
        await release_preview.wait()
        await route.fulfill(response=response)

    await page.route("**/invitation-preview", delayed_preview, times=1)
    await card.locator("[data-decision=approve]").click()
    await asyncio.wait_for(preview_ready.wait(), timeout=15)
    try:
        await expect(card.locator("[data-decision=reject]")).to_be_disabled(timeout=1500)
        await expect(card.locator("[data-decision=request_changes]")).to_be_disabled()
        await card.locator("[data-field=role]").select_option("viewer")
    finally:
        release_preview.set()
    await expect(card.locator("[data-decision=approve]")).to_be_enabled()
    await expect(card.locator(".cp-invite-preview")).to_be_hidden()
    await card.locator("[data-decision=approve]").click()
    await expect(card.locator(".cp-invite-preview")).to_contain_text("Viewer")
    await card.locator("[data-field=role]").select_option("recruiter")
    await expect(card.locator(".cp-invite-preview")).to_be_hidden()
    await card.locator("[data-decision=approve]").click()
    await expect(card.locator(".cp-invite-preview")).to_contain_text("Recruiter")
    await expect(card.locator(".cp-mail-charge")).to_contain_text("No additional Resana charge")
    subject = await card.locator(".cp-preview-subject").inner_text()
    preview = await card.locator(".cp-preview-body").text_content()
    assert preview
    assert "[invitation link]" in preview
    assert "/invitations/" not in preview
    await expect(card.locator(".cp-invite-preview")).to_contain_text(guest)
    assert await core.mailpit.texts_to(guest, wait=False) == []
    if captures:
        await page.set_viewport_size({"width": 1440, "height": 1260})
        await card.scroll_into_view_if_needed()
        await card.screenshot(path=Path(captures) / "invite-review.png", animations="disabled")
    async with page.expect_response("**/decision") as decided:
        await card.locator("[data-decision=approve]").click()
    assert (await decided.value).ok
    await page.close()
    phone = await context.new_page()
    await phone.set_viewport_size({"width": 375, "height": 835})
    await phone.goto(f"{core.base_url}/copilot?lang=fa&org={org}&run={first_run[0]}")
    await expect(phone.locator("#cp-run")).to_have_attribute(
        "data-status", "succeeded", timeout=30000
    )
    await expect(phone.locator("#cp-invite-result")).to_contain_text("دعوت‌نامه ایجاد شد")
    await expect(phone.locator("#cp-invite-result a")).to_have_attribute(
        "href", f"/orgs/{org}/members"
    )
    receipt_url = f"{core.base_url}/orgs/{org}/copilot/{first_run[0]}/invitation-status"
    state = phone.locator("#cp-invite-result .cp-mail-state")
    retry = phone.locator("#cp-invite-result button")
    await expect(state).to_contain_text("در صف ارسال")
    queued = await context.request.get(receipt_url)
    assert await queued.json() == {"state": "queued"}
    assert "no-store" in queued.headers["cache-control"]
    await phone.route("**/invitation-status", lambda route: route.abort(), times=1)
    await retry.click()
    await expect(state).to_contain_text("دوباره تلاش کنید")
    await core.deliver_mail()
    await retry.click()
    await expect(state).to_contain_text("سرور ایمیل پیام را پذیرفت")
    await retry.click()
    await expect(retry).to_be_enabled()
    assert await (await context.request.get(receipt_url)).json() == {"state": "accepted"}
    assert (
        await context.request.get(receipt_url.replace(org + "/copilot", "other/copilot"))
    ).status == 404
    anonymous = await browser.new_context()
    assert (await anonymous.request.get(receipt_url)).status == 404
    await anonymous.close()
    assert await phone.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    if captures:
        await phone.screenshot(path=Path(captures) / "invite-reopen.png", animations="disabled")
    await core.deliver_mail()
    [mail] = await core.mailpit.texts_to(guest, wait=True)
    assert mail["Subject"] == subject
    received = re.sub(r"https?://[^\s]+/invitations/[^\s]+", "[invitation link]", mail["Text"])
    assert received.replace("\r\n", "\n").strip() == preview.strip()
    async with core.rt.sessionmaker() as session:
        sent = list(await session.scalars(select(Invitation.role).where(Invitation.email == guest)))
        assert sent == ["recruiter"]
        assert (
            list(await session.scalars(select(AgentRun.id).where(AgentRun.org_id == org)))
            == first_run
        )
        membership = await session.get(Membership, (org, inviter_id))
        assert membership is not None
        membership.role = "viewer"
        await session.commit()
    assert (await context.request.get(receipt_url)).status == 404
    assert not errors
    await context.close()


async def test_switching_company_in_another_tab_stops_an_old_decision(
    core: Core, browser: Browser
) -> None:
    context = await browser.new_context(viewport={"width": 390, "height": 844})
    first = await context.new_page()
    email = f"companies.{secrets.token_hex(4)}@resana.test"
    await _sign_up(core, first, "Review Manager", email)
    user_id, org_id = await _person(core, email)
    request = f"apv_{secrets.token_hex(12)}"
    async with core.rt.sessionmaker() as session, session.begin():
        user = await session.get(User, user_id)
        assert user is not None
        other = await orgs.create_org(session, user=user, name="Second Company")
        second_org = other.id
        session.add(
            Approval(
                id=request,
                org_id=org_id,
                product="core",
                title="Approve the offer",
                payload={"role": "Designer"},
                expires_at=datetime.now(UTC) + timedelta(hours=1),
                created_at=datetime.now(UTC),
            )
        )
    await first.goto(f"{core.base_url}/copilot?approval={request}&lang=en")
    card = first.locator(f'[data-approval="{request}"]')
    await expect(card).to_be_visible()
    token = await first.evaluate(
        "JSON.parse(sessionStorage.getItem('resana.copilot.token')).access"
    )
    path = f"/platform/v1/approvals/{request}"
    auth = {"Authorization": f"Bearer {token}", "X-Resana-Org": second_org}
    wrong = await core.http.post(path + "/decision", headers=auth, json={"decision": "approve"})
    assert wrong.status_code == 404
    await expect(card.locator(".cp-approval-context")).to_contain_text("Review Manager Co")
    await expect(card.locator(".cp-approval-context")).to_contain_text("Owner")
    await card.locator("textarea").fill("Keep my review")
    second = await context.new_page()
    await second.set_viewport_size({"width": 1440, "height": 900})
    await first.evaluate(
        """localStorage.setItem('resana.copilot.views',
        JSON.stringify([{name:'Unscoped filter',filters:{mine:'true'}}]))"""
    )
    await second.goto(f"{core.base_url}/copilot?lang=fa")
    await expect(second.locator("#cp-org")).to_have_value(org_id)
    await expect(second.locator("#cp-views")).not_to_contain_text("Unscoped filter")
    await second.locator("#cp-refine summary").click()
    await second.locator("#cp-mine").check()
    await second.fill("#cp-view-name", "My current reviews")
    await second.click("#cp-save-view")
    await expect(second.locator("#cp-views")).to_contain_text("My current reviews")
    await second.select_option("#cp-org", second_org)
    await expect(second.locator("#cp-views")).not_to_contain_text("My current reviews")
    await expect(card.locator('[data-decision="approve"]')).to_be_disabled()
    await expect(card.locator('[role="alert"]')).to_contain_text("another tab")
    await expect(card.locator("textarea")).to_have_value("Keep my review")
    assert await first.evaluate("document.documentElement.scrollWidth <= innerWidth")
    shots = os.getenv("RESANA_GUIDE_SHOTS")
    if shots:
        await card.screenshot(path=Path(shots) / "company-changed-mobile.png")
    auth["X-Resana-Org"] = org_id
    assert (await core.http.get(path, headers=auth)).json()["status"] == "pending"
    await second.select_option("#cp-org", org_id)
    await expect(second.locator("#cp-views")).to_contain_text("My current reviews")
    await expect(card.locator('[data-decision="reject"]')).to_be_disabled()
    await second.goto(f"{core.base_url}/copilot?approval={request}&lang=fa")
    current = second.locator(f'[data-approval="{request}"]')
    await expect(current.locator(".cp-approval-context")).to_contain_text("مالک")
    if shots:
        await current.screenshot(path=Path(shots) / "company-review-fa.png")
    await current.locator('[data-decision="reject"]').click()
    await expect(current.locator("[data-decision]")).to_have_count(0)
    assert (await core.http.get(path, headers=auth)).json()["status"] == "rejected"
    await context.close()


async def test_waiting_queue_pages_and_opens_an_older_request(core: Core, browser: Browser) -> None:
    page = await browser.new_page(viewport={"width": 1440, "height": 900})
    email = f"waiting.{secrets.token_hex(4)}@resana.test"
    await _sign_up(core, page, "Review Manager", email)
    _, org_id = await _person(core, email)
    now = datetime.now(UTC)
    async with core.rt.sessionmaker() as session, session.begin():
        session.add_all(
            [
                Approval(
                    id=f"apv_{org_id}_{n}",
                    org_id=org_id,
                    product="core" if n % 2 == 0 else "kadr",
                    title=f"Review request {n}",
                    payload={"role": "Product designer", "team": "Growth"} if n % 2 == 0 else {},
                    expires_at=now + timedelta(hours=12),
                    created_at=now - timedelta(minutes=n),
                )
                for n in range(55)
            ]
        )
    await page.goto(f"{core.base_url}/copilot?lang=en")
    await expect(page.locator("#cp-waiting-count")).to_have_text("55")
    await page.locator("#cp-waiting").click()
    cards = page.locator("#cp-approvals [data-approval]")
    await expect(cards).to_have_count(12)
    await page.locator("#cp-waiting-more").click()
    await expect(cards).to_have_count(24)
    await expect(cards.nth(12)).to_be_focused()
    await expect(cards.last).to_contain_text("Review request 23")
    await page.select_option("#cp-waiting-product", "core")
    await expect(page.locator(".cp-waiting-tools output")).to_have_text("28 pending")
    await expect(cards).to_have_count(12)
    await expect(cards.last).to_contain_text("Review request 22")
    await page.locator("#cp-waiting-more").click()
    await expect(cards.last).to_contain_text("Review request 46")
    await expect(page.locator("#cp-waiting-count")).to_have_text("55")
    await cards.last.locator('[data-decision="reject"]').click()
    await expect(page.locator("#cp-waiting-count")).to_have_text("54")
    await expect(page.locator(".cp-waiting-tools output")).to_have_text("27 pending")
    await page.set_viewport_size({"width": 390, "height": 844})
    await page.goto(f"{core.base_url}/copilot?approval=apv_{org_id}_54&lang=fa")
    await expect(cards).to_have_count(1)
    await expect(cards.first).to_contain_text("Review request 54")
    await expect(cards.first.locator('[data-decision="approve"]')).to_be_visible()
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    await page.close()


async def test_copilot_signs_in_with_oidc_runs_a_playbook_and_takes_an_edited_approval(
    core: Core, testprod: str, agents: None, browser: Browser
) -> None:
    context = await browser.new_context(locale="en-GB")
    page = await context.new_page()
    problems: list[str] = []

    def console(message: ConsoleMessage) -> None:
        # any error fails the test, a Content-Security-Policy one (an invalid source) included
        if message.type == "error":
            problems.append(message.text)

    page.on("console", console)
    page.on("pageerror", lambda error: problems.append(str(error)))
    page.set_default_timeout(30_000)
    email = f"copilot.{secrets.token_hex(4)}@resana.test"
    await _sign_up(core, page, "Copilot Owner", email)
    user_id, org_id = await _person(core, email)

    # /copilot sends the browser through /oauth/authorize and back to /copilot/callback
    trail: list[str] = []
    page.on("request", lambda request: trail.append(request.url))
    await page.goto(f"{core.base_url}/copilot?lang=en")
    await expect(page.locator("#cp-work")).to_be_visible()
    await page.wait_for_url("**/copilot?lang=en")
    authorize = next(u for u in trail if "/oauth/authorize?" in u)
    assert "client_id=resana-copilot" in authorize
    assert "code_challenge_method=S256" in authorize
    assert any("/copilot/callback?code=" in u for u in trail)
    assert any(u.endswith("/oauth/token") for u in trail)
    token = await page.evaluate("JSON.parse(sessionStorage.getItem('resana.copilot.token')).access")
    claims = await core.rt.keys.verify(token, audience="resana")
    assert (claims["sub"], claims["azp"], claims["resana_actor"]) == (
        user_id,
        "resana-copilot",
        "user",
    )
    async with core.rt.sessionmaker() as session:
        assert await session.get(OAuthConsent, (user_id, "resana-copilot")) is not None
    await expect(page.locator("#cp-org")).to_have_value(org_id)
    # the copilot's token may not manage the org (core.orgs:write works in tools only) ...
    refused = await core.http.put(
        f"/platform/v1/orgs/{org_id}/products/testprod",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert refused.status_code == 403, refused.text
    assert refused.json()["code"] == "CORE_INSUFFICIENT_SCOPE"
    # ... so the owner installs the test product through Kadr, in the same browser session, so
    # the product's service token may act in the new org
    cookies = {c["name"]: c["value"] for c in await context.cookies() if c.get("value")}
    async with httpx.AsyncClient(base_url=core.base_url, cookies=cookies) as session_browser:
        kadr_token = await authorize_code(core, session_browser, "kadr-web")
    installed = await core.http.put(
        f"/platform/v1/orgs/{org_id}/products/testprod",
        headers={"Authorization": f"Bearer {kadr_token}"},
    )
    assert installed.status_code == 201, installed.text

    # start the playbook from the form
    await page.select_option("#cp-agent", AGENT)
    await page.select_option("#cp-playbook", "send_offer")
    await expect(page.locator("#cp-message-field")).to_be_hidden()
    await page.fill("#cp-in-job_id", "job_backend")
    await page.fill("#cp-in-candidate", "Sara Rahimi")
    await page.fill("#cp-in-salary", "900")
    await page.click("#cp-start-button")

    # the run pauses at the outward step and the approval card shows up in the page
    card = page.locator(".cp-approval")
    await expect(card).to_be_visible(timeout=60_000)
    await expect(page.locator("#cp-run")).to_have_attribute("data-status", "awaiting_approval")
    await expect(card.locator("h3")).to_have_text("Offer bot wants to run testprod.send_offer")
    await expect(card.locator(".badge")).to_have_text("Reaches outside")
    await expect(card.locator("[data-field=candidate]")).to_have_value("Sara Rahimi")
    await expect(page.locator("#cp-steps [data-kind=tool_result]")).to_have_count(2)
    run_id = page.url.split("run=")[1]
    async with core.rt.sessionmaker() as session:
        run = await session.get(AgentRun, run_id)
    assert run is not None
    assert (run.agent, run.on_behalf_of, run.requested_by) == (AGENT, user_id, user_id)
    assert await _offers(core, user_id, org_id) == []  # nothing went out yet

    await card.locator("[data-field=salary]").fill("950")
    await card.locator("textarea:not([data-field])").fill("Raised after the call")
    await card.locator("[data-decision=approve]").click()
    await expect(card).to_have_text("Your decision is recorded.")
    await expect(page.locator("#cp-run")).to_have_attribute(
        "data-status", "succeeded", timeout=60_000
    )
    await expect(page.locator("#cp-run-meta .badge")).to_have_text("Done")
    await expect(page.locator("#cp-steps [data-kind=tool_result]")).to_have_count(4)

    offers = await _offers(core, user_id, org_id)
    assert [(o["candidate"], o["salary"]) for o in offers] == [("Sara Rahimi", 950)]
    async with core.rt.sessionmaker() as session:
        approval = await session.scalar(select(Approval).where(Approval.run_id == run_id))
    assert approval is not None
    assert (approval.status, approval.decided_by) == ("approved", user_id)
    assert approval.edited_payload["salary"] == 950
    assert approval.note == "Raised after the call"

    # the link an approval notification carries, read in Persian
    await page.goto(f"{core.base_url}/copilot?approval={approval.id}&lang=fa")
    await expect(page.locator("html")).to_have_attribute("dir", "rtl")
    await expect(page.locator("html")).to_have_attribute("lang", "fa")
    await expect(page.locator("h1.section-title")).to_have_text("دستیار")
    await expect(page.locator("#cp-run")).to_have_attribute("data-status", "succeeded")
    await expect(page.locator("#cp-run-meta .badge")).to_have_text("انجام شد")
    await expect(page.locator("#cp-steps [data-kind=tool_result]").first).to_contain_text(
        "نتیجهٔ testprod.list_jobs"
    )
    assert page.url.endswith(f"/copilot?run={run_id}")
    direction = await page.evaluate(
        "getComputedStyle(document.querySelector('.cp-layout')).direction"
    )
    assert direction == "rtl"
    assert problems == [], problems
    await context.close()
