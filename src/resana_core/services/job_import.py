"""One job from a post, a page or a text a person has: read by rules, checked by the person, kept
for that person only.

- an X post: its public embed answer, which needs no key; pages of x.com are never read;
- a Telegram or Bale link: not opened. Their terms allow what a person forwards or pastes;
- any other page: only its schema.org ``JobPosting``, by the rules of ``providers.job_sources``;
- a text: ``providers.job_text``. No text goes to a model from here.
"""

import hashlib
import json
import re
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from html.parser import HTMLParser
from typing import Any, Final
from urllib.parse import urlsplit

from sqlalchemy import case, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core.errors import ProblemError, invalid, not_found
from resana_core.kit.ids import new_id
from resana_core.kit.text import search_key
from resana_core.models import ImportedJob, User
from resana_core.providers import guarded, job_sources, job_text
from resana_core.providers.guarded import FetchError
from resana_core.services import textsearch

MOST = 500  # jobs one person keeps
X_HOSTS: Final = ("x.com", "twitter.com", "mobile.x.com", "mobile.twitter.com")
CLOSED: Final = {
    "t.me": "telegram_link", "telegram.me": "telegram_link", "ble.ir": "bale_link",
    "bale.ai": "bale_link", "web.bale.ai": "bale_link",
}  # fmt: skip
PLATFORMS: Final = ("x", "telegram", "bale", "page", "text", "other")
MODES: Final = ("remote", "hybrid", "on_site")
LEVELS: Final = ("intern", "junior", "mid", "senior", "lead")
CONTACTS: Final = ("email", "phone", "telegram", "url")
_ORIGIN: Final = (
    "platform", "url", "author", "author_url", "channel", "channel_title", "message_id",
    "posted_at",
)  # fmt: skip
_POST = re.compile(r"^/(?:[A-Za-z0-9_]{1,20}|i/web|i)/status(?:es)?/(\d{1,25})(?:/|$)")
_LINK = re.compile(r"https?://\S+|[\w.-]+\.[a-z]{2,}(?:[/?#]\S*)?", re.IGNORECASE)


class _Post(HTMLParser):
    """The words of an embedded post: its paragraph, and the text of its last link, the date."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.text: list[str] = []
        self.last = ""
        self.where = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "p":
            self.where = "p"
        elif tag == "br" and self.where == "p":
            self.text.append("\n")
        elif tag == "a" and not self.where:
            self.where, self.last = "a", ""

    def handle_endtag(self, tag: str) -> None:
        if tag == self.where:
            self.where = ""

    def handle_data(self, data: str) -> None:
        if self.where == "p":
            self.text.append(data)
        elif self.where == "a":
            self.last += data


def _unread(code: str) -> ProblemError:
    if code == "missing":
        return ProblemError(
            404, "post_not_found", "this post was deleted, is private or never existed",
            field="input",
        )  # fmt: skip
    if code in ("address", "redirect"):
        return ProblemError(
            422, "link_not_supported", "this address cannot be opened", field="input"
        )
    return ProblemError(
        503, "source_unavailable", "the address does not answer now; paste the text instead",
        field="input",
    )  # fmt: skip


async def _x_post(number: str) -> tuple[str, dict[str, Any]]:
    address = f"https://x.com/i/status/{number}"
    try:
        page = await guarded.fetch(
            "https://publish.x.com/oembed",
            hosts=frozenset({"publish.x.com"}),
            params={"url": address, "omit_script": "1", "dnt": "true", "hide_thread": "true"},
            most=200_000,
        )
        data = json.loads(page.body)
        embed = _Post()
        embed.feed(str(data["html"])[:100_000])
    except FetchError as exc:
        raise _unread(exc.code) from exc
    except (ValueError, KeyError, TypeError) as exc:
        raise _unread("unavailable") from exc
    try:
        posted = datetime.strptime(embed.last.strip(), "%B %d, %Y").replace(tzinfo=UTC)
    except ValueError:
        posted = None
    return "".join(embed.text).strip(), {
        "platform": "x",
        "url": job_sources.link(data.get("url"), X_HOSTS) or address,
        "author": data.get("author_name"),
        "author_url": job_sources.link(data.get("author_url"), X_HOSTS),
        "posted_at": posted.date().isoformat() if posted else None,
        "message_id": number,
    }


async def _page(url: str) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    origin: dict[str, Any] = {"platform": "page", "url": url}
    try:
        items = (await job_sources.BOARDS["page"](url, None)).items
    except FetchError as exc:
        if exc.code in ("missing", "denied"):  # no data for programs, or not allowed to read it
            return None, origin
        raise _unread(exc.code) from exc
    same = next((i for i in items if i["url"].rstrip("/") == url.rstrip("/")), None)
    job = same or (items[0] if len(items) == 1 else None)
    if job is None:
        return None, origin
    kept = ("title", "company", "place", "remote", "type", "pay", "pay_text", "tags", "text")
    draft = {name: job[name] for name in kept} | {
        "mode": "remote" if job["remote"] else None,
        "level": None,
        "contacts": [],
        "expires_at": job["expires_at"],
    }
    return draft, {**origin, "posted_at": job["posted_at"]}


def normalize_origin(raw: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = dict.fromkeys(_ORIGIN)
    for name in _ORIGIN:
        value = raw.get(name)
        if name in ("url", "author_url"):
            out[name] = job_sources.link(value, ())
        elif name == "posted_at":
            found = job_sources.moment(value)
            only_day = re.fullmatch(r"\d{4}-\d\d-\d\d", str(value or ""))
            out[name] = str(value) if found and only_day else found
        else:
            out[name] = job_sources.line(value, 200) or None
    out["platform"] = out["platform"] if out["platform"] in PLATFORMS else "other"
    return out


async def read(
    session: AsyncSession, *, user_id: str, raw: str, origin: Mapping[str, Any] | None
) -> dict[str, Any]:
    """What one link or text gives. ``state`` is ``draft``, or ``needs_text`` with the reason."""
    given = raw.strip()
    if not given:
        raise invalid("paste a link or the text of a job", field="input")
    if len(given) > job_text.MOST:
        raise invalid(f"at most {job_text.MOST} characters", field="input")
    where = normalize_origin(origin or {"platform": "text"})
    draft: dict[str, Any] | None
    likely, why = True, None
    if _LINK.fullmatch(given):
        url = "https://" + re.sub(r"^https?://", "", given, flags=re.IGNORECASE)
        try:
            host = guarded.check_address(url).lower().removeprefix("www.")
        except FetchError as exc:
            raise _unread(exc.code) from exc
        await session.commit()  # nothing stays locked while another site answers
        if host in X_HOSTS:
            post = _POST.match(urlsplit(url).path)
            if post is None:
                raise ProblemError(
                    422, "link_not_supported", "paste the address of one post", field="input"
                )
            text, found = await _x_post(post.group(1))
            where = normalize_origin(found)
            draft, likely = job_text.read(text)
        elif host in CLOSED:
            draft, why = None, CLOSED[host]
            where = normalize_origin({"platform": why.removesuffix("_link"), "url": url})
        else:
            draft, found = await _page(url)
            where, why = normalize_origin(found), None if draft else "no_job_data"
    else:
        draft, likely = job_text.read(given)
    return {
        "state": "draft" if draft else "needs_text",
        "why": why,
        "looks_like_job": draft is not None and likely,
        "draft": draft,
        "missing": job_text.missing(draft) if draft else [],
        "origin": where,
        "same": await _same(session, user_id, draft, where) if draft else [],
    }


# ---- keeping -----------------------------------------------------------------------------------------


def _key(draft: dict[str, Any], origin: dict[str, Any]) -> str:
    """One post stays one job however often it is brought in."""
    if origin["platform"] in ("x", "page") and origin["url"]:
        mark = origin["url"].split("#")[0].rstrip("/")
    elif origin["channel"] and origin["message_id"]:
        mark = f"{origin['platform']}:{origin['channel'].lower()}:{origin['message_id']}"
    else:
        mark = search_key(draft["text"] or f"{draft['title']} {draft['company']}")
    return hashlib.sha256(mark.encode()).hexdigest()


def _words(text: str) -> str:
    return re.sub(r"\W+", " ", search_key(text)).strip()


async def _same(
    session: AsyncSession, user_id: str, draft: dict[str, Any], origin: dict[str, Any]
) -> list[dict[str, Any]]:
    key, name, firm = _key(draft, origin), _words(draft["title"]), _words(draft["company"])
    out = []
    for row in await mine(session, user_id):
        had = (_words(row.draft["title"]), _words(row.draft["company"]))
        if row.key == key or (name and firm and had == (name, firm)):
            out.append(
                {
                    "id": row.id,
                    "title": row.draft["title"],
                    "company": row.draft["company"],
                    "url": row.origin.get("url"),
                }
            )
    return out


def _pay(raw: Any) -> dict[str, Any] | None:
    if not raw:
        return None
    if not isinstance(raw, Mapping):
        raise invalid("give the least and the most", field="pay")
    for name in ("min", "max"):
        given = raw.get(name)
        if given not in (None, "", 0, "0") and not job_sources.pay(given, None):
            raise invalid("must be a number", field="pay")
    found = job_sources.pay(raw.get("min"), raw.get("max"), raw.get("currency"), raw.get("period"))
    if found and found["min"] and found["max"] and found["min"] > found["max"]:
        raise invalid("the least is more than the most", field="pay")
    return found


def _ways(raw: Any) -> list[dict[str, str]]:
    if not isinstance(raw, list) or len(raw) > 20:
        raise invalid("at most 20 contacts", field="contacts")
    out = []
    for one_way in raw:
        if not isinstance(one_way, Mapping) or one_way.get("kind") not in CONTACTS:
            raise invalid("a contact is an e-mail, phone, Telegram name or link", field="contacts")
        value = str(one_way.get("value") or "").strip()[:300]
        # an address that is not plain https is not kept as a link
        if value and (one_way["kind"] != "url" or job_sources.link(value, ())):
            out.append({"kind": str(one_way["kind"]), "value": value})
    return out


def checked(raw: Mapping[str, Any]) -> dict[str, Any]:
    """A draft as it may be kept, whoever sent it; what is not one of its fields is refused."""
    names = {*job_text.FIELDS, "remote", "pay_text", "text"}
    if unknown := sorted(set(raw) - names):
        raise invalid(f"unknown fields: {', '.join(unknown)[:200]}", field="draft")

    def text(name: str, most: int) -> str:
        value = " ".join(str(raw.get(name) or "").split())
        if len(value) > most:
            raise invalid(f"at most {most} characters", field=name)
        return value

    def pick(name: str, allowed: tuple[str, ...]) -> str | None:
        value = raw.get(name) or None
        if value is not None and value not in allowed:
            raise invalid("choose one of the list", field=name)
        return value

    title = text("title", 220)
    if len(title) < 2:
        raise invalid("a job needs a title", field="title")
    mode = pick("mode", MODES)
    remote = raw.get("remote") if isinstance(raw.get("remote"), bool) else None
    if mode:
        remote = {"remote": True, "on_site": False}.get(mode)
    elif remote:
        mode = "remote"
    tags = raw.get("tags") or []
    if not isinstance(tags, list) or len(tags) > 40:
        raise invalid("at most 40 skills", field="tags")
    body = str(raw.get("text") or "")
    if len(body) > job_text.MOST:
        raise invalid(f"at most {job_text.MOST} characters", field="text")
    until = raw.get("expires_at")
    if until and not job_sources.moment(until):
        raise invalid("not a date", field="expires_at")
    return {
        "title": title,
        "company": text("company", 140),
        "place": text("place", 160),
        "remote": remote,
        "mode": mode,
        "type": pick("type", job_sources.TYPES),
        "level": pick("level", LEVELS),
        "pay": _pay(raw.get("pay")),
        "pay_text": text("pay_text", 120) or None,
        "tags": [t for t in (job_sources.line(x, 60) for x in tags) if t],
        "contacts": _ways(raw.get("contacts") or []),
        "expires_at": job_sources.moment(until),
        "text": body.strip(),
    }


async def mine(session: AsyncSession, user_id: str) -> list[ImportedJob]:
    rows = await session.scalars(
        select(ImportedJob)
        .where(ImportedJob.user_id == user_id)
        .order_by(ImportedJob.created_at.desc())
        .limit(MOST)
    )
    return list(rows)


async def shortlist(
    session: AsyncSession, user_id: str, *, today: date, query: str, bucket: str, page: int
) -> dict[str, Any]:
    """Filter the person's complete collection before paging. Similarity is a review
    hint only. Two roles with the same title at one firm can be separate vacancies.
    """
    job = ImportedJob
    size = 24
    title, company, place = (job.draft[k].astext for k in ("title", "company", "place"))
    firm = textsearch.folded(company)
    deadline = func.left(job.draft["expires_at"].astext, 10)
    published = func.coalesce(
        func.left(job.origin["posted_at"].astext, 10),
        func.to_char(func.timezone("UTC", job.created_at), "YYYY-MM-DD"),
    )
    # The editor accepts calendar days. A deadline remains open all day.
    state = case(
        (deadline < today.isoformat(), "expired"),
        (deadline.is_(None) & (published <= (today - timedelta(days=30)).isoformat()), "review"),
        else_="current",
    )
    copies = func.count().over(
        partition_by=[firm, textsearch.folded(title), textsearch.folded(place)]
    )
    owned = (
        select(
            job.id,
            state.label("state"),
            case((firm != "", copies), else_=1).label("copies"),
        )
        .where(job.user_id == user_id)
        .cte()
    )
    matches = select(job, owned.c.state, owned.c.copies).join(owned, owned.c.id == job.id)
    if query:
        matches = matches.where(
            textsearch.has(query, title, company, place, job.draft["tags"].astext)
        )
    if bucket == "similar":
        matches = matches.where(owned.c.copies > 1)
        order = [firm, textsearch.folded(title), textsearch.folded(place)]
    else:
        order = []
        if bucket != "all":
            matches = matches.where(owned.c.state == bucket)
    total = await session.scalar(matches.with_only_columns(func.count()).select_from(job)) or 0
    pages = max(1, (total + size - 1) // size)
    page = min(pages, max(1, page))
    records = await session.execute(
        matches.order_by(*order, job.created_at.desc(), job.id.desc())
        .limit(size)
        .offset((page - 1) * size)
    )
    return {
        "rows": [
            view(row) | {"state": status, "copies": copies} for row, status, copies in records
        ],
        "page": page,
        "pages": pages,
        "total": total,
    }


async def one(
    session: AsyncSession, user_id: str, job_id: str, *, writing: bool = False
) -> ImportedJob:
    statement = select(ImportedJob).where(ImportedJob.id == job_id, ImportedJob.user_id == user_id)
    if writing:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    row = await session.scalar(statement)
    if row is None or row.user_id != user_id:
        raise not_found("imported job")
    return row


async def save(
    session: AsyncSession, *, user_id: str, draft: Mapping[str, Any], origin: Mapping[str, Any]
) -> tuple[ImportedJob, bool]:
    """Keep a checked draft; the same post again gives the job that is there, and False."""
    clean, where = checked(draft), normalize_origin(origin or {"platform": "text"})
    key = _key(clean, where)
    # A second source may arrive while the last slot is being filled. Serialize
    # the count and insert, and never recreate a record after erasure.
    user = await session.scalar(
        select(User.id)
        .where(User.id == user_id, User.erased_at.is_(None))
        .with_for_update(key_share=True)
    )
    if user is None:
        raise not_found("user")
    there = select(ImportedJob).where(ImportedJob.user_id == user_id, ImportedJob.key == key)
    if (row := await session.scalar(there)) is not None:
        return row, False
    have = await session.scalar(
        select(func.count()).select_from(ImportedJob).where(ImportedJob.user_id == user_id)
    )
    if (have or 0) >= MOST:
        raise invalid(f"at most {MOST} imported jobs; remove some first", field="draft")
    made = await session.scalar(
        insert(ImportedJob)
        .values(id=new_id("imj"), user_id=user_id, key=key, draft=clean, origin=where)
        .on_conflict_do_nothing(constraint="uq_imported_jobs_key")
        .returning(ImportedJob.id)
    )
    if (row := await session.scalar(there)) is None:
        raise not_found("imported job")
    return row, made is not None


async def change(
    session: AsyncSession, *, user_id: str, job_id: str, draft: Mapping[str, Any]
) -> ImportedJob:
    row = await one(session, user_id, job_id, writing=True)
    row.draft = checked(draft)
    await session.flush()
    await session.refresh(row)
    return row


def view(row: ImportedJob) -> dict[str, Any]:
    return {
        "id": row.id,
        "draft": row.draft,
        "origin": row.origin,
        "created_at": row.created_at.isoformat(),
        "updated_at": row.updated_at.isoformat(),
    }
