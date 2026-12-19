"""One search over every job source: Resana's own board, public feeds, sources asked per search,
the boards a person added and the operator's MCP connectors.

A search reads what Core already holds, so it answers at once; :func:`refresh` asks one source
again and is what the page, the scheduler and ``live`` calls use. Core keeps the last answer of a
source only for as long as it is fresh. It is no second store of jobs: Jaryan keeps its own.

Every result names its sources and dates, and says why it matched. Nothing is estimated: a
posting without a stated date, pay or type stays without one, and a filter on such a field
leaves it out.
"""

import asyncio
import re
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final

import structlog
from sqlalchemy import delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core.errors import ProblemError, invalid, not_found
from resana_core.kit.ids import new_id
from resana_core.kit.text import search_key
from resana_core.models import JobBoard, JobFeed, OAuthClient, Product
from resana_core.providers import job_sources as src
from resana_core.providers.guarded import FetchError
from resana_core.services import discovery, job_channels, marketplace

if TYPE_CHECKING:
    from resana_core.runtime import Runtime

log = structlog.get_logger(__name__)

OWN = "resana"
CHANNELS = job_channels.SOURCE  # posts of channels their owners connected
CONNECTORS: Final = ("jobvision", "jobinja", "irantalent", "ponisha")
SOURCE_IDS: Final = frozenset((OWN, CHANNELS, *src.SOURCES, *CONNECTORS))
LINKS: Final = ("linkedin", "x")
DAYS: Final = (0, 1, 3, 7, 14, 30)
FEEDS: Final = frozenset(src.FEEDS)  # read on a timer, never for one search
MAX_BOARDS = 20
STALE = timedelta(days=2)  # an answer older than this is not shown any more
LEASE = timedelta(seconds=90)  # one reader per source; another waits for its answer
_GATE = asyncio.Semaphore(4)
_LATIN = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

Reader = Callable[[str | None], Awaitable[src.Answer]]


# ---- the query -------------------------------------------------------------------------------------


def clean(raw: dict[str, Any]) -> dict[str, Any]:
    """The filters every source is searched with; unknown values are refused, not ignored."""

    def text(name: str, most: int) -> str:
        value = " ".join(str(raw.get(name) or "").split())
        if len(value) > most:
            raise invalid(f"at most {most} characters", field=name)
        if discovery.private_terms(value):
            raise invalid("search with a job title or skill, not personal data", field=name)
        return value

    kind = str(raw.get("type") or "")
    if kind and kind not in src.TYPES:
        raise invalid("unknown job type", field="type")
    try:
        days = int(raw.get("days") or 0)
    except (TypeError, ValueError) as exc:
        raise invalid("choose one of the periods", field="days") from exc
    if days not in DAYS:
        raise invalid("choose one of the periods", field="days")
    order = str(raw.get("order") or "match")
    if order not in ("match", "recent"):
        raise invalid("unknown order", field="order")
    given = raw.get("sources") or []
    if isinstance(given, str):
        given = [s for s in given.split(",") if s]
    if not isinstance(given, list) or {str(s) for s in given} - SOURCE_IDS:
        raise invalid("unknown source", field="sources")
    return {
        "q": text("q", 100),
        "place": text("place", 60),
        "company": text("company", 80),
        "type": kind,
        "days": days,
        "remote": raw.get("remote") in (True, "1", "yes", "true", "on"),
        "pay": raw.get("pay") in (True, "1", "yes", "true", "on"),
        "order": order,
        "sources": sorted({str(s) for s in given}),
    }


def given(query: dict[str, Any]) -> dict[str, str]:
    """The filters as they go in an address; what is not set is left out."""
    out: dict[str, str] = {}
    for name, value in query.items():
        if name == "sources":
            value = ",".join(value)
        if name == "order" and value == "match":
            continue
        if value:
            out[name] = "1" if value is True else str(value)
    return out


def fold(text: str) -> str:
    return search_key(text or "").translate(_LATIN)


def _terms(q: str) -> list[str]:
    return list(dict.fromkeys(re.findall(r"[^\s,،;|()]+", fold(q))))[:8]


def _has(text: str, term: str) -> bool:
    """A Latin word counts only as a word ("java" is not "javascript"); Persian joins endings."""
    if not re.fullmatch(r"[a-z0-9.+#-]+", term):
        return term in text
    return re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9+#])", text) is not None


def reasons(item: dict[str, Any], terms: list[str]) -> list[dict[str, str]]:
    """Where each searched word stands in the posting: title, skill, company or text."""
    fields = (
        ("title", fold(item["title"])),
        ("skill", fold(" | ".join(item["tags"]))),
        ("company", fold(item["company"])),
        ("text", fold(item["text"])),
    )
    out = []
    for term in terms:
        where = next((name for name, text in fields if _has(text, term)), None)
        if where:
            out.append({"word": term, "in": where})
    return out


_WEIGHT = {"title": 4, "skill": 3, "company": 2, "text": 1}


def _when(raw: str | None) -> datetime | None:
    return datetime.fromisoformat(raw) if raw else None


def fits(item: dict[str, Any], query: dict[str, Any], now: datetime) -> bool:
    expires, posted = _when(item.get("expires_at")), _when(item.get("posted_at"))
    if expires and expires < now:
        return False
    if query["days"] and (posted is None or posted < now - timedelta(days=query["days"])):
        return False
    if query["remote"] and item["remote"] is not True:
        return False
    if query["type"] and item["type"] != query["type"]:
        return False
    if query["pay"] and not (item["pay"] or item["pay_text"]):
        return False
    if query["place"] and fold(query["place"]) not in fold(item["place"]):
        return False
    return not query["company"] or fold(query["company"]) in fold(item["company"])


def join(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The same job at several sources becomes one result that lists them all. Same title and
    company, and a place that does not contradict; two postings of one source stay two."""
    out: list[dict[str, Any]] = []
    index: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for item in items:
        ref = {k: item[k] for k in ("source", "id", "url", "posted_at")}
        key = (
            re.sub(r"\W+", " ", fold(item["title"])).strip(),
            re.sub(r"\W+", " ", fold(item["company"])).strip(),
        )
        place = fold(item["place"])
        same = next(
            (
                g
                for g in index.get(key, [])
                if key[1]
                and all(s["source"] != item["source"] for s in g["sources"])
                and (not place or not fold(g["place"]) or place == fold(g["place"])
                     or (item["remote"] and g["remote"]))
            ),
            None,
        )  # fmt: skip
        if same is None:
            made = {
                **{k: v for k, v in item.items() if k not in ("source", "id")},
                "sources": [ref],
            }
            out.append(made)
            index.setdefault(key, []).append(made)
            continue
        same["sources"].append(ref)
        for name in ("place", "remote", "type", "pay", "pay_text", "expires_at"):
            same[name] = same[name] if same[name] not in (None, "") else item[name]
        dates = [d for d in (same["posted_at"], item["posted_at"]) if d]
        same["posted_at"] = min(dates) if dates else None  # when it was first published
    return out


# ---- reading a source --------------------------------------------------------------------------------


def off(rt: Runtime, source: str) -> str | None:
    """Why the operator's settings keep this source out, or None."""
    if source in rt.settings.job_sources_off:
        return "off"
    if src.SOURCES[source].agreement and source not in rt.settings.job_sources_agreed:
        return "needs_agreement"
    return None


def connected(rt: Runtime, source: str) -> bool:
    return bool(rt.settings.market_mcp_urls.get(source) or source in rt.settings.market_stdio)


def _connector(rt: Runtime, source: str, q: str) -> Reader:
    async def read(etag: str | None) -> src.Answer:
        found = await discovery.search(rt.settings, source, q, {})
        if found["status"] != "ok":
            raise FetchError("unavailable", str(found["status"]))
        items = []
        for card in found["items"]:
            pay = card["salary"] or card["budget"]
            items.append(
                {
                    "source": source,
                    "id": card["id"] or card["url"],
                    "url": card["url"],
                    "title": src.line(card["title"], 220),
                    "company": src.line(card["company"], 140),
                    "place": src.line(card["city"], 160),
                    "remote": card["remote"],
                    "type": card["type"],
                    "posted_at": card["posted_at"],
                    "expires_at": card["expires_at"],
                    "pay": src.pay(
                        pay.get("min"), pay.get("max"), "IRT", "month" if card["salary"] else None
                    ),
                    "pay_text": None,
                    "tags": card["tags"],
                    "text": "",
                }
            )
        return src.Answer(items)

    return read


def _reader(rt: Runtime, source: str, key: str) -> Reader:
    if source in src.FEEDS:
        return src.FEEDS[source]
    if source in src.QUERIES:
        ask = src.QUERIES[source]
        return lambda etag: ask(key)
    if source in src.BOARDS:
        board = src.BOARDS[source]
        return lambda etag: board(key, etag)
    return _connector(rt, source, key)


def _every(source: str) -> timedelta:
    return src.SOURCES[source].every if source in src.SOURCES else timedelta(minutes=30)


async def refresh(rt: Runtime, source: str, key: str = "") -> str:
    """Ask one source again if it is due, and keep its answer. Returns the state it is in now.
    Only one caller asks at a time; a failure keeps the last answer and waits longer each time."""
    now = datetime.now(UTC)
    async with rt.sessionmaker() as session, session.begin():
        await session.execute(
            insert(JobFeed)
            .values(source=source, key=key, state="waiting", items=[], failures=0, next_at=now)
            .on_conflict_do_nothing()
        )
        row = await session.get_one(JobFeed, (source, key), with_for_update=True)
        if row.next_at > now:
            return row.state
        if source in src.QUERIES or source in CONNECTORS:
            allowed, _ = await rt.limiter.hit(f"job-source:{source}", limit=30, window_seconds=60)
            if not allowed:
                return "busy"
        row.next_at = now + LEASE
        etag = row.etag
    reader = _reader(rt, source, key)
    started = time.monotonic()
    answer: src.Answer | None = None
    state = "ok"
    try:
        async with _GATE:
            if source in CONNECTORS:
                answer = await reader(etag)
            else:
                # its own thread and loop: megabytes are parsed without holding up requests
                answer = await asyncio.to_thread(lambda: asyncio.run(_run(reader, etag)))
    except FetchError as exc:
        state = exc.code if exc.code in ("slow", "busy", "denied", "missing") else "unavailable"
        log.warning("job_search.source_failed", source=source, code=exc.code, detail=str(exc))
    except Exception:
        state = "unavailable"
        log.exception("job_search.source_error", source=source)
    async with rt.sessionmaker() as session, session.begin():
        row = await session.get_one(JobFeed, (source, key), with_for_update=True)
        now = datetime.now(UTC)
        row.state, row.took_ms = state, int((time.monotonic() - started) * 1000)
        every = _every(source)
        if answer is None:
            row.failures += 1
            row.next_at = now + min(every, timedelta(minutes=5) * 2 ** min(row.failures - 1, 6))
            if source == "remotive":  # at most four reads a day, failed ones included
                row.next_at = now + every
        else:
            row.failures, row.fetched_at, row.next_at = 0, now, now + every
            if not answer.unchanged:
                row.items, row.etag = answer.items, (answer.etag or "")[:300] or None
                row.name = answer.name or row.name
    return state


async def _run(reader: Reader, etag: str | None) -> src.Answer:
    return await reader(etag)


# ---- searching ---------------------------------------------------------------------------------------


async def boards(session: AsyncSession, user_id: str) -> list[JobBoard]:
    rows = await session.scalars(
        select(JobBoard).where(JobBoard.user_id == user_id).order_by(JobBoard.created_at)
    )
    return list(rows)


async def _own(
    session: AsyncSession, query: dict[str, Any], public_url: str
) -> list[dict[str, Any]]:
    rows, _ = await marketplace.search(
        session,
        q=query["q"] or None,
        city=None,
        remote="remote" if query["remote"] else None,
        page=1,
        per_page=100,
        posted_days=query["days"],
        disclosed=query["pay"],
        employment=query["type"] or None,
        employer=query["company"] or None,
    )
    out = []
    for job, org in rows:
        shown = job.salary_visible
        out.append(
            {
                "source": OWN,
                "id": job.id,
                "url": f"{public_url.rstrip('/')}/jobs/{job.id}",
                "title": job.title,
                "company": org.name,
                "place": job.city or "",
                "remote": True if job.remote_type == "remote" else None,
                "type": job.employment_type if job.employment_type in src.TYPES else None,
                "posted_at": job.published_at.isoformat() if job.published_at else None,
                "expires_at": None,
                "pay": src.pay(
                    (job.salary_min or 0) // 10, (job.salary_max or 0) // 10, "IRT", "month"
                )
                if shown
                else None,
                "pay_text": None,
                "tags": [str(s) for s in job.skills or []],
                "text": src.words(job.description_fa),
            }
        )
    return out


def label(source: str) -> dict[str, str]:
    if source == OWN:
        return {"en": "Resana", "fa": "رسانا"}
    if source == CHANNELS:
        return {"en": "Telegram and Bale channels", "fa": "کانال‌های تلگرام و بله"}
    if source in src.SOURCES:
        return {"en": src.SOURCES[source].en, "fa": src.SOURCES[source].fa}
    en, fa = discovery.SOURCES[source]
    return {"en": en, "fa": fa}


async def plan(
    session: AsyncSession, rt: Runtime, query: dict[str, Any], *, user_id: str | None, onward: bool
) -> list[dict[str, Any]]:
    """The sources of this search, in order, with what keeps one out. ``onward`` is true when the
    answer leaves Resana (a personal API key): sources whose terms forbid that are left out."""
    key = fold(query["q"])
    wanted = set(query["sources"])
    out: list[dict[str, Any]] = [
        {"id": OWN, "key": "", "state": "ok"},
        # their owners agreed to Resana, not to other software
        {"id": CHANNELS, "key": "", "state": "not_for_keys" if onward else "ok"},
    ]
    for one in src.SOURCES.values():
        if one.how == "board":
            continue
        why = off(rt, one.id) or ("not_for_keys" if onward and not one.onward else None)
        if not why and one.how == "query" and not key:
            why = "needs_words"
        out.append({"id": one.id, "key": key if one.how == "query" else "", "state": why})
    if user_id:
        out += [
            {"id": b.source, "key": b.key, "state": off(rt, b.source), "board": b.id,
             "address": b.address}
            for b in await boards(session, user_id)
        ]  # fmt: skip
    for name in CONNECTORS:
        why = None if connected(rt, name) else "not_connected"
        why = why or (None if user_id else "sign_in") or (None if key else "needs_words")
        out.append({"id": name, "key": key, "state": why})
    return [s for s in out if not wanted or s["id"] in wanted]


async def leaves(session: AsyncSession, client_id: str) -> bool:
    """Whether an answer to this client goes to software outside Resana: a personal API key or an
    app that is neither Core's nor a Resana product's."""
    if client_id.startswith("api-key:"):
        return True
    client = await session.get(OAuthClient, client_id) if client_id else None
    return client is not None and not client.product and not client.first_party


async def search(
    session: AsyncSession,
    rt: Runtime,
    query: dict[str, Any],
    *,
    user_id: str | None,
    live: bool = False,
    onward: bool = False,
    limit: int = 100,
) -> dict[str, Any]:
    """Results over every source, and the state of each. ``live`` first asks the sources that are
    due and answer per search; without it the words never leave Core."""
    sources = await plan(session, rt, query, user_id=user_id, onward=onward)
    if live:
        due = [s for s in sources if not s["state"] and (s["id"] not in src.FEEDS)]
        await session.commit()  # nothing stays locked while other sites answer
        await asyncio.gather(*(refresh(rt, s["id"], s["key"]) for s in due))
    now = datetime.now(UTC)
    terms = _terms(query["q"])
    found: list[dict[str, Any]] = []
    for one in sources:
        one["name"] = label(one["id"])
        one["count"] = 0
        one["fetched_at"] = one["took_ms"] = None
        if one["id"] == OWN:
            items = await _own(session, query, rt.settings.public_url)
        elif one["id"] == CHANNELS:
            items = [] if one["state"] != "ok" else await job_channels.open_items(session)
        elif one["state"]:
            continue
        else:
            row = await session.get(JobFeed, (one["id"], one["key"]), populate_existing=True)
            items = []
            one["due"] = one["id"] not in src.FEEDS and (row is None or row.next_at <= now)
            if row is None:
                one["state"] = "waiting"
            else:
                one["took_ms"], one["state"] = row.took_ms, row.state
                if row.name:
                    one["board_name"] = row.name
                if row.fetched_at and row.fetched_at > now - STALE:
                    one["fetched_at"] = row.fetched_at.isoformat()
                    items = row.items
        kept = []
        for item in items:
            if not fits(item, query, now):
                continue
            why = reasons(item, terms)
            asked = one["id"] in src.QUERIES or one["id"] in CONNECTORS or one["id"] == OWN
            # a feed must contain every word; a source that searched itself may know synonyms
            if terms and (len(why) < len(terms) and not (asked and (why or one["id"] == OWN))):
                continue
            kept.append({**item, "why": why})
        one["count"] = len(kept)
        if one["state"] == "ok" and not kept:
            one["state"] = "no_results"
        found += kept
    results = join(found)
    results.sort(key=lambda r: r["posted_at"] or "", reverse=True)
    if query["order"] == "match" and terms:
        results.sort(key=lambda r: -sum(_WEIGHT[w["in"]] for w in r["why"]))
    return {
        "query": query,
        "total": len(results),
        "items": results[:limit],
        "sources": sources,
        "links": {k: discovery.links(query["q"])[k] for k in LINKS} if query["q"] else {},
        "at": now.isoformat(),
    }


# ---- boards ------------------------------------------------------------------------------------------


async def add_board(session: AsyncSession, rt: Runtime, *, user_id: str, address: str) -> JobBoard:
    """Add an employer's board after reading it once: an address that gives no jobs is refused."""
    try:
        source, key = src.board_of(address)
    except FetchError as exc:
        raise invalid("enter the https address of a public job board", field="address") from exc
    if why := off(rt, source):
        raise ProblemError(409, why, "this source is switched off here")
    count = await session.scalar(
        select(func.count()).select_from(JobBoard).where(JobBoard.user_id == user_id)
    )
    have = await session.scalar(
        select(JobBoard).where(
            JobBoard.user_id == user_id, JobBoard.source == source, JobBoard.key == key
        )
    )
    if have is not None:
        return have
    if (count or 0) >= MAX_BOARDS:
        raise invalid(f"at most {MAX_BOARDS} boards", field="address")
    await session.commit()
    state = await refresh(rt, source, key)
    if state != "ok":
        raise ProblemError(
            422,
            "board_" + state,
            {
                "missing": "no open jobs were found at this address",
                "denied": "this site does not allow programs to read the page",
                "slow": "the address did not answer in time",
                "busy": "the source limits requests; try again later",
            }.get(state, "the address could not be read"),
            field="address",
        )
    await session.execute(
        insert(JobBoard)
        .values(
            id=new_id("jbd"), user_id=user_id, source=source, key=key,
            address=address.strip()[:600], created_at=datetime.now(UTC),
        )
        .on_conflict_do_nothing()
    )  # fmt: skip
    row = await session.scalar(
        select(JobBoard).where(
            JobBoard.user_id == user_id, JobBoard.source == source, JobBoard.key == key
        )
    )
    if row is None:
        raise not_found("board")
    return row


async def remove_board(session: AsyncSession, *, user_id: str, board_id: str) -> None:
    row = await session.get(JobBoard, board_id)
    if row is None or row.user_id != user_id:
        raise not_found("board")
    await session.delete(row)


def board_view(row: JobBoard) -> dict[str, Any]:
    return {
        "id": row.id,
        "source": row.source,
        "key": row.key,
        "address": row.address,
        "created_at": row.created_at.isoformat(),
    }


# ---- a sentence --------------------------------------------------------------------------------------


async def from_sentence(rt: Runtime, *, text: str, locale: str) -> dict[str, Any]:
    """Filters proposed from a person's sentence, checked like filters they typed. Nothing is
    searched here: the person sees the filters in the form first."""
    from resana_core.services import ai

    sentence = " ".join(text.split())
    if not 3 <= len(sentence) <= 500:
        raise invalid("use 3 to 500 characters", field="text")
    if discovery.private_terms(sentence):
        raise invalid("search with a job title or skill, not personal data", field="text")
    answer = await ai.run_prompt(
        rt,
        prompt_id="prompts/core/job_search_filters",
        product="core",
        org_id=None,
        locale=locale,
        payload={"sentence": sentence},
    )
    output = dict(answer["output"])
    left = [str(x)[:120] for x in output.pop("left_out", [])][:5]
    return {"query": clean(output), "left_out": left, "model": answer["model"]}


# ---- what to do with a job ---------------------------------------------------------------------------

ACTIONS: Final = ("jaryan", "vitrin", "jooya", "sohbat", "shafaf", "tajrobe")


async def products(session: AsyncSession) -> dict[str, str]:
    """The registered products a job can go to, with their address."""
    rows = await session.scalars(select(Product).where(Product.id.in_(ACTIONS)))
    return {p.id: p.app_url.rstrip("/") for p in rows if p.app_url}


# ---- the scheduler -------------------------------------------------------------------------------------


async def tick(rt: Runtime, *, limit: int = 6) -> int:
    """Read the feeds and followed boards that are due, and drop answers nobody asks for."""
    now = datetime.now(UTC)
    async with rt.sessionmaker() as session, session.begin():
        wanted = {(s, "") for s in src.FEEDS if not off(rt, s)}
        rows = await session.execute(select(JobBoard.source, JobBoard.key).distinct())
        wanted |= {(s, k) for s, k in rows if not off(rt, s)}
        waiting = await session.execute(
            select(JobFeed.source, JobFeed.key).where(JobFeed.next_at > now)
        )
        due = sorted(wanted - {(s, k) for s, k in waiting})[:limit]
        old = or_(JobFeed.fetched_at < now - STALE, JobFeed.fetched_at.is_(None))
        for source, key in (
            await session.execute(
                select(JobFeed.source, JobFeed.key).where(old, JobFeed.next_at < now - STALE)
            )
        ).all():
            if (source, key) not in wanted:
                await session.execute(
                    delete(JobFeed).where(JobFeed.source == source, JobFeed.key == key)
                )
    await asyncio.gather(*(refresh(rt, s, k) for s, k in due))
    return len(due)
