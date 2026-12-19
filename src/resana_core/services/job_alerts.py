"""Saved job searches and where their news goes: the inbox, e-mail, Telegram or Bale.

A new alert starts from what the search shows now, so the first message is about jobs that
appeared later. Quiet hours and the person's own notice rules apply as to any other notice.
Telegram and Bale need a chat with Core's own bot that the person linked (:mod:`.person_chats`).
"""

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core.errors import ProblemError, invalid, not_found
from resana_core.i18n import Translator
from resana_core.kit.ids import new_id
from resana_core.models import SavedSearch, User
from resana_core.services import job_search, notify, person_chats, schedule

if TYPE_CHECKING:
    from resana_core.runtime import Runtime

log = structlog.get_logger(__name__)

CHANNELS: Final = ("in_app", "email", "telegram", "bale")
BOTS: Final = person_chats.CHATS
MAX_SAVED = 20
AT_ONCE = timedelta(minutes=30)  # how often "at once" looks; feeds change once an hour or less
KEEP_SEEN = 1500  # per source


async def saved(session: AsyncSession, user_id: str) -> list[SavedSearch]:
    rows = await session.scalars(
        select(SavedSearch).where(SavedSearch.user_id == user_id).order_by(SavedSearch.created_at)
    )
    return list(rows)


async def mine(session: AsyncSession, user_id: str, search_id: str) -> SavedSearch:
    row = await session.get(SavedSearch, search_id)
    if row is None or row.user_id != user_id:
        raise not_found("saved search")
    return row


def view(row: SavedSearch) -> dict[str, Any]:
    return {
        "id": row.id,
        "name": row.name,
        "query": row.query,
        "channels": row.channels,
        "schedule": row.schedule or None,
        "enabled": row.enabled,
        "next_at": row.next_at.isoformat() if row.next_at else None,
        "last_at": row.last_at.isoformat() if row.last_at else None,
        "last_new": row.last_new,
        "last_error": row.last_error,
    }


def _next(row: SavedSearch, user: User, now: datetime) -> datetime | None:
    if not row.enabled:
        return None
    if not row.schedule:
        return now + AT_ONCE
    return schedule.next_after(row.schedule, now, user.timezone)


async def save(
    session: AsyncSession,
    rt: Runtime,
    *,
    user: User,
    raw: dict[str, Any],
    row_id: str | None = None,
) -> SavedSearch:
    name = " ".join(str(raw.get("name") or "").split())
    if not 2 <= len(name) <= 120:
        raise invalid("use 2 to 120 characters", field="name")
    query = job_search.clean(dict(raw.get("query") or {}))
    if not (query["q"] or query["company"]):
        raise invalid("a saved search needs a job title, a skill or a company", field="q")
    asked = {str(c) for c in raw.get("channels") or []}
    channels = [c for c in CHANNELS if c in asked]
    if not channels or asked - set(CHANNELS):
        raise invalid("choose where the alert goes", field="channels")
    linked = await person_chats.chats(session, user.id)
    if missing := [c for c in channels if c in BOTS and not linked.get(c)]:
        raise invalid(f"link your {missing[0].title()} chat first", field="channels")
    if "email" in channels and user.email_verified_at is None:
        raise invalid("confirm your e-mail address first", field="channels")
    timing = schedule.clean(raw["schedule"]) if raw.get("schedule") else {}
    now = datetime.now(UTC)
    if row_id is None:
        count = await session.scalar(
            select(func.count()).select_from(SavedSearch).where(SavedSearch.user_id == user.id)
        )
        if (count or 0) >= MAX_SAVED:
            raise invalid(f"at most {MAX_SAVED} saved searches", field="name")
        row = SavedSearch(id=new_id("srch"), user_id=user.id, enabled=True, seen={}, query={})
    else:
        row = await mine(session, user.id, row_id)
    if row.query != query:
        row.seen = _seen({}, await _found(session, rt, user.id, query), baseline=True)
    row.name, row.query, row.channels, row.schedule = name, query, list(channels), timing
    if raw.get("enabled") is not None:
        row.enabled = raw["enabled"] is True
    row.next_at, row.last_error = _next(row, user, now), None
    session.add(row)  # only now: the search above reads the database, a half-filled row must not go
    return row


async def leave(session: AsyncSession, *, user_id: str, channel: str) -> None:
    """A chat was unlinked: no alert goes there, and none is left without a place to go."""
    for one in await saved(session, user_id):
        if channel in one.channels:
            one.channels = [c for c in one.channels if c != channel] or ["in_app"]


async def switch(session: AsyncSession, *, user: User, search_id: str, on: bool) -> SavedSearch:
    row = await mine(session, user.id, search_id)
    row.enabled, row.last_error = on, None
    row.next_at = _next(row, user, datetime.now(UTC))
    return row


async def _found(
    session: AsyncSession, rt: Runtime, user_id: str, query: dict[str, Any]
) -> dict[str, Any]:
    return await job_search.search(session, rt, query, user_id=user_id, limit=1000)


def _answered(found: dict[str, Any]) -> set[str]:
    """Sources that have given an answer: only those can say that a job is new. Two boards of
    one source count together and only when both answered."""
    good = {s["id"] for s in found["sources"] if s["state"] in ("ok", "no_results")}
    return good - {s["id"] for s in found["sources"] if s["state"] == "waiting"}


def _seen(
    before: dict[str, list[str]], found: dict[str, Any], *, baseline: bool = False
) -> dict[str, list[str]]:
    ids: dict[str, list[str]] = {s: [] for s in _answered(found)}
    for item in found["items"]:
        for ref in item["sources"]:
            if ref["source"] in ids:
                ids[ref["source"]].append(ref["id"])
    if baseline:
        return ids
    return {
        **before,
        **{
            s: list(dict.fromkeys([*now, *before.get(s, [])]))[:KEEP_SEEN] for s, now in ids.items()
        },
    }


def fresh(seen: dict[str, list[str]], found: dict[str, Any]) -> list[dict[str, Any]]:
    """Jobs none of whose postings were seen. A source that answers for the first time only sets
    its starting point, so linking a new board does not announce everything on it."""
    known = {s: set(ids) for s, ids in seen.items()}
    return [
        item
        for item in found["items"]
        if all(r["source"] in known and r["id"] not in known[r["source"]] for r in item["sources"])
    ]


async def run(rt: Runtime, search_id: str) -> int | None:
    """Look once for a saved search and tell its person about new jobs."""
    async with rt.sessionmaker() as session:
        row = await session.get(SavedSearch, search_id)
        user = await session.get(User, row.user_id) if row else None
        if row is None or user is None or user.disabled_at or not row.enabled:
            return None
        query, user_id = row.query, user.id
        found = await job_search.search(session, rt, query, user_id=user_id, live=True, limit=1000)
    async with rt.sessionmaker() as session, session.begin():
        row = await session.get(SavedSearch, search_id, with_for_update=True)
        user = await session.get(User, user_id)
        if row is None or user is None or row.query != query:
            return None
        new = fresh(row.seen, found)
        row.seen, row.last_at, row.last_new = _seen(row.seen, found), datetime.now(UTC), len(new)
        row.last_error = None
        if new:
            sent = await _tell(session, rt, user, row, new)
            row.last_error = None if sent else "undeliverable"
        return len(new)


async def _tell(
    session: AsyncSession, rt: Runtime, user: User, row: SavedSearch, new: list[dict[str, Any]]
) -> bool:
    t = Translator(user.locale)
    fa = t.locale == "fa"
    title = (
        f"{t.num(len(new))} آگهی جدید برای «{row.name}»"
        if fa
        else f"{len(new)} new {'job' if len(new) == 1 else 'jobs'} for “{row.name}”"
    )
    lines = []
    for item in new[:5]:
        names = "، ".join(job_search.label(s["source"])["fa"] for s in item["sources"]) if fa else (
            ", ".join(job_search.label(s["source"])["en"] for s in item["sources"])
        )  # fmt: skip
        lines.append(" · ".join(x for x in (item["title"], item["company"], names) if x))
    if len(new) > 5:
        lines.append(f"و {t.num(len(new) - 5)} آگهی دیگر" if fa else f"and {len(new) - 5} more")
    link = f"{rt.settings.public_url.rstrip('/')}/discover?saved={row.id}"
    linked = await person_chats.chats(session, user.id)
    common = [c for c in row.channels if c not in BOTS]
    ways: list[tuple[dict[str, Any], list[str]]] = [({}, common)] if common else []
    ways += [({"chat_id": linked[c]}, [c]) for c in row.channels if c in BOTS and linked.get(c)]
    sent = False
    for address, channels in ways:
        try:
            async with session.begin_nested():
                await notify.send(
                    session,
                    rt,
                    product="core",
                    org_id=None,
                    recipient={"user_id": user.id, **address},
                    template=None,
                    data={"title": title, "text": "\n".join(lines), "link": link},
                    channels=channels,
                    kind="job_alert",
                )
            sent = True
        except ProblemError as exc:
            log.warning("job_alerts.undeliverable", search=row.id, channels=channels, code=exc.code)
    return sent


async def tick(rt: Runtime, *, limit: int = 10) -> int:
    now = datetime.now(UTC)
    todo: list[str] = []
    async with rt.sessionmaker() as session, session.begin():
        due = await session.scalars(
            select(SavedSearch)
            .where(SavedSearch.next_at <= now, SavedSearch.enabled.is_(True))
            .order_by(SavedSearch.next_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        for row in due.all():
            user = await session.get(User, row.user_id)
            if user is None or user.disabled_at:
                row.enabled, row.next_at = False, None
                continue
            row.next_at = _next(row, user, now)
            todo.append(row.id)
    for search_id in todo:
        await run(rt, search_id)
    return len(todo)
