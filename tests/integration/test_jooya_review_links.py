"""Open the saved assistant response with the same viewer used by an applicant."""

import os

import pytest
from harness import Core
from playwright.async_api import async_playwright, expect
from test_agent_runtime import _copilot_person
from test_agent_widgets import _page

from resana_core.agents import service
from resana_core.models import AgentRun

pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(not os.getenv("CORE_TEST_CHROMIUM"), reason="needs Chromium"),
]


async def test_review_link_only_for_a_verified_receipt_on_the_right_site(core: Core) -> None:
    owner = await _copilot_person(core, "Personal workspace")
    origin = (await core.rt.registry()).products["jooya"].public_url
    assert origin
    home = origin.rstrip("/")
    card = "/approvals/755ef898-ca86-4b21-b578-c34c106ff9ce"
    response = await core.http.post(
        "/platform/v1/agents/runs",
        headers=owner.auth(),
        json={"agent": "resana.talent_copilot", "message": "Where can I review my application?"},
    )
    assert response.status_code == 201
    rid = response.json()["id"]
    async with core.rt.sessionmaker() as session, session.begin():
        run = await session.get_one(AgentRun, rid, with_for_update=True)
        for line in (
            "https://unrelated.test" + card,
            home + card + "?extra=true",
            home + "/today",
            home + card,
        ):
            await service.add_step(
                session,
                run,
                "assistant",
                {"source": "receipt", "content": "Review in Jooya.\n" + line, "tool_calls": []},
            )
        await service.finish(
            session, run, "succeeded", output={"answer": "Review in Jooya.\n" + home + card}
        )
    errors = []
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        page = await _page(browser, core, owner)
        page.on("pageerror", lambda error: errors.append(str(error)))
        writes = []
        page.on(
            "request",
            lambda r: (
                writes.append(r.method) if "/agents/runs" in r.url and r.method != "GET" else None
            ),
        )
        for language, width in [("en", 1440), ("fa", 375), ("en", 320), ("fa", 1366)]:
            await page.set_viewport_size({"width": width, "height": 900})
            await page.goto(f"{core.base_url}/copilot?org={owner.org_id}&run={rid}&lang={language}")
            links = page.locator("#cp-messages a[data-jooya-review]")
            await expect(links).to_have_count(2)
            for i, path in enumerate(("/today", card)):
                link = links.nth(i)
                await expect(link).to_have_attribute(
                    "href", home + ("/en" if language == "en" else "") + path
                )
                await expect(link).to_have_attribute("rel", "noopener noreferrer")
                await link.focus()
                await expect(link).to_be_focused()
                assert await link.evaluate("n=>n.offsetHeight>=44&&n.scrollWidth<=n.offsetWidth+1")
            assert not writes
            assert not errors
            assert await page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
        await browser.close()
