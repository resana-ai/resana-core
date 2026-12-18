"""Zoom Server-to-Server OAuth and scheduled meetings. No participant data leaves Vaght."""

import re
from typing import Any

import httpx

from resana_core.errors import ProblemError, conflict
from resana_core.settings import ZoomAccount

_BASE = "https://api.zoom.us/v2"
_TOKEN = "https://zoom.us/oauth/token"  # noqa: S105
_JOIN = re.compile(
    r"https://(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)*zoom\.us/j/([0-9]{9,11})/?(?:\?pwd=[A-Za-z0-9._~-]{1,160})?"
)


def problem() -> ProblemError:
    return ProblemError(503, "zoom_unavailable", "Zoom could not complete the request")


async def _request(http: httpx.AsyncClient, method: str, url: str, **kwargs: Any) -> dict[str, Any]:
    try:
        response = await http.request(method, url, follow_redirects=False, timeout=5, **kwargs)
    except httpx.HTTPError:
        raise problem() from None
    if method == "DELETE" and response.status_code == 204:
        return {}
    if response.status_code == 429:
        raise ProblemError(503, "zoom_busy", "Retry after Zoom's rate limit resets")
    if response.status_code in (401, 403):
        raise ProblemError(503, "zoom_access", "Check the Zoom account and application permissions")
    if len(response.content) > 1_000_000:
        raise problem()
    try:
        answer = response.json()
    except ValueError:
        raise problem() from None
    if not isinstance(answer, dict):
        raise problem()
    if method == "DELETE" and response.status_code == 404 and answer.get("code") == 3001:
        return {}
    if not response.is_success:
        raise problem()
    return answer


def public_info(result: dict[str, Any], host: str, topic: str) -> dict[str, str]:
    number = str(result.get("id", ""))
    url = result.get("join_url")
    found = _JOIN.fullmatch(url) if isinstance(url, str) else None
    if (
        not found
        or found.group(1) != number
        or result.get("host_id") != host
        or result.get("topic") != topic
        or result.get("type") != 2
    ):
        raise ProblemError(502, "zoom_response", "Zoom returned an unexpected meeting")
    return {"meeting_id": number, "join_url": str(url)}


class Meetings:
    def __init__(self, http: httpx.AsyncClient, account: ZoomAccount, host: str):
        self.http = http
        self.account = account
        self.host = host
        self.url = f"{_BASE}/users/{host}/meetings"
        self.headers: dict[str, str] = {}

    async def authorize(self) -> None:
        data = await _request(
            self.http,
            "POST",
            _TOKEN,
            auth=httpx.BasicAuth(
                self.account.client_id, self.account.client_secret.get_secret_value()
            ),
            data={"grant_type": "account_credentials", "account_id": self.account.account_id},
        )
        token = data.get("access_token")
        if (
            not isinstance(token, str)
            or not token
            or not token.isascii()
            or not token.isprintable()
        ):
            raise problem()
        self.headers = {"Authorization": "Bearer " + token}

    async def create(self, topic: str, start: str, duration: int) -> dict[str, str]:
        body = {
            "topic": topic,
            "start_time": start,
            "timezone": "UTC",
            "type": 2,
            "duration": duration,
            "default_password": True,
            "settings": {
                "waiting_room": True,
                "use_pmi": False,
                "join_before_host": False,
                "auto_recording": "none",
                "participant_video": False,
                "meeting_invitees": [],
            },
        }
        data = await _request(self.http, "POST", self.url, headers=self.headers, json=body)
        return public_info(data, self.host, topic)

    async def recover(self, topic: str) -> dict[str, str]:
        # An interrupted POST might already have created the meeting. Search by this
        # private random marker instead of resubmitting a non-idempotent vendor POST.
        params = {"type": "scheduled", "page_size": "100"}
        matches: list[str] = []
        for _ in range(5):
            data = await _request(self.http, "GET", self.url, headers=self.headers, params=params)
            items = data.get("meetings")
            if not isinstance(items, list):
                raise problem()
            matches.extend(
                str(row.get("id", ""))
                for row in items
                if isinstance(row, dict) and row.get("topic") == topic
            )
            cursor = data.get("next_page_token")
            if not cursor:
                break
            if not isinstance(cursor, str):
                raise problem()
            params["next_page_token"] = cursor
        else:
            raise problem()
        if not matches:
            raise ProblemError(
                503,
                "zoom_pending",
                "Meeting status is uncertain. Check the host account before retrying.",
            )
        if len(matches) != 1 or not re.fullmatch(r"[0-9]{9,11}", matches[0]):
            raise conflict("Zoom meeting identity is ambiguous")
        detail = await _request(
            self.http, "GET", f"{_BASE}/meetings/{matches[0]}", headers=self.headers
        )
        info = public_info(detail, self.host, topic)
        if info["meeting_id"] != matches[0]:
            raise conflict("Unexpected Zoom meeting id")
        return info

    async def cancel(self, meeting_id: str) -> None:
        if not re.fullmatch(r"[0-9]{9,11}", meeting_id):
            raise conflict("Invalid Zoom meeting id")
        await _request(
            self.http,
            "DELETE",
            f"{_BASE}/meetings/{meeting_id}",
            headers=self.headers,
            params={"schedule_for_reminder": "false", "cancel_meeting_reminder": "false"},
        )
