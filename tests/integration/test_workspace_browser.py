"""The workspace pages, sign-in and the home scene in Chromium: both languages, light mode and a
phone. ``CAPTURE_WORKSPACE`` keeps the pictures."""

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest
from harness import Core, accept_invitation, new_org, sign_up, workspace_auth
from playwright.async_api import Browser, Page, async_playwright, expect
from sqlalchemy import update

from resana_core.kit.events import CloudEvent, topic_for
from resana_core.kit.ids import new_id
from resana_core.models import AiCall, User
from resana_core.services import briefs
from resana_core.workers import events

pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(
        not os.getenv("CORE_TEST_CHROMIUM"), reason="Enable the isolated Chromium integration suite"
    ),
]
W = "/platform/v1/workspace"
KINDS: tuple[tuple[str, dict[str, int], str, str], ...] = (
    ("fa", {"width": 1440, "height": 940}, "dark", "fa"),
    ("light", {"width": 1440, "height": 940}, "light", "fa"),
    ("mobile", {"width": 390, "height": 844}, "dark", "fa"),
    ("en", {"width": 1440, "height": 940}, "dark", "en"),
)


class Eyes:
    """Opens pages in each look and notes script errors and sideways scrolling."""

    def __init__(self, core: Core, browser: Browser, cookies: dict[str, str]) -> None:
        self.core, self.browser, self.cookies = core, browser, cookies
        self.faults: list[str] = []
        self.output = os.getenv("CAPTURE_WORKSPACE")

    async def page(self, size: dict[str, int], theme: str) -> Page:
        context = await self.browser.new_context(viewport=size)  # type: ignore[arg-type]
        await context.add_init_script(f"localStorage.setItem('resana.theme','{theme}')")
        if self.cookies:
            await context.add_cookies(
                [
                    {"name": k, "value": v, "url": self.core.base_url}
                    for k, v in self.cookies.items()
                ]
            )
        page = await context.new_page()
        page.set_default_timeout(8000)
        page.on(
            "response",
            lambda response: (
                self.faults.append(
                    f"{response.status} {urlsplit(response.url).path} on {urlsplit(page.url).path}"
                )
                if response.status >= 400
                else None
            ),
        )
        page.on("pageerror", lambda e: self.faults.append(str(e)))
        page.on(
            "console",
            lambda m: self.faults.append(m.text[:200]) if m.type == "error" else None,
        )
        return page

    async def go(self, page: Page, path: str, lang: str) -> None:
        mark = "&" if "?" in path else "?"
        response = await page.goto(f"{self.core.base_url}{path}{mark}lang={lang}")
        assert response, path
        assert response.ok, (path, response.status)
        await page.evaluate("document.fonts.ready")
        wide = await page.evaluate("document.documentElement.scrollWidth-innerWidth")
        if wide > 1:
            self.faults.append(f"{path} {lang} {page.viewport_size}: {wide}px sideways")

    async def keep(self, page: Page, kind: str, name: str) -> None:
        if self.output:
            await page.wait_for_timeout(700)
            await page.screenshot(
                path=Path(self.output) / f"{kind}-{name}.png",
                full_page=True,
                animations="disabled",
            )


async def _busy_org(core: Core) -> tuple[Any, str, dict[str, str]]:
    """A small company's real records: rules that ran, an agent, prompts, a guide and a brief."""
    owner = await sign_up(core, "سارا مرادی", email="sara.moradi@mehravand.example")
    org = await new_org(core, owner, "شرکت مهرآوند")
    async with core.rt.sessionmaker() as session, session.begin():
        await session.execute(update(User).where(User.id == owner.user_id).values(locale="fa"))
    colleague = await sign_up(core, "نیما کریمی", email="nima.karimi@mehravand.example")
    invited = await core.http.post(
        f"/platform/v1/orgs/{org}/invitations",
        json={"email": colleague.email, "role": "recruiter"},
        headers=owner.auth(org),
    )
    assert invited.status_code in (200, 201), invited.text
    await accept_invitation(core, colleague)

    headers = await workspace_auth(core, owner, org)

    async def put(method: str, path: str, body: dict[str, Any]) -> dict[str, Any]:
        answer = await core.http.request(method, W + path, json=body, headers=headers)
        assert answer.status_code in (200, 201), (path, answer.text[:300])
        return dict(answer.json())

    await put(
        "PUT",
        "/ai-guide",
        {
            "version": 0,
            "voice": "صمیمی، کوتاه و روشن. مستقیم با متقاضی حرف بزنید.",
            "facts": ["به هر متقاضی حداکثر تا پنج روز کاری پاسخ می‌دهیم.", "دفتر ما در تهران است."],
            "wording": ["همکار به‌جای نیرو"],
            "avoid": ["مقایسه با شرکت‌های دیگر"],
        },
    )
    agent = await put(
        "POST",
        "/agents",
        {
            "name": "مرور صبحگاهی استخدام",
            "purpose": "کارهای باز استخدام را هر روز جمع می‌کند",
            "instructions": "کارهای باز استخدام را از ابزارها بخوان و کوتاه فهرست کن.",
            "tools": ["core.my_work", "core.hiring_overview"],
            "autonomy": "suggest",
            "schedule": {"days": ["sat", "sun", "mon", "tue", "wed"], "at": "08:30"},
            "task": "کارهای باز امروز را فهرست کن.",
        },
    )
    closed = {
        "name": "خبر پر شدن شغل",
        "trigger": {"type": "event", "event": "core.job.closed"},
        "conditions": [{"field": "reason", "op": "is", "value": "filled"}],
        "actions": [{"type": "notify", "to": "recruiters", "text": "این شغل پر شد: {job_id}"}],
    }
    rule = await put("POST", "/automations", closed)
    asking = await put(
        "POST",
        "/automations",
        closed | {"name": "جمع‌بندی پس از بستن شغل", "ask_first": True},
    )
    for made in (rule, asking):
        await put("POST", f"/automations/{made['id']}/status", {"active": True})
    for reason in ("filled", "expired", "filled"):
        event = CloudEvent(
            source="resana/core",
            type="core.job.closed",
            tenantid=org,
            data={"job_id": "mjob_1402", "product": "core", "reason": reason},
        )
        await events.handle(core.rt, topic_for(event.type), event)
    prompt = await put(
        "POST",
        "/prompts",
        {
            "title": "دعوت به گفت‌وگو",
            "text": "یک دعوت کوتاه برای {نام} برای شغل {عنوان شغل} بنویس.",
            "shared": True,
        },
    )
    await put(
        "PUT",
        f"/prompts/{prompt['id']}",
        {
            "title": "دعوت به گفت‌وگو",
            "text": "یک دعوت کوتاه و صمیمی برای {نام} برای شغل {عنوان شغل} بنویس.",
            "shared": True,
            "note": "لحن صمیمی‌تر",
            "version": 1,
        },
    )
    now = datetime.now(UTC)
    async with core.rt.sessionmaker() as session, session.begin():
        for day in range(6):
            session.add(
                AiCall(
                    id=new_id("aic"),
                    org_id=org,
                    product=("kadr", "sohbat", "core")[day % 3],
                    prompt_id=("prompts/kadr/job_draft", None, "prompts/core/work_brief")[day % 3],
                    # This row is synthetic. Exclude it from the live HTTP request counter.
                    provider="test",
                    model="workspace-example",
                    operation="prompt",
                    status="failed" if day == 4 else "ok",
                    error="the model did not answer in time" if day == 4 else None,
                    input_tokens=1800 + 400 * day,
                    output_tokens=420,
                    latency_ms=2100,
                    created_at=now - timedelta(days=day),
                )
            )
    await briefs.prepare(core.rt, user_id=owner.user_id, org_id=org, slot="first", notify=False)
    return owner, org, {"rule": rule["id"], "agent": agent["id"], "prompt": prompt["id"]}


async def test_workspace_pages_in_every_look(core: Core) -> None:
    owner, org, ids = await _busy_org(core)
    base = f"/orgs/{org}"
    pages = {
        "home": "/home",
        "brief": "/home/brief",
        "search": "/search?q=شغل",
        "keys": "/account/keys",
        "notifications": "/account/notifications",
        "ai-guide": f"{base}/ai",
        "ai-usage": f"{base}/ai/usage",
        "automations": f"{base}/automations",
        "automation": f"{base}/automations/{ids['rule']}",
        "automation-new": f"{base}/automations/new",
        "agents": f"{base}/agents",
        "agent": f"{base}/agents/{ids['agent']}",
        "prompts": f"{base}/prompts",
        "prompt": f"{base}/prompts/{ids['prompt']}",
        "webhooks": f"{base}/webhooks",
        "webhook-new": f"{base}/webhooks/new",
        "health": f"{base}/health",
        "access": f"{base}/access",
        "transfer": f"{base}/transfer",
    }
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        eyes = Eyes(core, browser, dict(owner.browser.cookies.items()))
        for kind, size, theme, lang in KINDS:
            page = await eyes.page(size, theme)
            for name, path in pages.items():
                await eyes.go(page, path, lang)
                look = "document.documentElement.dataset.theme || 'dark'"  # dark needs no attribute
                assert await page.evaluate(look) == theme
                small = await page.evaluate("""[...document.querySelectorAll('main button, main .btn')]
                    .filter(b=>b.offsetParent&&!b.textContent.trim()&&!b.getAttribute('aria-label'))
                    .length""")
                assert small == 0, (name, "a button without a name")
                await eyes.keep(page, kind, name)
            await page.context.close()

        # the rule form: rows are added and removed, and trying it changes nothing
        page = await eyes.page({"width": 1280, "height": 900}, "dark")
        await eyes.go(page, f"{base}/automations/new", "en")
        rows = page.locator("#conditions [data-item]")
        before = await rows.count()
        await page.locator('[data-add="conditions"]').click()
        await expect(rows).to_have_count(before + 1)
        await page.locator('[name="name"]').fill("Tell the team")
        await page.locator('select[name="event"]').select_option("core.job.closed")
        await rows.last.locator('[name="cond_field"]').fill("reason")
        await rows.last.locator('[name="cond_value"]').fill("filled")
        await page.locator('[name="act_text"]').first.fill("A role closed: {reason}")
        await page.locator('button[value="try"]').click()
        await expect(page.locator("#trial")).to_contain_text("2 of 3 events")
        await expect(page.locator("#trial")).to_contain_text("A role closed: filled")
        await browser.close()
    assert not eyes.faults, sorted(set(eyes.faults))


async def test_sign_in_comes_first_on_a_phone(core: Core) -> None:
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        eyes = Eyes(core, browser, {})
        looks = [(k, s, t, lang) for k, s, t, lang in KINDS if k != "fa"]
        looks += [
            ("phone-light", {"width": 390, "height": 844}, "light", "fa"),
            ("phone-en", {"width": 390, "height": 844}, "dark", "en"),
        ]
        for kind, size, theme, lang in looks:
            page = await eyes.page(size, theme)
            for name in ("signin", "signup"):
                await eyes.go(page, "/" + name, lang)
                if size["width"] < 500:
                    assert not await page.locator(".auth-art").is_visible()
                    field = await page.locator(".auth-box input:visible").first.bounding_box()
                    assert field
                    assert field["y"] + field["height"] < size["height"], "the form comes first"
                assert await page.locator(".brand:visible").count() == 1
                await eyes.keep(page, kind, name)
            await eyes.go(page, "/products", lang)
            if size["width"] < 500:
                spots = page.locator(".callout")
                assert await spots.count() == 4
                assert await page.locator(".callout .callout-text:visible").count() <= 1
                for index in range(4):
                    spot = spots.nth(index)
                    box = await spot.bounding_box()
                    assert box
                    assert min(box["width"], box["height"]) >= 44, box
                    assert await spot.get_attribute("aria-label")
            await eyes.keep(page, kind, "home-page")
            await page.context.close()
        await browser.close()
    assert not eyes.faults, sorted(set(eyes.faults))
