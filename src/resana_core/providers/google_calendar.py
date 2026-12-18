"""Google Calendar v3 transport for a host's primary calendar.

Core owns OAuth, token renewal and connection authorization. Vaght owns guest communications.
Only free/busy times or a booking's event ID and optional Meet URL leave this module.
"""

import asyncio
import json
import re
from datetime import UTC, datetime
from typing import Any

import httpx

from resana_core import crypto

_API = "https://www.googleapis.com/calendar/v3"
_EVENTS = f"{_API}/calendars/primary/events"
# A field mask prevents retrieving descriptions, contacts and unrelated event metadata.
_EVENT_FIELDS = (
    "id,status,etag,extendedProperties/private,start/dateTime,end/dateTime,"
    "recurringEventId,recurrence,attendees(self),attendeesOmitted"
)
_MEET_FIELDS = (
    ",hangoutLink,conferenceData(createRequest(requestId,status/statusCode),"
    "entryPoints(entryPointType,uri),conferenceSolution/key/type)"
)
_MEET = re.compile(r"https://meet\.google\.com/[a-z]{3}-[a-z]{4}-[a-z]{3}")
_POLL_DELAYS = (0.15, 0.35, 0.65)
_OWNERSHIP = "vaght-google-calendar-v1"


class CalendarError(Exception):
    """Safe to expose to the connector layer. Never include Google payloads or credentials."""

    def __init__(self, code: str, status: int) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


def _object(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise CalendarError("google_invalid_response", 502)
    return value


def _timestamp(value: Any, *, upstream: bool = False) -> datetime:
    if isinstance(value, str) and len(value) <= 48 and "T" in value:
        try:
            dt = datetime.fromisoformat(value)
            if dt.tzinfo is not None:
                return dt.astimezone(UTC)
        except OverflowError, ValueError:
            pass
    if upstream:
        raise CalendarError("google_invalid_response", 502)
    raise CalendarError("invalid_calendar_time", 422)


def _interval(data: dict[str, Any], *, upstream: bool = False) -> tuple[str, str]:
    start = _timestamp(data.get("start"), upstream=upstream)
    end = _timestamp(data.get("end"), upstream=upstream)
    if end <= start:
        if upstream:
            raise CalendarError("google_invalid_response", 502)
        raise CalendarError("invalid_calendar_range", 422)
    return start.isoformat(), end.isoformat()


def _text(value: Any, limit: int, *, required: bool = False) -> str:
    if (
        not isinstance(value, str)
        or len(value) > limit
        or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]", value)
        or (required and not value.strip())
    ):
        raise CalendarError("invalid_calendar_argument", 422)
    return value


def _digest(*parts: Any) -> str:
    return crypto.token_hash(json.dumps(parts, sort_keys=True, separators=(",", ":")))


def _prefix(connection_id: str) -> str:
    # Google accepts only lowercase base32hex digits. Bind the namespace to this connection.
    return "resana1" + _digest(connection_id)[:16]


def _ownership(connection_id: str, event_id: str, fingerprint: str) -> str:
    return json.dumps([connection_id, event_id, fingerprint])


def _booking_id(connection_id: str, request: Any) -> str:
    request_id = _text(request, 256, required=True)
    return _prefix(connection_id) + _digest(connection_id, request_id)[:40]


def _cancel_target(args: dict[str, Any], connection_id: str) -> Any:
    # A timed-out insert can leave Vaght without Google's response. Reconstruct
    # the same ID and still require the signed ownership proof and ETag.
    event_id = args.get("event_id")
    if "request_id" in args:
        recovered = _booking_id(connection_id, args["request_id"])
        if event_id is not None and event_id != recovered:
            raise CalendarError("google_event_conflict", 409)
        event_id = recovered
    return event_id


def _new_event(args: dict[str, Any], connection_id: str) -> dict[str, Any]:
    start, end = _interval(args)
    event_id = _booking_id(connection_id, args.get("request_id"))
    meet = args.get("meet", False)
    if not isinstance(meet, bool):
        raise CalendarError("invalid_calendar_argument", 422)
    # Allowlist writable fields. Never forward attendees, attachments, reminders or invite flags.
    body: dict[str, Any] = {
        "id": event_id,
        "summary": _text(args.get("summary"), 1024, required=True),
        "description": _text(args.get("description", ""), 8192),
        "location": _text(args.get("location", ""), 1024),
        "start": {"dateTime": start, "timeZone": "UTC"},
        "end": {"dateTime": end, "timeZone": "UTC"},
        "visibility": "private",
        "reminders": {"useDefault": False},
    }
    if meet:
        body["conferenceData"] = {
            "createRequest": {
                "requestId": event_id,
                "conferenceSolutionKey": {"type": "hangoutsMeet"},
            }
        }
    fingerprint = _digest(body)
    proof = crypto.mac(_ownership(connection_id, event_id, fingerprint), purpose=_OWNERSHIP)
    body["extendedProperties"] = {"private": {"rsVaght": proof, "rsBooking": fingerprint}}
    return body


def _check_event(
    event: dict[str, Any],
    connection_id: str,
    event_id: str,
    *,
    expected: dict[str, Any] | None = None,
) -> None:
    private = _object(_object(event.get("extendedProperties", {})).get("private", {}))
    proof = private.get("rsVaght")
    fingerprint = private.get("rsBooking")
    if (
        event.get("id") != event_id
        or not isinstance(proof, str)
        or not proof.isascii()
        or not isinstance(fingerprint, str)
        or not crypto.mac_ok(
            _ownership(connection_id, event_id, fingerprint), proof, purpose=_OWNERSHIP
        )
    ):
        raise CalendarError("google_event_not_owned", 409)
    # Someone may have repurposed a booking, made it recurring, or added guests in Calendar.
    guests = event.get("attendees", [])
    if (
        event.get("status") != "confirmed"
        or event.get("recurrence")
        or event.get("recurringEventId")
        or event.get("attendeesOmitted")
        or not isinstance(guests, list)
        or any(_object(guest).get("self") is not True for guest in guests)
    ):
        raise CalendarError("google_event_changed", 409)
    if expected is not None:
        if fingerprint != expected["extendedProperties"]["private"]["rsBooking"]:
            raise CalendarError("google_request_reused", 409)
        for key in ("start", "end"):
            actual = _object(event.get(key, {})).get("dateTime")
            if not actual or _timestamp(actual, upstream=True) != _timestamp(
                expected[key]["dateTime"]
            ):
                raise CalendarError("google_event_changed", 409)


def _etag(event: dict[str, Any]) -> str:
    """Only the strong, quoted ETag for this specific version can authorize a delete."""
    etag = event.get("etag")
    if not isinstance(etag, str) or not re.fullmatch(r'"[\x21\x23-\x7e]+"', etag):
        raise CalendarError("google_invalid_response", 502)
    return etag


def _meet_link(event: dict[str, Any]) -> str | None:
    data = _object(event.get("conferenceData", {}))
    request = _object(data.get("createRequest", {}))
    status = _object(request.get("status", {})).get("statusCode")
    solution = _object(_object(data.get("conferenceSolution", {})).get("key", {}))
    if (
        request.get("requestId", event["id"]) != event["id"]
        or solution.get("type", "hangoutsMeet") != "hangoutsMeet"
    ):
        raise CalendarError("google_event_changed", 409)
    if status == "pending":
        return None
    if status not in (None, "success"):
        raise CalendarError("google_meet_failed", 502)
    points = data.get("entryPoints", [])
    if not isinstance(points, list):
        raise CalendarError("google_invalid_response", 502)
    links = [event.get("hangoutLink")]
    links.extend(p.get("uri") for p in points if _object(p).get("entryPointType") == "video")
    for link in links:
        if isinstance(link, str) and _MEET.fullmatch(link):
            return link
    if any(links) or status == "success":
        raise CalendarError("google_invalid_meet_link", 502)
    return None


class _Google:
    def __init__(self, http: httpx.AsyncClient, token: str, connection_id: str) -> None:
        self.http = http
        self.token = token
        self.connection = connection_id

    async def request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, str] | None = None,
        body: dict[str, Any] | None = None,
        etag: str | None = None,
    ) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self.token}"}
        if etag:
            headers["If-Match"] = etag
        try:
            response = await self.http.request(
                method, url, headers=headers, params=params, json=body, follow_redirects=False
            )
        except httpx.HTTPError:
            raise CalendarError("google_calendar_unavailable", 503) from None
        status = response.status_code
        if status == 401:
            raise CalendarError("google_token_expired", 401)
        if not response.is_success:
            if status in (404, 410):
                raise CalendarError("google_event_missing", status)
            if status in (409, 412):
                raise CalendarError("google_event_conflict", status)
            if status in (400, 403, 429):
                raise CalendarError("google_calendar_refused", status)
            raise CalendarError("google_calendar_unavailable", 503)
        if method == "DELETE":
            return {}
        try:
            return _object(response.json())
        except ValueError:
            raise CalendarError("google_invalid_response", 502) from None

    async def free_busy(self, args: dict[str, Any]) -> dict[str, Any]:
        start, end = _interval(args)
        result = await self.request(
            "POST",
            f"{_API}/freeBusy",
            body={
                "timeMin": start,
                "timeMax": end,
                "timeZone": "UTC",
                "items": [{"id": "primary"}],
            },
        )
        calendar = _object(_object(result.get("calendars")).get("primary"))
        # Google can return HTTP 200 and a per-calendar error. Never turn that into availability.
        if calendar.get("errors") or not isinstance(calendar.get("busy"), list):
            raise CalendarError("google_busy_unavailable", 503)
        busy = []
        for item in calendar["busy"]:
            lo, hi = _interval(_object(item), upstream=True)
            busy.append({"start": lo, "end": hi})
        return {"calendars": {"primary": {"busy": busy}}}

    async def create(self, args: dict[str, Any]) -> dict[str, Any]:
        body = _new_event(args, self.connection)
        event_id = body["id"]
        meet = "conferenceData" in body
        fields = _EVENT_FIELDS + (_MEET_FIELDS if meet else "")
        params = {"fields": fields, "sendUpdates": "none"}
        if meet:
            params["conferenceDataVersion"] = "1"
        try:
            event = await self.request("POST", _EVENTS, params=params, body=body)
        except CalendarError as error:
            if error.status != 409:
                raise
            event = await self.request("GET", f"{_EVENTS}/{event_id}", params={"fields": fields})
        _check_event(event, self.connection, event_id, expected=body)
        if not meet:
            return {"event_id": event_id, "meet_link": None}
        for delay in _POLL_DELAYS:
            if link := _meet_link(event):
                return {"event_id": event_id, "meet_link": link}
            await asyncio.sleep(delay)
            event = await self.request("GET", f"{_EVENTS}/{event_id}", params={"fields": fields})
            _check_event(event, self.connection, event_id, expected=body)
        if link := _meet_link(event):
            return {"event_id": event_id, "meet_link": link}
        raise CalendarError("google_meet_pending", 503)

    async def cancel(self, event_id: Any) -> dict[str, Any]:
        pattern = _prefix(self.connection) + r"[a-f0-9]{40}"
        if not isinstance(event_id, str) or not re.fullmatch(pattern, event_id):
            raise CalendarError("google_event_not_owned", 409)
        url = f"{_EVENTS}/{event_id}"
        try:
            event = await self.request("GET", url, params={"fields": _EVENT_FIELDS})
            if event.get("status") == "cancelled" and event.get("id") == event_id:
                return {"cancelled": True}
            _check_event(event, self.connection, event_id)
            await self.request("DELETE", url, params={"sendUpdates": "none"}, etag=_etag(event))
        except CalendarError as error:
            if error.status not in (404, 410):
                raise
        return {"cancelled": True}


async def action(
    http: httpx.AsyncClient,
    access_token: str,
    operation: str,
    args: dict[str, Any],
    *,
    connection_id: str,
) -> dict[str, Any]:
    """Dispatch a Vaght action. The caller can refresh once on 401 and retry the same arguments."""
    if not access_token or not access_token.isascii() or not access_token.isprintable():
        raise CalendarError("google_token_invalid", 401)
    if not connection_id or not connection_id.strip():
        raise CalendarError("invalid_calendar_connection", 422)
    calendars = args.get("calendars", ["primary"])
    if args.get("calendar_id", "primary") != "primary" or calendars != ["primary"]:
        raise CalendarError("google_primary_only", 422)
    google = _Google(http, access_token, connection_id)
    try:
        # Stay inside Vaght's default five-second request budget even while polling Meet.
        async with asyncio.timeout(4):
            if operation == "free_busy":
                return await google.free_busy(args)
            if operation == "create_event":
                return await google.create(args)
            if operation == "cancel_event":
                return await google.cancel(_cancel_target(args, connection_id))
    except CalendarError as error:
        # Vaght treats a 404 from Core as a revoked connection. A provider may also return
        # 404 or 410 for an individual event while the account remains connected.
        if error.status in (404, 410):
            raise CalendarError("google_calendar_unavailable", 503) from None
        raise
    except TimeoutError:
        raise CalendarError("google_calendar_timeout", 503) from None
    raise CalendarError("unsupported_calendar_operation", 422)
