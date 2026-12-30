"""Copilot widgets run in Chromium against authenticated Core reads."""

import os
import re
from pathlib import Path

import pytest
from harness import Core, Person
from playwright.async_api import Browser, Page, async_playwright, expect
from test_agent_runtime import _copilot_person, _until, worker  # noqa: F401
from test_copilot_chat import _talk

pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(not os.getenv("CORE_TEST_CHROMIUM"), reason="needs Chromium"),
]


async def _page(browser: Browser, core: Core, owner: Person) -> Page:
    ctx = await browser.new_context(color_scheme="dark", accept_downloads=True)
    await ctx.add_cookies(
        [{"name": k, "value": v, "url": core.base_url} for k, v in owner.browser.cookies.items()]
    )
    page = await ctx.new_page()
    page.set_default_timeout(6500)
    return page


async def _capture(page: Page, name: str) -> None:
    await page.evaluate("document.fonts.ready")
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    if directory := os.getenv("CAPTURE_WORKSPACE"):
        await page.screenshot(path=Path(directory) / f"27-widget-{name}.png", animations="disabled")


@pytest.mark.usefixtures("worker")
async def test_pipeline_widget_reads_exact_windows_and_keeps_actions_explicit(core: Core) -> None:
    owner = await _copilot_person(core, "Studio Team")
    parent = ""
    for days in [7, 30]:
        body = {
            "agent": "resana.hire_copilot",
            "playbook": "pipeline_snapshot",
            "inputs": {"days": days},
            "locale": "en",
            **({"parent_run_id": parent} if parent else {}),
        }
        create = await core.http.post("/platform/v1/agents/runs", headers=owner.auth(), json=body)
        assert create.status_code == 201
        item = create.json()["id"]
        saved = await _until(core, owner, item, {"succeeded", "failed"})
        assert saved["status"] == "succeeded"
        assert saved["facts"][0]["metrics"]["days"] == days
        parent = parent or item
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await _page(browser, core, owner)
        errors: list[str] = []
        writes: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on(
            "request",
            lambda r: (
                writes.append(r.method) if "/agents/runs" in r.url and r.method != "GET" else None
            ),
        )
        for lang, width in [("en", 1440), ("fa", 390), ("en", 320), ("fa", 1366)]:
            await page.set_viewport_size({"width": width, "height": 920})
            await page.goto(f"{core.base_url}/copilot?org={owner.org_id}&run={parent}&lang={lang}")
            root = page.locator("#cp-evidence [data-widget=pipeline]")
            await expect(root).to_be_visible()
            await expect(root.locator("[data-window]")).to_have_count(2)
            await root.locator("[data-window='30']").press("Enter")
            await expect(root.locator("[data-window='30']")).to_have_attribute(
                "aria-pressed", "true"
            )
            await expect(root.locator("[data-count=received]")).to_have_text(
                "۰" if lang == "fa" else "0"
            )
            await root.locator("[data-mode=follow]").press("Space")
            await expect(root.locator("[data-count=followups]")).to_have_text(
                "۰" if lang == "fa" else "0"
            )
            await root.locator("[data-inspect=unassigned]").click()
            await expect(root.locator("[data-selected-metric]")).to_have_attribute(
                "data-selected-metric", "unassigned"
            )
            await expect(root.locator("[data-next]")).to_have_attribute(
                "href", f"/orgs/{owner.org_id}/follow-ups?view=free&lang={lang}"
            )
            await root.scroll_into_view_if_needed()
            assert await root.evaluate("n => n.scrollWidth <= n.clientWidth + 1")
            await _capture(page, f"window-{lang}-{width}")
            records = page.locator("#cp-messages [data-widget=records]").first
            await expect(records.locator("[data-order=url]")).to_contain_text(
                "URL" if lang == "en" else "لینک"
            )
            target = records.locator("tbody tr a").first
            await expect(target).to_have_accessible_name(
                re.compile(r"^Open .+" if lang == "en" else r"^باز کردن .+")
            )
            replay = page.locator("#cp-steps .studio-prepare")
            await expect(replay).to_have_text(
                "Explain this period’s hiring activity"
                if lang == "en"
                else "وضعیت استخدام در این مدت"
            )
            if width >= 1200:
                await replay.press("Enter")
                await expect(page.locator("#cp-playbook")).to_have_value("pipeline_insights")
            await page.click("#cp-new")
            await expect(root).to_have_count(0)
        assert not errors
        assert not writes
        await browser.close()


async def test_result_explorer_filters_sorts_selects_and_exports_only_visible_fields(
    core: Core,
) -> None:
    # Imported fixture supplies a deliberate malicious Markdown answer and ten Persian records.
    owner = await _copilot_person(core, "Result Explorer")
    item = await _talk(core, owner, "موقعیت‌های طراحی محصول")
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await _page(browser, core, owner)
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        for lang, width in [("fa", 1440), ("en", 375), ("fa", 320)]:
            await page.set_viewport_size({"width": width, "height": 915})
            await page.goto(f"{core.base_url}/copilot?org={owner.org_id}&run={item}&lang={lang}")
            box = page.locator("#cp-messages [data-widget=records]")
            await expect(box).to_be_visible()
            assert await page.locator(".studio-bar h1").evaluate("e => e.offsetHeight < 40")
            assert await page.locator("#cp-org").evaluate("e => e.offsetWidth > 64")
            assert await box.locator(".studio-table").evaluate(
                "e=>e.scrollWidth <= e.clientWidth+1"
            )
            search = box.get_by_role("searchbox")
            await search.fill("id_junk")
            await expect(box.locator("tbody tr")).to_have_count(0)
            await expect(box.locator("[data-export]")).to_be_disabled()
            await search.fill("محصول ۱")
            await expect(box.locator("tbody tr")).to_have_count(2)
            await box.locator("[data-order=title]").press("Enter")
            await box.locator("[data-order=title]").press("Enter")
            await expect(box.locator("th[aria-sort=descending]")).to_have_count(1)
            await expect(box.locator("tbody tr").first).to_contain_text("محصول 10")
            await box.locator("tbody input[type=checkbox]").first.check()
            await search.fill("محصول ۳")
            await expect(box.locator("tbody tr")).to_have_count(1)
            await box.locator("tbody input[type=checkbox]").first.check()
            await box.locator("[data-picked]").press("Enter")
            await expect(box.locator("tbody tr")).to_have_count(2)
            async with page.expect_download() as artifact:
                await box.locator("[data-export]").click()
            csv = await (await artifact.value).path()
            body = csv.read_text(encoding="utf-8-sig")
            assert len(body.splitlines()) == 3
            assert "job_" not in body
            assert '"id"' not in body
            assert "محصول 3" in body
            assert "محصول 10" in body
            assert await box.evaluate("n=>n.scrollWidth <= n.clientWidth+1")
            assert await box.locator("tbody tr").evaluate_all(
                """rows=>rows.every(row=>{
                  const a=row.cells[0].querySelector("input").getBoundingClientRect();
                  const b=row.cells[1].getBoundingClientRect();
                  return a.right<=b.left || a.left>=b.right;
                })"""
            )
            await box.scroll_into_view_if_needed()
            await _capture(page, f"results-{lang}-{width}")
            await box.locator("[data-reset]").click()
            await expect(box.locator("tbody tr")).to_have_count(8)
            await expect(search).to_be_focused()
        assert not errors
        await browser.close()


async def test_record_type_translates_without_changing_results_or_csv(core: Core) -> None:
    owner = await _copilot_person(core, "Career History")
    records = [
        {"kind": "question", "title": "تحلیل بازار", "id": "private-1", "note": "Alex"},
        {"kind": "session", "title": "برنامه‌ریزی", "id": "private-2", "note": "Mina"},
        {"kind": "specialist", "title": "مذاکره", "id": "private-3", "note": "Ali"},
        {"kind": "constructor", "title": "طراحی", "id": "private-4", "note": "Roya"},
    ]
    item = await _talk(core, owner, "سوابق من", records=records)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await _page(browser, core, owner)
        for language, width in [("fa", 375), ("en", 1440)]:
            await page.set_viewport_size({"width": width, "height": 915})
            await page.goto(
                f"{core.base_url}/copilot?org={owner.org_id}&run={item}&lang={language}"
            )
            box = page.locator("#cp-messages [data-widget=records]")
            await expect(box).to_be_visible()
            facet = box.get_by_role("combobox")
            label = "نوع سابقه" if language == "fa" else "Record type"
            question = "پرسش" if language == "fa" else "Question"
            await expect(facet).to_have_accessible_name(label)
            await expect(box.locator("[data-order=kind]")).to_contain_text(label)
            await expect(box.locator("tbody")).to_contain_text("constructor")
            await expect(box.locator("tbody")).to_contain_text("specialist")
            await facet.select_option(label=question)
            await expect(box.locator("tbody tr")).to_have_count(1)
            await expect(box.locator("tbody")).to_contain_text("تحلیل بازار")
            await facet.select_option(value="")
            for query in [question, "question"]:
                await box.get_by_role("searchbox").fill(query)
                await expect(box.locator("tbody tr")).to_have_count(1)
                await expect(box.locator("tbody")).to_contain_text(question)
            async with page.expect_download() as exported:
                await box.locator("[data-export]").click()
            rows = (await (await exported.value).path()).read_text(encoding="utf-8-sig")
            assert len(rows.splitlines()) == 2
            assert '"kind"' in rows
            assert '"question"' in rows
            assert "private-" not in rows
            await box.get_by_role("searchbox").fill("")
            await box.scroll_into_view_if_needed()
            await _capture(page, f"history-{language}-{width}")
        await browser.close()


_MESSAGES = {
    "missing_proof": ("Evidence needed", "نیاز به مدرک"),
    "provider_rejected": ("The provider declined this request", "سرویس درخواست را نپذیرفت"),
    "rate_limited": ("Request limit reached", "سقف درخواست‌ها پر شده است"),
    "unavailable": ("Service unavailable", "سرویس در دسترس نیست"),
    "delivery_unconfirmed": ("Delivery unconfirmed", "نتیجهٔ ارسال مشخص نیست"),
    "approval_required": ("Waiting for a decision", "در انتظار تصمیم"),
}


async def _recoveries(page: Page, core: Core, owner: Person, runs: dict[str, str]) -> None:
    writes: list[str] = []
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on(
        "request",
        lambda r: (
            writes.append(r.url)
            if r.method not in ("GET", "HEAD", "OPTIONS") and "/platform/v1/" in r.url
            else None
        ),
    )
    panel = page.locator("#cp-recovery")
    for lang, width in (("en", 1440), ("fa", 375), ("en", 375), ("fa", 1440)):
        await page.set_viewport_size({"width": width, "height": 900})
        for why, run_id in runs.items():
            await page.goto(f"{core.base_url}/copilot?org={owner.org_id}&run={run_id}&lang={lang}")
            await expect(panel).to_have_attribute("data-reason", why)
            await expect(panel).to_be_visible()
            await expect(panel.get_by_role("heading")).to_have_text(_MESSAGES[why][lang == "fa"])
            await expect(panel.locator("p")).not_to_be_empty()
            if why == "approval_required":
                label = "Email recipient" if lang == "en" else "ایمیل گیرنده"
                await expect(page.locator("#cp-approvals").get_by_label(label)).to_have_value(
                    "team@resana.test"
                )
            else:
                await panel.locator("details summary").press("Enter")
                await expect(panel.locator("li")).to_have_count(1)
                await expect(panel.locator("li")).to_contain_text("core.search_jobs")
            check = panel.locator("button[data-refresh]")
            await check.press("Enter")
            await expect(panel.locator("[role=status]")).to_contain_text(
                "Unchanged" if lang == "en" else "تغییری نکرد"
            )
            await expect(check).to_be_focused()
            assert "RAW_PROVIDER_ERROR" not in await page.locator("body").inner_text()
            assert not writes
            if why == "unavailable":
                path = f"**/agents/runs/{run_id}?steps=false"
                await page.route(path, lambda route: route.abort(), times=1)
                await check.press("Enter")
                await expect(panel.locator("[role=status]")).to_contain_text(
                    "Earlier results" if lang == "en" else "نتایج قبلی"
                )
                await expect(panel.locator("li")).to_have_count(1)
                await expect(check).to_be_focused()
            await panel.scroll_into_view_if_needed()
            await _capture(page, f"recovery-{why}-{lang}-{width}")
    assert not errors
    assert not writes


async def test_stopped_assistants_keep_prior_results_without_replaying(core: Core) -> None:
    """Controlled failures are persisted before the browser opens the real Core history."""
    from resana_core.agents import service
    from resana_core.models import AgentRun

    owner = await _copilot_person(core, "Studio")
    runs: dict[str, str] = {}
    for why in _MESSAGES:
        if why == "approval_required":
            continue
        response = await core.http.post(
            "/platform/v1/agents/runs",
            headers=owner.auth(),
            json={"agent": "resana.hire_copilot", "message": "Review current openings"},
        )
        assert response.status_code == 201
        run_id = runs[why] = response.json()["id"]
        async with core.rt.sessionmaker() as session, session.begin():
            run = await session.get_one(AgentRun, run_id, with_for_update=True)
            await service.add_step(
                session,
                run,
                "tool_result",
                {
                    "tool": "core.search_jobs",
                    "tool_class": "read",
                    "status": "ok",
                    "outcome": {"result": {"items": [{"title": "Product designer"}]}},
                },
            )
            await service.finish(
                session, run, "failed", error="RAW_PROVIDER_ERROR", stop_reason=why
            )
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await _page(browser, core, owner)
        await _recoveries(page, core, owner, runs)
        await browser.close()


async def test_a_product_reply_before_model_failure_links_to_the_exact_step(core: Core) -> None:
    """Controlled receipts, real API, authentication, storage and keyboard navigation."""
    from resana_core.agents import service
    from resana_core.models import AgentRun

    owner = await _copilot_person(core, "Recruiting")
    response = await core.http.post(
        "/platform/v1/agents/runs",
        headers=owner.auth(),
        json={"agent": "resana.hire_copilot", "message": "Pause the referral"},
    )
    assert response.status_code == 201
    run_id = response.json()["id"]
    async with core.rt.sessionmaker() as session, session.begin():
        run = await session.get_one(AgentRun, run_id, with_for_update=True)
        await service.add_step(
            session,
            run,
            "tool_result",
            {
                "tool": "moaref.pause_job",
                "tool_class": "write",
                "status": "ok",
                "outcome": {"tool": "moaref.pause_job", "status": "ok", "result": {"version": 2}},
            },
        )
        await service.add_step(session, run, "user_message", {"content": "Review publication"})
        receipt = await service.add_step(
            session,
            run,
            "tool_result",
            {
                "tool": "niroo.publish",
                "tool_class": "outward",
                "status": "ok",
                "outcome": {
                    "tool": "niroo.publish",
                    "status": "ok",
                    "result": {"status": "pending_approval"},
                },
            },
        )
        target = receipt.seq
        await service.finish(session, run, "failed", error="INTERNAL", stop_reason="unavailable")
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await _page(browser, core, owner)
        writes: list[str] = []
        page.on(
            "request",
            lambda req: (
                writes.append(req.url)
                if req.method != "GET" and "/agents/runs" in req.url
                else None
            ),
        )
        for lang, width in (("fa", 320), ("en", 375), ("fa", 1440), ("en", 1440)):
            await page.set_viewport_size({"width": width, "height": 900})
            await page.goto(f"{core.base_url}/copilot?org={owner.org_id}&run={run_id}&lang={lang}")
            warning = page.locator("#cp-recovery [data-action-reply]")
            await expect(warning).to_have_attribute("data-action-reply", "pending")
            await expect(warning).to_contain_text("تأیید" if lang == "fa" else "approval")
            await expect(page.locator("#cp-recovery li")).to_have_count(1)
            await expect(page.locator("#cp-recovery li")).to_contain_text("niroo.publish")
            button = page.locator("#cp-recovery button[data-show-step]")
            await expect(button).to_be_visible()
            await button.focus()
            await _capture(page, f"product-reply-{lang}-{width}")
            await button.press("Enter")
            row = page.locator(f"#cp-steps [data-seq='{target}']")
            await expect(row).to_be_focused()
            await expect(row).to_be_visible()
            await row.press("Escape")
            await expect(button).to_be_focused()
            assert "INTERNAL" not in await page.locator("body").inner_text()
        assert not writes
        await browser.close()


@pytest.mark.usefixtures("worker")
async def test_rechecking_a_real_approval_leaves_it_pending(core: Core) -> None:
    from test_agent_runtime import _decide

    owner = await _copilot_person(core, "Interview team")
    response = await core.http.post(
        "/platform/v1/agents/runs",
        headers=owner.auth(),
        json={
            "agent": "resana.hire_copilot",
            "playbook": "invite_teammate",
            "inputs": {"email": "team@resana.test", "role": "recruiter"},
            "locale": "en",
        },
    )
    assert response.status_code == 201
    run_id = response.json()["id"]
    before = await _until(core, owner, run_id, {"awaiting_approval", "failed"})
    assert before["status"] == "awaiting_approval"
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await _page(browser, core, owner)
        await _recoveries(page, core, owner, {"approval_required": run_id})
        await browser.close()
    after = await _until(core, owner, run_id, {"awaiting_approval", "failed"})
    assert before["pending_approvals"] == after["pending_approvals"]
    await _decide(core, owner, after["pending_approvals"][0], decision="reject")
    assert (await _until(core, owner, run_id, {"cancelled", "failed"}))["status"] == "cancelled"


async def test_record_export_ignores_nested_metadata_and_non_snake_case_identifiers(
    core: Core,
) -> None:
    from typing import Any

    owner = await _copilot_person(core, "Interview notes")
    records: list[dict[str, Any]] = [
        {"title": "Analyst", "note": "Panel A", "userId": "hidden-user", "apiKey": "hidden-key"},
        {"title": "Engineer", "note": {"token": "hidden-token"}, "access-token": "hidden-access"},
        {"title": "Editor", "note": ["Panel B", {"id": "hidden-id"}], "private.ref": "hidden-ref"},
    ]
    item = await _talk(core, owner, "Review jobs", records=records)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await _page(browser, core, owner)
        await page.goto(f"{core.base_url}/copilot?org={owner.org_id}&run={item}&lang=en")
        box = page.locator("#cp-messages [data-widget=records]")
        await expect(box).to_be_visible()
        async with page.expect_download() as artifact:
            await box.locator("[data-export]").click()
        body = (await (await artifact.value).path()).read_text(encoding="utf-8-sig")
        assert "hidden-" not in body
        assert "hidden-" not in await box.inner_text()
        assert "[object Object]" not in await box.inner_text()
        assert "Analyst" in body
        assert "Panel A" in body
        assert "Panel B" in body
        assert body.splitlines()[0] == '"title","note"'
        await expect(box.locator("[data-order=title]")).to_contain_text("Title")
        await browser.close()


@pytest.mark.usefixtures("worker")
async def test_decisions_and_questions_survive_reopen_and_chat_download(
    core: Core, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The model proposes an invitation. Core alone reports its rejection."""
    from test_agent_runtime import _calls, _decide, _scripted

    owner = await _copilot_person(core, "Decision export")
    guest = "review-only@resana.test"
    calls = _scripted(
        core,
        monkeypatch,
        lambda index: (
            _calls("core__invite_member", {"email": guest, "role": "recruiter"})
            if index == 0
            else {"content": "The invitation was sent."}
        ),
    )
    cases = [
        ("en", "hire", f"Invite {guest} as recruiter", "receipt"),
        ("fa", "talent", "یک جلسه منتوری رزرو کن", "clarification"),
    ]
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await _page(browser, core, owner)
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        for lang, agent, request, kind in cases:
            created = await core.http.post(
                "/platform/v1/agents/runs",
                headers=owner.auth(),
                json={"agent": f"resana.{agent}_copilot", "message": request, "locale": lang},
            )
            assert created.status_code == 201
            run_id = created.json()["id"]
            if kind == "receipt":
                wait = await _until(core, owner, run_id, {"awaiting_approval", "failed"})
                [approval_id] = wait["pending_approvals"]
                await _decide(core, owner, approval_id, decision="reject", note="PRIVATE_REVIEW")
            done = await _until(core, owner, run_id, {"succeeded", "failed"})
            assert done["status"] == "succeeded"
            answer = done["output"]["answer"]
            assert answer.strip()
            if kind == "receipt":
                assert "not approved" in answer
            for width in (375, 1440):
                await page.set_viewport_size({"width": width, "height": 900})
                await page.goto(
                    f"{core.base_url}/copilot?org={owner.org_id}&run={run_id}&lang={lang}"
                )
                log = page.locator("#cp-messages")
                await expect(log).to_contain_text(answer)
                if kind == "receipt":
                    await expect(log.locator(".studio-agent p.cp-text")).to_have_text(answer)
                assert "PRIVATE_REVIEW" not in await page.locator("body").inner_text()
                if width == 375:
                    latest = log.locator(".studio-message.studio-agent").last
                    await expect(latest).to_be_in_viewport(ratio=0.85)
                    bar = page.locator("#cp-follow-up .composer-tools")
                    await expect(bar.get_by_role("button")).to_have_count(3)
                    assert await bar.get_by_role("button").evaluate_all(
                        """buttons => buttons.every(b => b.getAttribute('aria-label') &&
                        b.getBoundingClientRect().width >= 44 &&
                        b.getBoundingClientRect().height >= 44)"""
                    )
                    assert await page.locator("#cp-follow-up").evaluate(
                        "form => form.offsetHeight <= 150 && form.scrollWidth <= form.clientWidth+1"
                    )
                await _capture(page, f"{kind}-{lang}-{width}")
                async with page.expect_download() as action:
                    await page.locator("#cp-download").press("Enter")
                file = await action.value
                assert file.suggested_filename == "resana-conversation.md"
                body = (await file.path()).read_text()
                assert request in body
                assert "\n".join("    " + line for line in answer.split("\n")) in body
                assert "PRIVATE_REVIEW" not in body
                assert "invitation was sent" not in body
        assert not errors
        await browser.close()
    assert len(calls) == 1
    assert await core.mailpit.texts_to(guest, wait=False) == []


@pytest.mark.usefixtures("worker")
async def test_assistant_links_keep_records_only_until_the_user_asks_for_ai(
    core: Core, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The records-only choice must also hold on a workspace that has a model."""
    from resana_core.agents.guidance import TALENT_TOPICS, TOPICS
    from resana_core.ai.router import ModelRouter

    monkeypatch.setattr(ModelRouter, "configured", True)
    person = await _copilot_person(core, "Records only")
    writes: list[str] = []
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await _page(browser, core, person)
        page.on(
            "request",
            lambda r: (
                writes.append(r.method) if "/agents/runs" in r.url and r.method != "GET" else None
            ),
        )
        for lang, width, topics, agent in (
            ("fa", 375, TALENT_TOPICS, "resana.talent_copilot"),
            ("en", 1440, TOPICS, "resana.hire_copilot"),
        ):
            await page.set_viewport_size({"width": width, "height": 900})
            for name in topics:
                await page.goto(
                    f"{core.base_url}/copilot?org={person.org_id}&lang={lang}"
                    f"&playbook={name}&guidance=raw"
                )
                await expect(page.locator("#cp-playbook")).to_have_value(name)
                await expect(page.locator("#cp-mode")).to_have_value("raw", timeout=2000)
                await expect(page.locator("#cp-agent")).to_have_value(agent)
                await expect(page.locator("#cp-org")).to_have_value(person.org_id or "")
                assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
                assert not writes
        await page.goto(
            f"{core.base_url}/copilot?org={person.org_id}&lang=en"
            "&playbook=pipeline_snapshot&guidance=raw&days=7"
        )
        await expect(page.locator("#cp-mode")).to_have_value("raw")
        async with page.expect_response(
            lambda response: (
                response.url.endswith("/agents/runs") and response.request.method == "POST"
            )
        ) as sent:
            await page.locator("#cp-start-button").click()
        created = await sent.value
        assert created.status == 201
        assert "guidance" not in created.request.post_data_json.get("input", {})
        run = await _until(core, person, (await created.json())["id"], {"succeeded", "failed"})
        assert run["status"] == "succeeded"
        assert run["usage"]["model_calls"] == 0
        assert writes == ["POST"]
        await browser.close()


async def test_chat_attachments_never_cross_threads_or_reappear_after_navigation(
    core: Core,
) -> None:
    owner = await _copilot_person(core, "Separate conversations")
    first = await _talk(core, owner, "First workspace review")
    second = await _talk(core, owner, "Other work")
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await _page(browser, core, owner)
        await page.set_viewport_size({"width": 1440, "height": 900})
        await page.goto(f"{core.base_url}/copilot?org={owner.org_id}&run={first}&lang=en")
        composer = page.locator("#cp-follow-up")
        field = composer.locator("textarea")
        files = composer.locator("input[type=file]")
        await field.fill("Notes for the first thread")
        await files.set_input_files(
            {"name": "notes.txt", "mimeType": "text/plain", "buffer": b"FIRST THREAD"}
        )
        names = composer.locator(".studio-files bdi")
        await expect(names).to_have_count(1)
        mode = composer.get_by_role("checkbox", name="Answer without tools for this message")
        await expect(mode).to_be_checked()
        await expect(mode).to_have_accessible_description(
            "The AI model receives the text. This review skips earlier messages and saved memories. "
            "Chat history keeps the text. Company managers can read shared hiring conversations."
        )
        await mode.press("Space")
        await expect(mode).not_to_be_checked()
        await expect(composer.locator(".studio-notice")).to_contain_text("can use connected tools")
        await page.locator(f'#cp-runs [data-run="{second}"]').click()
        await expect(page.locator("#cp-run-title")).to_contain_text("Other work")
        await expect(field).to_have_value("")
        await expect(names).to_have_count(0, timeout=1000)
        await expect(mode).to_be_hidden()
        await files.set_input_files(
            {"name": "second.txt", "mimeType": "text/plain", "buffer": b"NEW DOCUMENT"}
        )
        await expect(mode).to_be_checked()
        await composer.locator(".studio-files button").click()
        await expect(mode).to_be_hidden()
        # Hold the browser's actual file read until after another conversation is selected.
        await page.evaluate("""() => {
          const read = File.prototype.text;
          File.prototype.text = async function () {
            await new Promise(resolve => { window.continueRead = resolve; });
            const text = await read.call(this);
            window.readFinished = true;
            return text;
          };
        }""")
        await files.set_input_files(
            {"name": "notes-2.txt", "mimeType": "text/plain", "buffer": b"OTHER THREAD"}
        )
        await page.wait_for_function("!!window.continueRead")
        await expect(composer).to_have_attribute("aria-busy", "true")
        await field.fill("Please use the note")
        await composer.locator("button[type=submit]").click()
        await expect(
            page.get_by_text("Wait for the files to finish loading", exact=False)
        ).to_be_visible()
        await expect(field).to_have_value("Please use the note")
        await page.locator(f'#cp-runs [data-run="{first}"]').click()
        await expect(page.locator("#cp-run-title")).to_contain_text("First workspace review")
        await page.evaluate("window.continueRead()")
        await page.wait_for_function("window.readFinished === true")
        await expect(names).to_have_count(0)
        await expect(composer).not_to_have_attribute("aria-busy", "true")
        await field.fill("My follow-up")
        async with page.expect_request(lambda req: req.url.endswith(f"{first}/messages")) as sent:
            await composer.locator("button[type=submit]").click()
        assert (await sent.value).post_data_json == {"content": "My follow-up"}
        await browser.close()


async def test_sending_a_message_keeps_the_next_draft_and_drops_sent_files(core: Core) -> None:
    """Hold a successful Core response, then keep typing before the browser receives it."""
    import asyncio

    from playwright.async_api import Route

    owner = await _copilot_person(core, "Continue typing")
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await _page(browser, core, owner)
        await page.set_viewport_size({"width": 375, "height": 820})
        await page.goto(f"{core.base_url}/copilot?org={owner.org_id}&lang=en")
        start = page.locator("#cp-start")
        await expect(start.locator("#cp-start-button")).to_be_enabled()
        await page.locator("#cp-agent").select_option("resana.hire_copilot")
        await page.locator("#cp-playbook").select_option("")
        sent = asyncio.Event()
        release = asyncio.Event()
        received: list[dict[str, str]] = []
        ids: list[str] = []

        async def delay(route: Route) -> None:
            if route.request.method != "POST":
                await route.continue_()
                return
            received.append(route.request.post_data_json)
            response = await route.fetch()
            assert response.status == 201
            ids.append((await response.json())["id"])
            sent.set()
            await asyncio.wait_for(release.wait(), 15)
            await route.fulfill(response=response)

        await page.route("**/agents/runs", delay)
        field = start.locator("#cp-message")
        picker = start.locator("input[type=file]")
        names = start.locator(".studio-files bdi")
        await field.fill("Read this")
        await picker.set_input_files(
            {"name": "one.txt", "mimeType": "text/plain", "buffer": b"First file only"}
        )
        await expect(names).to_have_text("one.txt")
        try:
            await field.press("Enter")
            await asyncio.wait_for(sent.wait(), 10)
            await field.fill("Keep this draft")
            await picker.set_input_files(
                {"name": "two.txt", "mimeType": "text/plain", "buffer": b"New file only"}
            )
            await expect(names).to_have_text(["one.txt", "two.txt"])
            await field.press("Enter")
        finally:
            release.set()
        await expect(start.locator("#cp-start-button")).to_be_enabled()
        await expect(start).to_be_visible()
        await expect(field).to_have_value("Keep this draft")
        await expect(names).to_have_text("two.txt")
        await expect(start.get_by_role("status")).to_contain_text("still a draft")
        assert len(received) == 1
        assert "First file only" in received[0]["message"]
        assert "New file only" not in received[0]["message"]
        assert received[0]["answer_only"] is True
        await field.press("Enter")
        await expect(page.locator("#cp-run")).to_be_visible()
        assert len(ids) == len(set(ids)) == 2
        assert "New file only" in received[1]["message"]
        assert "First file only" not in received[1]["message"]
        await expect(page.locator("#cp-messages .studio-file bdi")).to_have_text("two.txt")
        await page.locator("#cp-new").click()
        await expect(field).to_have_value("")
        await picker.set_input_files(
            {"name": "three.txt", "mimeType": "text/plain", "buffer": b"Read without a prompt"}
        )
        await expect(names).to_have_text("three.txt")
        await expect(field).not_to_have_attribute("required", "")
        await start.locator("#cp-start-button").click()
        await expect(page.locator("#cp-messages .studio-file bdi")).to_have_text("three.txt")
        assert len(ids) == 3
        assert received[-1]["answer_only"] is True
        assert received[-1]["message"].startswith("\n\n--- file: three.txt")
        await browser.close()


@pytest.mark.usefixtures("worker")
async def test_interview_questions_add_to_a_reply_without_submitting_the_draft(
    core: Core,
) -> None:
    owner = await _copilot_person(core, "Interview coordinator")
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        for lang, width, prompt in (
            ("en", 1440, "Please schedule an interview"),
            ("fa", 375, "لطفاً یک مصاحبه تنظیم کن"),
        ):
            created = await core.http.post(
                "/platform/v1/agents/runs",
                json={"agent": "resana.hire_copilot", "message": prompt, "locale": lang},
                headers=owner.auth(),
            )
            assert created.status_code == 201
            rid = created.json()["id"]
            done = await _until(core, owner, rid, {"succeeded", "failed", "awaiting_approval"})
            assert done["status"] == "succeeded"
            assert done["usage"]["model_calls"] == 0
            page = await _page(browser, core, owner)
            await page.set_viewport_size({"width": width, "height": 930})
            writes = []
            page.on(
                "request",
                lambda req, captured=writes: (
                    captured.append(req.url)
                    if req.method == "POST" and "/agents/runs" in req.url
                    else None
                ),
            )
            await page.goto(f"{core.base_url}/copilot?org={owner.org_id}&run={rid}&lang={lang}")
            await expect(page.locator(".studio-next")).to_have_count(0)
            text = page.locator("#cp-follow-text")
            await text.fill("Keep my draft")
            panel = page.locator(".cp-time-draft")
            trigger = panel.locator("summary")
            await trigger.press("Enter")
            role = panel.locator("input[name=topic]")
            await role.fill("مهندس داده")
            await role.press("Escape")
            await expect(trigger).to_be_focused()
            await expect(role).to_be_hidden()
            await trigger.press("Space")
            await expect(role).to_have_value("مهندس داده")
            await panel.locator("input[name=participants]").fill("Mina and Ali")
            await panel.locator("input[name=slot]").fill("Tuesday 10:30")
            zones = panel.locator("select")
            await expect(zones).to_have_value("")
            await panel.locator("button").click()
            await expect(text).to_have_value("Keep my draft")
            await zones.select_option("Asia/Tehran")
            await panel.scroll_into_view_if_needed()
            assert await panel.evaluate("el => el.scrollWidth <= el.clientWidth+1")
            await _capture(page, f"interview-draft-{lang}-{width}")
            await panel.locator("button").press("Enter")
            await expect(text).to_be_focused()
            proposal = await text.input_value()
            assert proposal.startswith("Keep my draft\n\n")
            assert all(
                term in proposal
                for term in ("مهندس داده", "Mina and Ali", "Tuesday 10:30", "Asia/Tehran")
            )
            assert not writes
            current = await core.http.get(f"/platform/v1/agents/runs/{rid}", headers=owner.auth())
            assert current.status_code == 200
            assert "Mina and Ali" not in current.text
            await page.context.close()
        await browser.close()
    await owner.browser.aclose()
