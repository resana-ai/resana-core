"""Hand off due work for a defined period without reopening work a colleague has finished."""

import asyncio
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from harness import Core, Person, _csrf
from playwright.async_api import async_playwright, expect
from sqlalchemy import select, update

from resana_core.models.marketplace import CandidateStep
from resana_core.services import candidate_steps

from .test_people_page import _joins, _post
from .test_step_delivery import Case, _case

pytestmark = pytest.mark.integration


async def _queue(core: Core) -> tuple[Case, Person, dict[str, int]]:
    case = await _case(core)
    peer = await _joins(core, case.owner, case.org, "Mina Reviewer", "recruiter")
    await case.share()
    settings = core.rt.settings.model_copy(
        update={
            "sohbat_room_url": "https://room.example.test",
            "tavan_player_url": "https://assessment.example.test",
            "quiet_hours": None,
        }
    )
    async with core.rt.sessionmaker() as session, session.begin():
        for product, link in (
            ("sohbat", "https://room.example.test/r/iv_" + "x" * 16),
            ("tavan", "https://assessment.example.test/t/" + "X" * 32),
        ):
            await candidate_steps.share(
                session,
                settings,
                org=case.org,
                application=case.application,
                actor=case.owner.user_id,
                product=product,
                link=link,
                days=7,
                remove="",
            )
        await session.flush()
        items = (
            await session.scalars(
                select(CandidateStep).where(CandidateStep.application_id == case.application)
            )
        ).all()
        assert len(items) == 3
        for item in items:
            await candidate_steps.respond(
                session,
                settings,
                actor=case.applicant.user_id,
                application=case.application,
                step=item.id,
                action="help",
            )
            await session.flush()
            await candidate_steps.review(
                session, case.org, case.owner.user_id, item.id, item.revision, "claim", True
            )
        return case, peer, {item.id: item.revision for item in items}


async def test_transfer_expiry_and_simultaneous_review(core: Core, tmp_path: Path) -> None:
    case, peer, selected = await _queue(core)
    directory = Path(os.environ.get("CAPTURE_WORKSPACE", str(tmp_path)))
    url = f"/orgs/{case.org}/follow-ups"
    root = url + "?view=mine"
    before = await case.owner.browser.get(root)
    token = _csrf(before.text)
    data = {
        "csrf": token,
        "days": "2",
        "substitute": peer.user_id,
        "selection": [f"{k}:{v}" for k, v in selected.items()],
    }
    invalid = await case.owner.browser.post(
        url + "/cover", data={**data, "substitute": case.applicant.user_id}
    )
    assert invalid.status_code in {403, 404, 422}
    wrong = await case.owner.browser.post(
        url + "/cover", data={**data, "selection": [*data["selection"], "missing:1"]}
    )
    assert wrong.status_code == 409
    assert (await peer.browser.get(root)).text.count("data-entry=") == 0
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()

        async def account(person: Person, width: int, lang: str):
            context = await browser.new_context(
                base_url=core.base_url,
                viewport={"width": width, "height": 875},
                reduced_motion="reduce",
            )
            await context.add_cookies(
                [
                    {"name": k, "value": v, "url": core.base_url}
                    for k, v in person.browser.cookies.items()
                ]
            )
            page = await context.new_page()
            page.set_default_timeout(8000)
            await page.goto(root + "&lang=" + lang)
            return page

        page = await account(case.owner, 1440, "en")
        await page.locator("#cover-options summary").click()
        start_button = page.locator("#cover-options button[type=submit]")
        await expect(start_button).to_be_disabled()
        await expect(page.locator("#cover-count")).to_have_text("0")
        for box in await page.locator('#cover-options input[name="selection"]').all():
            await box.check()
        await expect(page.locator("#cover-count")).to_have_text("3")
        await expect(
            page.locator(f'#cover-options option[value="{case.owner.user_id}"]')
        ).to_be_disabled()
        await page.locator('#cover-options [name="substitute"]').select_option(peer.user_id)
        await expect(start_button).to_be_enabled()
        await page.locator('#cover-options [name="days"]').select_option("2")
        await page.evaluate("document.fonts.ready")
        await page.evaluate("window.scrollTo({top:0,behavior:'instant'})")
        assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        await page.screenshot(path=directory / "core-cover-en.png", full_page=True)
        start = datetime.now(UTC)
        await page.locator("#cover-options button[type=submit]").click()
        await expect(page.locator("[data-cover]")).to_have_count(3)
        await expect(page.locator("[data-cover]").first).to_contain_text("Mina Reviewer")
        assert (await case.owner.browser.get(root)).text.count("data-entry=") == 0
        mobile = await account(peer, 375, "fa")
        await expect(mobile.locator("[data-cover]")).to_have_count(3)
        await expect(mobile.locator("[data-cover]").first).to_contain_text("Step Owner")
        await mobile.evaluate("document.fonts.ready")
        assert await mobile.evaluate("document.documentElement.scrollWidth <= innerWidth")
        await mobile.screenshot(path=directory / "core-cover-fa.png", full_page=True)
        await browser.close()
    async with core.rt.sessionmaker() as session:
        rows = (
            await session.scalars(select(CandidateStep).where(CandidateStep.id.in_(list(selected))))
        ).all()
        for row in rows:
            assert row.assignee == case.owner.user_id
            assert row.cover_user_id == peer.user_id
            assert (
                start + timedelta(days=2)
                <= row.cover_until
                <= datetime.now(UTC) + timedelta(days=2)
            )

    # A lost response, a second browser and an early return all race the same revisions.
    assert (await case.owner.browser.post(url + "/cover", data=data)).status_code == 409
    step = next(iter(selected))
    revision = selected[step] + 1
    review = {
        "action": "review",
        "csrf": _csrf((await peer.browser.get(root)).text),
        "revision": revision,
    }
    first, second = await asyncio.gather(
        *(peer.browser.post(f"{url}/{step}", data=review) for _ in range(2))
    )
    assert sorted("stale=1" in r.headers["location"] for r in (first, second)) == [False, True]
    stop = await case.owner.browser.post(
        f"{url}/{step}", data={"csrf": token, "action": "return", "revision": revision}
    )
    assert "stale=1" in stop.headers["location"]
    async with core.rt.sessionmaker() as session, session.begin():
        await session.execute(
            update(CandidateStep)
            .where(CandidateStep.id.in_(list(selected)), CandidateStep.reviewed_at.is_(None))
            .values(cover_until=datetime.now(UTC) - timedelta(seconds=1))
        )
    assert (await peer.browser.get(root)).text.count("data-entry=") == 0
    assert (await case.owner.browser.get(root)).text.count("data-entry=") == 2
    another = next(key for key in selected if key != step)
    denied = await peer.browser.post(
        f"{url}/{another}", data={**review, "revision": selected[another] + 1}
    )
    assert denied.status_code == 403
    async with core.rt.sessionmaker() as session:
        finished = await session.get_one(CandidateStep, step)
        assert finished.reviewed_at is not None
        assert finished.assignee == peer.user_id
        assert finished.cover_user_id is None
        assert finished.revision == revision + 1


async def test_cover_role_limits_early_return_and_removal(core: Core) -> None:
    case, peer, selected = await _queue(core)
    other = await _joins(core, case.owner, case.org, "Another colleague", "recruiter")
    url = f"/orgs/{case.org}/follow-ups"
    csrf = _csrf((await case.owner.browser.get(url)).text)
    credentials = _csrf((await peer.browser.get(url)).text)
    data = {
        "csrf": csrf,
        "days": "3",
        "substitute": peer.user_id,
        "selection": [f"{k}:{v}" for k, v in selected.items()],
    }
    for changes in (
        {"days": "0"},
        {"days": "31"},
        {"substitute": case.owner.user_id},
        {"selection": [data["selection"][0]] * 2},
        {"selection": []},
    ):
        bad = await case.owner.browser.post(url + "/cover", data={**data, **changes})
        assert bad.status_code == 422
    forbidden = await peer.browser.post(
        url + "/cover", data={**data, "csrf": credentials, "substitute": other.user_id}
    )
    assert forbidden.status_code == 403
    assert (await case.owner.browser.post(url + "/cover", data=data)).status_code == 303
    first, second, third = selected
    for key, action in [(first, "return"), (second, "later")]:
        response = await peer.browser.post(
            url + "/" + key,
            data={
                "csrf": credentials,
                "revision": selected[key] + 1,
                "action": action,
            },
        )
        assert response.status_code == 303
        assert "stale" not in response.headers["location"]
    async with core.rt.sessionmaker() as session:
        ended = await session.get_one(CandidateStep, first)
        assert ended.assignee == case.owner.user_id
        assert (ended.cover_until, ended.cover_user_id) == (None, None)
        delayed = await session.get_one(CandidateStep, second)
        assert delayed.due_at is not None
        assert delayed.due_at > datetime.now(UTC)
        assert (delayed.assignee, delayed.cover_user_id) == (case.owner.user_id, peer.user_id)
    assert (await peer.browser.get(url + "?view=mine")).text.count("data-entry=") == 2
    removed = await _post(case.owner, case.org, f"/members/{peer.user_id}/remove", {})
    assert removed.status_code == 303
    assert (await case.owner.browser.get(url + "?view=mine")).text.count("data-entry=") == 3
    denied = await peer.browser.post(
        url + "/" + third,
        data={"csrf": credentials, "revision": selected[third] + 2, "action": "review"},
    )
    assert denied.status_code in {403, 404}
    async with core.rt.sessionmaker() as session:
        for key, change in ((first, 2), (second, 3), (third, 2)):
            row = await session.get_one(CandidateStep, key)
            assert row.revision == selected[key] + change
            assert row.assignee == case.owner.user_id
            assert (row.cover_user_id, row.cover_until, row.reviewed_at) == (None, None, None)
