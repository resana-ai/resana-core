"""A scoped Core calendar read should render the user's clock without model arithmetic."""

import asyncio
import json
import os
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from harness import Core, Person, authorize
from playwright.async_api import async_playwright, expect
from test_agent_runtime import V1, _copilot_person, _tool_calls, _until
from test_agent_runtime import worker as worker
from test_agent_widgets import _capture, _page
from test_agents_api import _team

from resana_core.agents.runtime import AgentWorker
from resana_core.models import CalendarEvent, User
from resana_core.services import calendar, work

pytestmark = pytest.mark.integration


async def _event(
    core: Core,
    owner: Person,
    zone: str,
    title: str,
    start: datetime,
    *,
    cancelled: bool = False,
    organizer: bool = True,
    attendee: bool = False,
) -> str:
    assert owner.org_id
    async with core.rt.sessionmaker() as session, session.begin():
        user = await session.get_one(User, owner.user_id)
        user.timezone = zone
        event = await calendar.create_event(
            session,
            core.rt,
            org_id=owner.org_id,
            product="vaght",
            body={
                "start": start.isoformat(),
                "end": (start + timedelta(minutes=35)).isoformat(),
                "timezone": "UTC",
                "title": title,
                "description": "Private notes",
                "meeting_url": "https://meeting.example.invalid/private-link",
                "location": "Private conference room",
                "organizer_user_id": owner.user_id if organizer else None,
                "attendee_user_ids": [owner.user_id] if attendee else [],
                "send_invites": False,
            },
        )
        if cancelled:
            event.status = "cancelled"
        return event.id


def _opening() -> datetime:
    return (datetime.now(UTC) + timedelta(days=1)).replace(
        hour=20, minute=45, second=0, microsecond=0
    )


async def _read(core: Core, owner: Person) -> dict[str, Any]:
    created = await core.http.post(
        f"{V1}/agents/runs",
        json={"agent": "resana.hire_copilot", "playbook": "my_meetings", "locale": "en"},
        headers=owner.auth(),
    )
    assert created.status_code == 201, created.text
    run_id = created.json()["id"]
    done = await _until(core, owner, run_id, {"failed", "succeeded", "awaiting_approval"})
    assert done["status"] == "succeeded"
    assert not done["pending_approvals"]
    assert done["usage"]["model_calls"] == 0
    [call] = await _tool_calls(core, run_id)
    assert call.tool == "core.my_work"
    assert call.status == "executed"
    assert call.tool_class == "read"
    assert call.arguments == {"section": "meetings"}
    return dict(call.result["value"])


async def test_two_people_read_their_own_clock_and_only_their_own_events(
    core: Core, worker: AgentWorker
) -> None:
    first = await _copilot_person(core, "Panel A")
    second = await _copilot_person(core, "Panel B")
    start = _opening()
    participants = [
        (first, "Asia/Tehran", "Printed media"),
        (second, "Europe/Berlin", "Web design"),
    ]
    ids = []
    for person, zone, title in participants:
        ids.append(await _event(core, person, zone, title, start, organizer=False, attendee=True))
        await _event(core, person, zone, "Unrelated meeting", start, organizer=False)
        await _event(core, person, zone, "Cancelled meeting", start, cancelled=True)
        await _event(core, person, zone, "Too far away", start + timedelta(days=8))
    results = await asyncio.gather(_read(core, first), _read(core, second))
    async with core.rt.sessionmaker() as session:
        for (person, zone, title), event_id, result in zip(participants, ids, results, strict=True):
            event = await session.get_one(CalendarEvent, event_id)
            assert event.attendee_user_ids == [person.user_id]
            assert event.starts_at == start
            assert event.status == "confirmed"
            [card] = result["lists"]
            assert card["id"] == "meetings"
            assert card["count"] == 1
            [item] = card["items"]
            assert item["title"] == title
            assert item["timezone"] == zone
            assert item["local_start"] == event.starts_at.astimezone(ZoneInfo(zone)).isoformat()
            assert item["local_end"] == event.ends_at.astimezone(ZoneInfo(zone)).isoformat()
            assert datetime.fromisoformat(item["at"]) == event.starts_at
            assert "private" not in json.dumps(result).lower()


async def test_agenda_history_is_limited_to_the_person_who_requested_it(
    core: Core, worker: AgentWorker
) -> None:
    owner, org, (member,) = await _team(core, "recruiter")
    # Read the personal calendar as the actual Copilot client. The product's
    # default browser session deliberately has no workspace read permission.
    member.token = await authorize(
        core,
        member.browser,
        core.rt.settings.copilot_client_id,
        redirect=f"{core.base_url}/copilot/callback",
    )
    await _event(core, member, "Asia/Tehran", "Panel debrief", _opening())
    fetched = await _read(core, member)
    assert fetched["lists"][0]["items"][0]["title"] == "Panel debrief"
    own = await core.http.get(f"{V1}/agents/runs", headers=member.auth(org))
    assert own.status_code == 200
    (record,) = own.json()["items"]
    run_id = record["id"]
    again = await core.http.post(
        f"{V1}/agents/runs/{run_id}/messages",
        headers=member.auth(org),
        json={"content": "Refresh this list"},
    )
    assert again.status_code == 409
    listed = await core.http.get(f"{V1}/agents/runs", headers=owner.auth(org))
    assert listed.status_code == 200
    assert run_id not in listed.text
    for path in ("agents/runs", "copilot/runs"):
        response = await core.http.get(f"{V1}/{path}/{run_id}", headers=owner.auth(org))
        assert response.status_code == 404
        assert "Panel debrief" not in response.text
    ledger = await core.http.get(f"{V1}/agents/ledger", headers=owner.auth(org))
    assert ledger.status_code == 200
    assert run_id not in ledger.text


async def test_empty_agenda_keeps_its_zero_count(core: Core, worker: AgentWorker) -> None:
    owner = await _copilot_person(core, "Quiet inbox")
    [card] = (await _read(core, owner))["lists"]
    assert card["id"] == "meetings"
    assert card["count"] == 0
    assert card["items"] == []


async def test_autumn_clock_change_keeps_both_offsets(core: Core) -> None:
    owner = await _copilot_person(core, "Daylight panel")
    start = datetime(2026, 10, 25, 0, 45, tzinfo=UTC)
    await _event(core, owner, "Europe/Berlin", "Clock change", start)
    async with core.rt.sessionmaker() as session:
        user = await session.get_one(User, owner.user_id)
        desk = work.Desk(session, user, None, None, "en", start - timedelta(hours=1))
        card = await work.CARDS["meetings"](desk)
        [row] = card.view()["items"]
        assert row["local_start"] == "2026-10-25T02:45:00+02:00"
        assert row["local_end"] == "2026-10-25T02:20:00+01:00"


@pytest.mark.browser
@pytest.mark.skipif(not os.getenv("CORE_TEST_CHROMIUM"), reason="needs Chromium")
async def test_interview_card_switches_clocks_without_another_run(
    core: Core, worker: AgentWorker
) -> None:
    owner = await _copilot_person(core, "Interview team")
    start = _opening()
    for n in range(6):
        await _event(core, owner, "Asia/Tehran", f"Product design {n}", start + timedelta(hours=n))
    writes = []
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        for lang, width in (("en", 1440), ("fa", 375)):
            page = await _page(browser, core, owner)
            await page.set_viewport_size({"width": width, "height": 900})
            page.on(
                "request",
                lambda req: (
                    writes.append(req.url)
                    if req.method == "POST" and "/agents/runs" in req.url
                    else None
                ),
            )
            before = len(writes)
            await page.goto(
                f"{core.base_url}/copilot?playbook=my_meetings&lang={lang}&org={owner.org_id}"
            )
            await expect(page.locator("#cp-playbook")).to_have_value("my_meetings")
            assert len(writes) == before
            await page.locator("#cp-start-button").click()
            agenda = page.locator(".cp-meetings")
            await expect(agenda).to_be_visible(timeout=15000)
            await expect(agenda.locator("li")).to_have_count(5)
            await expect(agenda.locator("li").first).to_contain_text("Product design 0")
            await expect(agenda.locator("li").last).to_contain_text("Product design 4")
            await expect(agenda.locator("a")).to_have_attribute("href", "/account/calendar")
            await expect(agenda.locator(".cp-agenda-total")).to_contain_text(
                "6" if lang == "en" else "۶"
            )
            local = agenda.get_by_role("button", name="Asia/Tehran")
            universal = agenda.get_by_role("button", name="UTC", exact=True)
            await expect(local).to_have_attribute("aria-pressed", "true")
            first_time = agenda.locator("time").first
            await expect(first_time).to_contain_text("00:15" if lang == "en" else "۰۰:۱۵")
            await universal.press("Enter")
            await expect(universal).to_be_focused()
            await expect(universal).to_have_attribute("aria-pressed", "true")
            await expect(first_time).to_contain_text("20:45" if lang == "en" else "۲۰:۴۵")
            another = agenda.locator(".cp-zone-other")
            await another.select_option("Europe/Berlin")
            await expect(local).to_have_attribute("aria-pressed", "false")
            await expect(universal).to_have_attribute("aria-pressed", "false")
            berlin = _opening().astimezone(ZoneInfo("Europe/Berlin")).strftime("%H:%M")
            if lang == "fa":
                berlin = berlin.translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
            await expect(first_time).to_contain_text(berlin)
            await local.press("Space")
            await expect(another).to_have_value("")
            await expect(local).to_have_attribute("aria-pressed", "true")
            await expect(first_time).to_contain_text("00:15" if lang == "en" else "۰۰:۱۵")
            assert len(writes) == before + 1
            heading = agenda.locator("h3")
            await expect(heading).to_be_in_viewport(ratio=0.99)
            assert await agenda.evaluate("el => el.scrollWidth <= el.clientWidth")
            await _capture(page, f"agenda-{lang}-{width}")
            await page.close()
        await browser.close()
