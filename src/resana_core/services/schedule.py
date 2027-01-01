"""One shape for everything a person or an org schedules: which days, at what local time."""

import re
from datetime import UTC, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from resana_core.errors import invalid
from resana_core.kit.text import to_ascii_digits

DAYS = ("sat", "sun", "mon", "tue", "wed", "thu", "fri")
_WEEKDAY = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")  # datetime.weekday()
CLOCK = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")


def zone(name: str | None, default: str = "Asia/Tehran") -> ZoneInfo:
    try:
        return ZoneInfo(name or default)
    except ZoneInfoNotFoundError, ValueError:
        return ZoneInfo(default)


def clean(raw: Any, *, field: str = "schedule") -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise invalid("a schedule needs days and a time", field=field)
    given = raw.get("days")
    picked = {str(d) for d in given} if isinstance(given, list) else set()
    days = [d for d in DAYS if d in picked]
    at = to_ascii_digits(str(raw.get("at") or ""))
    if not days or picked - set(DAYS):
        raise invalid("choose at least one day of the week", field=f"{field}.days")
    if not CLOCK.fullmatch(at):
        raise invalid("the time must be HH:MM", field=f"{field}.at")
    return {"days": days, "at": at}


def next_after(schedule: dict[str, Any], now: datetime, tz: str | None) -> datetime:
    """The first moment after ``now`` the schedule names, as people of that time zone read it."""
    where = zone(tz)
    clock = time.fromisoformat(to_ascii_digits(schedule["at"]))
    local = now.astimezone(where)
    for ahead in range(8):
        day = local.date() + timedelta(days=ahead)
        if _WEEKDAY[day.weekday()] not in schedule["days"]:
            continue
        moment = datetime.combine(day, clock, tzinfo=where).astimezone(UTC)
        if moment > now:
            return moment
    raise invalid("the schedule never runs", field="schedule")


def upcoming(schedule: dict[str, Any], now: datetime, tz: str | None, count: int) -> list[datetime]:
    out: list[datetime] = []
    for _ in range(count):
        now = next_after(schedule, now, tz)
        out.append(now)
    return out
