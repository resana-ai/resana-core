"""Calendar contract tests using only synthetic bookings and an in-process HTTP transport."""

import copy
import json
import re
from typing import Any

import httpx
import pytest

from resana_core.providers import google_calendar
from resana_core.providers.google_calendar import CalendarError

pytestmark = pytest.mark.anyio

_WINDOW = {"start": "2026-12-21T10:00:00+03:30", "end": "2026-12-21T11:00:00+03:30"}
_BOOKING = {
    **_WINDOW,
    "calendar_id": "primary",
    "request_id": "vaghtbk_01",
    "summary": "Interview",
    "description": "Booking details",
    "location": "Room 4",
    "time_zone": "UTC",
    "attendees": ["guest@example.test"],
    "meet": False,
}
_EVENTS = "/calendar/v3/calendars/primary/events"
_MEET = "https://meet.google.com/abc-defg-hij"


class Google:
    """Keep the provider's state on duplicate POSTs. A call to GET can complete a conference."""

    def __init__(self) -> None:
        self.calls: list[httpx.Request] = []
        self.event: dict[str, Any] = {}
        self.busy: Any = {"calendars": {"primary": {"busy": []}}}
        self.conference: dict[str, Any] | None = None
        self.delete_status = 204

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        assert request.url.scheme == "https"
        assert request.url.host == "www.googleapis.com"
        assert request.headers["authorization"] == "Bearer synthetic"
        if request.url.path == "/calendar/v3/freeBusy":
            assert request.method == "POST"
            return httpx.Response(200, json=self.busy)
        if request.method == "POST":
            assert request.url.path == _EVENTS
            body = json.loads(request.content)
            if self.event:
                assert body["id"] == self.event["id"]
                return httpx.Response(409, json={"error": {"code": 409}})
            self.event = {**body, "status": "confirmed", "etag": '"rev1"'}
            if "conferenceData" in body:
                self.event["conferenceData"]["createRequest"]["status"] = {"statusCode": "pending"}
            return httpx.Response(200, json=self.event)
        assert request.url.path == _EVENTS + "/" + self.event["id"]
        if request.method == "GET":
            if self.conference is not None:
                self.event["conferenceData"] = self.conference
            return httpx.Response(200, json=self.event)
        assert request.method == "DELETE"
        assert request.headers["If-Match"] == self.event["etag"]
        assert request.url.params["sendUpdates"] == "none"
        return httpx.Response(self.delete_status)

    async def run(
        self,
        operation: str,
        args: dict[str, Any],
        *,
        connection: str = "connection-a",
    ) -> dict[str, Any]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(self.handle)) as http:
            return await google_calendar.action(
                http, "synthetic", operation, args, connection_id=connection
            )


async def test_busy_strips_provider_data_and_converts_to_utc() -> None:
    provider = Google()
    provider.busy = {
        "calendars": {
            "primary": {"busy": [{**_WINDOW, "private": "hidden"}]},
            "unrelated": {"busy": [_WINDOW]},
        },
        "unrelated": "hidden",
    }
    result = await provider.run("free_busy", {**_WINDOW, "calendars": ["primary"]})
    start = "2026-12-21T06:30:00+00:00"
    end = "2026-12-21T07:30:00+00:00"
    assert result == {"calendars": {"primary": {"busy": [{"start": start, "end": end}]}}}
    assert json.loads(provider.calls[0].content) == {
        "timeMin": start,
        "timeMax": end,
        "timeZone": "UTC",
        "items": [{"id": "primary"}],
    }


@pytest.mark.parametrize(
    "calendar",
    [
        {},
        {"busy": "invalid"},
        {"busy": [None]},
        {"busy": [{"start": "2026-12-21", "end": "2026-12-22"}]},
        {"busy": [{"start": _WINDOW["end"], "end": _WINDOW["start"]}]},
        {"busy": [], "errors": [{"reason": "notFound"}]},
    ],
)
async def test_busy_failure_never_means_available(calendar: dict[str, Any]) -> None:
    provider = Google()
    provider.busy = {"calendars": {"primary": calendar}}
    with pytest.raises(CalendarError, match="google_") as caught:
        await provider.run("free_busy", _WINDOW)
    assert caught.value.status >= 500


@pytest.mark.parametrize(
    ("operation", "args"),
    [
        ("free_busy", {**_WINDOW, "calendars": ["primary", "other"]}),
        ("free_busy", {**_WINDOW, "start": "2026-12-21T10:00:00"}),
        ("free_busy", {**_WINDOW, "start": _WINDOW["end"]}),
        ("create_event", {**_BOOKING, "request_id": ""}),
        ("create_event", {**_BOOKING, "summary": "bad\x00name"}),
        ("create_event", {**_BOOKING, "calendar_id": "other"}),
        ("create_event", {**_BOOKING, "meet": "false"}),
        ("cancel_event", {"event_id": "../../other"}),
        ("cancel_event", {"calendar_id": "other"}),
        ("list_events", {}),
    ],
)
async def test_reject_invalid_requests_before_contacting_google(
    operation: str, args: dict[str, Any]
) -> None:
    provider = Google()
    with pytest.raises(CalendarError) as caught:
        await provider.run(operation, args)
    assert caught.value.status in (409, 422)
    assert not provider.calls


async def test_replay_uses_same_private_id_without_inviting_guests() -> None:
    provider = Google()
    args = {**_BOOKING, "sendUpdates": "all", "attachments": [{"title": "unexpected"}]}
    result = await provider.run("create_event", args)
    assert result == {"event_id": provider.event["id"], "meet_link": None}
    assert re.fullmatch("[a-v0-9]{5,1024}", result["event_id"])
    created = provider.calls[0]
    assert created.url.params["sendUpdates"] == "none"
    assert "conferenceDataVersion" not in created.url.params
    assert b"guest@example.test" not in created.content
    assert b"connection-a" not in created.content
    assert b"vaghtbk_01" not in created.content
    assert not {"attendees", "attachments", "sendUpdates"} & provider.event.keys()
    assert provider.event["visibility"] == "private"
    assert provider.event["reminders"] == {"useDefault": False}
    assert provider.event["start"] == {"dateTime": "2026-12-21T06:30:00+00:00", "timeZone": "UTC"}
    replay = await provider.run("create_event", {**args, "start": "2026-12-21T06:30:00Z"})
    assert replay == result
    assert [call.method for call in provider.calls] == ["POST", "POST", "GET"]
    other = await Google().run("create_event", args, connection="connection-b")
    assert other["event_id"] != result["event_id"]


@pytest.mark.parametrize("field", ["summary", "location", "description", "meet"])
async def test_reusing_a_booking_key_for_different_data_fails(field: str) -> None:
    provider = Google()
    await provider.run("create_event", _BOOKING)
    with pytest.raises(CalendarError, match="google_request_reused") as caught:
        await provider.run("create_event", {**_BOOKING, field: True if field == "meet" else "new"})
    assert caught.value.status == 409


async def test_replay_cannot_resurrect_a_cancelled_or_moved_booking() -> None:
    provider = Google()
    await provider.run("create_event", _BOOKING)
    provider.event["start"]["dateTime"] = "2026-12-21T08:00:00Z"
    with pytest.raises(CalendarError, match="google_event_changed"):
        await provider.run("create_event", _BOOKING)
    provider.event["status"] = "cancelled"
    with pytest.raises(CalendarError, match="google_event_changed"):
        await provider.run("create_event", _BOOKING)


async def test_meet_is_polled_before_returning_only_a_video_link(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(google_calendar, "_POLL_DELAYS", (0.0,))
    provider = Google()
    provider.conference = {
        "createRequest": {"status": {"statusCode": "success"}},
        "conferenceSolution": {"key": {"type": "hangoutsMeet"}},
        "entryPoints": [
            {"entryPointType": "phone", "uri": "tel:1234"},
            {"entryPointType": "video", "uri": _MEET},
        ],
    }
    result = await provider.run("create_event", {**_BOOKING, "meet": True})
    assert [call.method for call in provider.calls] == ["POST", "GET"]
    create = provider.calls[0]
    assert create.url.params["conferenceDataVersion"] == "1"
    assert json.loads(create.content)["conferenceData"]["createRequest"] == {
        "requestId": result["event_id"],
        "conferenceSolutionKey": {"type": "hangoutsMeet"},
    }
    assert result == {"event_id": provider.event["id"], "meet_link": _MEET}


async def test_meet_pending_can_be_retried_without_an_extra_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(google_calendar, "_POLL_DELAYS", (0.0, 0.0))
    provider = Google()
    args = {**_BOOKING, "meet": True}
    with pytest.raises(CalendarError, match="google_meet_pending") as pending:
        await provider.run("create_event", args)
    assert pending.value.status == 503
    assert [req.method for req in provider.calls] == ["POST", "GET", "GET"]
    provider.event["hangoutLink"] = _MEET
    provider.event["conferenceData"]["createRequest"]["status"]["statusCode"] = "success"
    result = await provider.run("create_event", args)
    assert result == {"event_id": provider.event["id"], "meet_link": _MEET}


@pytest.mark.parametrize(
    "conference",
    [
        {"createRequest": {"status": {"statusCode": "failure"}}},
        {"createRequest": {"requestId": "from-another-booking"}},
        {"entryPoints": [{"entryPointType": "video", "uri": _MEET + "?redirect=x"}]},
        {"entryPoints": [{"entryPointType": "video", "uri": "https://meet.google.com.example/"}]},
    ],
)
async def test_meet_rejects_an_invalid_or_foreign_conference(
    monkeypatch: pytest.MonkeyPatch, conference: dict[str, Any]
) -> None:
    monkeypatch.setattr(google_calendar, "_POLL_DELAYS", (0.0,))
    provider = Google()
    provider.conference = conference
    with pytest.raises(CalendarError) as caught:
        await provider.run("create_event", {**_BOOKING, "meet": True})
    assert caught.value.status in (409, 502)


@pytest.mark.parametrize("status", [204, 404, 410])
async def test_cancel_is_conditional_and_repeatable(status: int) -> None:
    provider = Google()
    result = await provider.run("create_event", _BOOKING)
    args = {"calendar_id": "primary", "event_id": result["event_id"]}
    provider.delete_status = status
    assert await provider.run("cancel_event", args) == {"cancelled": True}
    assert [req.method for req in provider.calls] == ["POST", "GET", "DELETE"]
    provider.event = {"id": result["event_id"], "status": "cancelled"}
    assert await provider.run("cancel_event", args) == {"cancelled": True}
    assert provider.calls[-1].method == "GET"


async def test_cancel_does_not_delete_changed_events_or_foreign_bookings() -> None:
    provider = Google()
    args = await provider.run("create_event", _BOOKING)
    original = copy.deepcopy(provider.event)
    with pytest.raises(CalendarError, match="not_owned"):
        await provider.run("cancel_event", args, connection="other")
    assert len(provider.calls) == 1
    for patch in (
        {"extendedProperties": {}},
        {"etag": "*"},
        {"recurrence": ["RRULE:FREQ=DAILY"]},
        {"attendees": [{"self": False}]},
        {"attendeesOmitted": True},
    ):
        provider.event = {**original, **patch}
        with pytest.raises(CalendarError):
            await provider.run("cancel_event", args)
    provider.event = original
    provider.event["extendedProperties"]["private"]["rsVaght"] = "forged"
    with pytest.raises(CalendarError, match="not_owned"):
        await provider.run("cancel_event", args)
    assert all(req.method != "DELETE" for req in provider.calls)


async def test_concurrent_change_is_not_a_successful_cancel() -> None:
    provider = Google()
    args = await provider.run("create_event", _BOOKING)
    provider.delete_status = 412
    with pytest.raises(CalendarError, match="conflict") as caught:
        await provider.run("cancel_event", args)
    assert caught.value.status == 412


@pytest.mark.parametrize("status", [200, 302, 401, 403, 404, 410, 429, 503])
async def test_provider_errors_are_redacted_and_redirects_are_never_followed(status: int) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "www.googleapis.com"
        return httpx.Response(
            status,
            headers={"Location": "https://elsewhere.example/"},
            text="sensitive upstream error",
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handle), follow_redirects=True
    ) as http:
        with pytest.raises(CalendarError) as caught:
            await google_calendar.action(http, "synthetic", "free_busy", _WINDOW, connection_id="a")
    assert caught.value.status == {200: 502, 302: 503, 404: 503, 410: 503}.get(status, status)
    assert "sensitive" not in str(caught.value)
    assert "synthetic" not in caught.value.code


async def test_transport_timeout_never_discloses_provider_details() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("sensitive upstream error", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        with pytest.raises(CalendarError, match="google_calendar_unavailable") as caught:
            await google_calendar.action(http, "synthetic", "free_busy", _WINDOW, connection_id="a")
    assert caught.value.status == 503
    assert "sensitive" not in str(caught.value)


@pytest.mark.parametrize("status", [404, 410])
async def test_missing_event_is_a_safe_cancel_but_never_disconnects_a_retry(status: int) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.method != "DELETE"
        return httpx.Response(409 if request.method == "POST" else status)

    original = await Google().run("create_event", _BOOKING)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        with pytest.raises(CalendarError, match="google_calendar_unavailable") as caught:
            await google_calendar.action(
                http, "synthetic", "create_event", _BOOKING, connection_id="connection-a"
            )
        assert caught.value.status == 503
        assert await google_calendar.action(
            http, "synthetic", "cancel_event", original, connection_id="connection-a"
        ) == {"cancelled": True}


async def test_cancel_by_request_after_lost_insert_response() -> None:
    provider = Google()
    await provider.run("create_event", _BOOKING)
    args = {"request_id": _BOOKING["request_id"]}
    with pytest.raises(CalendarError, match="conflict"):
        await provider.run("cancel_event", {**args, "event_id": "other"})
    assert len(provider.calls) == 1
    assert await provider.run("cancel_event", args) == {"cancelled": True}
    assert [r.method for r in provider.calls] == ["POST", "GET", "DELETE"]
    assert provider.calls[-1].url.path.endswith("/" + provider.event["id"])
