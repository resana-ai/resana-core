"""Public job sources behind one interface: what each may be asked, how its answer becomes a
posting, where its links may point and what its terms ask.

Every source has fixed hosts. Titles, companies and texts are other people's words: markup is
removed, contact details in a text are dropped, and nothing here is ever run or obeyed. A posting
carries only what the source stated; a missing date or pay stays missing.
"""

import html
import json
import re
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from typing import Any, Final
from urllib.parse import quote, urljoin, urlsplit
from urllib.robotparser import RobotFileParser
from xml.etree import ElementTree

from resana_core.providers import guarded
from resana_core.providers.guarded import FetchError

TEXT = 1200  # characters of a posting's own text that are kept
MB = 1_000_000
TYPES = ("full_time", "part_time", "contract", "temporary", "internship", "volunteer")


@dataclass(frozen=True, slots=True)
class Source:
    id: str
    en: str
    fa: str
    how: str  # "feed" (read whole by the worker), "query" (asked per search) or "board"
    every: timedelta  # a feed is read, and an answer is asked again, no more often than this
    terms: str  # the page that states the terms
    read_on: str  # when they were last read
    rule: str  # what they ask of us
    home: str
    link_hosts: tuple[str, ...]  # a posting may only link here; empty: the employer's own page
    onward: bool = True  # the terms allow handing the postings to software outside Resana
    agreement: bool = False  # commercial use needs an agreement with the source first


SOURCES: Final[dict[str, Source]] = {
    s.id: s
    for s in (
        Source(
            "remotive", "Remotive", "ریموتیو", "feed", timedelta(hours=6),
            "https://github.com/remotive-com/remote-jobs-api", "2026-12-23",
            "Link to the Remotive page and name Remotive; at most four reads a day; no sign-up "
            "before a posting is shown; not to be passed to other sites.",
            "https://remotive.com/", ("remotive.com",), onward=False,
        ),
        Source(
            "arbeitnow", "Arbeitnow", "آربایت‌ناو", "feed", timedelta(hours=1),
            "https://www.arbeitnow.com/blog/job-board-api", "2026-12-23",
            "Updated hourly. Commercial use: agree a monthly fee with Arbeitnow first.",
            "https://www.arbeitnow.com/", ("arbeitnow.com",), agreement=True,
        ),
        Source(
            "remoteok", "Remote OK", "ریموت اوکی", "feed", timedelta(hours=1),
            "https://remoteok.com/api", "2026-12-23",
            "Link to the Remote OK page without nofollow and name Remote OK; do not use its logo.",
            "https://remoteok.com/", ("remoteok.com",),
        ),
        Source(
            "weworkremotely", "We Work Remotely", "وی‌ورک‌ریموتلی", "feed", timedelta(hours=1),
            "https://weworkremotely.com/remote-job-rss-feed", "2026-12-23",
            "Attribute the links back to We Work Remotely.",
            "https://weworkremotely.com/", ("weworkremotely.com",),
        ),
        Source(
            "jobicy", "Jobicy", "جابیسی", "query", timedelta(minutes=30),
            "https://jobicy.com/jobs-rss-feed", "2026-12-23",
            "Credit Jobicy and keep the links to its pages; the feed holds seven days.",
            "https://jobicy.com/", ("jobicy.com",),
        ),
        Source(
            "himalayas", "Himalayas", "هیمالیاز", "query", timedelta(minutes=60),
            "https://himalayas.app/terms", "2026-12-23",
            "Name Himalayas with a visible link; only on sites Resana operates; remove expired "
            "jobs; not to be passed to third parties.",
            "https://himalayas.app/", ("himalayas.app",), onward=False,
        ),
        Source(
            "hackernews", "Hacker News: Who is hiring?", "هکرنیوز: چه کسی استخدام می‌کند؟",
            "query", timedelta(minutes=30),
            "https://hn.algolia.com/api", "2026-12-23",
            "At most 10,000 requests an hour from one address; link to the comment.",
            "https://news.ycombinator.com/", ("news.ycombinator.com",),
        ),
        Source(
            "greenhouse", "Greenhouse", "گرین‌هاوس", "board", timedelta(hours=3),
            "https://docs.greenhouse.io/job-board.html", "2026-12-23",
            "Reading needs no key; requests may be limited. Only boards a person added.",
            "https://www.greenhouse.com/", (),
        ),
        Source(
            "lever", "Lever", "لِوِر", "board", timedelta(hours=3),
            "https://github.com/lever/postings-api", "2026-12-23",
            "Published postings are public. Only boards a person added.",
            "https://www.lever.co/", ("jobs.lever.co", "jobs.eu.lever.co"),
        ),
        Source(
            "ashby", "Ashby", "اشبی", "board", timedelta(hours=3),
            "https://developers.ashbyhq.com/docs/public-job-posting-api", "2026-12-23",
            "Lists only published postings. Only boards a person added.",
            "https://www.ashbyhq.com/", ("jobs.ashbyhq.com",),
        ),
        Source(
            "page", "Employer’s page", "صفحهٔ کارفرما", "board", timedelta(hours=6),
            "https://schema.org/JobPosting", "2026-12-23",
            "Only the page a person added, only its schema.org JobPosting data, and only when "
            "the site's robots.txt allows it.",
            "https://schema.org/JobPosting", (),
        ),
    )
}  # fmt: skip


# ---- cleaning ------------------------------------------------------------------------------------


class _Words(HTMLParser):
    SKIP = frozenset({"script", "style", "template", "noscript", "svg", "iframe", "object"})
    BREAK = frozenset({"p", "br", "li", "div", "h1", "h2", "h3", "h4", "h5", "tr", "ul", "ol"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.SKIP:
            self.hidden += 1
        elif tag in self.BREAK:
            self.out.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIP:
            self.hidden = max(0, self.hidden - 1)
        elif tag in self.BREAK:
            self.out.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.out.append(data)


_CONTROL = re.compile(
    "[\\x00-\\x08\\x0b-\\x1f\\x7f-\\x9f\\u200b\\u200e\\u200f\\u202a-\\u202e\\u2060-\\u2069\\ufeff]"
)
_MAIL = re.compile(
    r"[\w.+-]+\s?(?:@|\[at\]|\(at\))\s?[\w-]+(?:\s?(?:\.|\[dot\]|\(dot\))\s?[\w-]+)+", re.I
)
_PHONE = re.compile(r"(?<![\w$€£/.-])(?:\+\d[\d ().-]{8,}\d|\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4})(?!\w)")


def words(raw: Any, most: int = TEXT) -> str:
    """Plain text of a piece of HTML, without scripts, e-mail addresses and phone numbers."""
    if not isinstance(raw, str) or not raw:
        return ""
    raw = raw[: most * 30]
    reader = _Words()
    reader.feed(html.unescape(raw) if "&lt;" in raw[:200] else raw)
    reader.close()
    text = _CONTROL.sub("", "".join(reader.out))
    text = _PHONE.sub("", _MAIL.sub("", text))
    lines = (" ".join(line.split()) for line in text.splitlines())
    text = "\n".join(line for line in lines if line)
    return text if len(text) <= most else text[:most].rsplit(" ", 1)[0] + "…"


def line(raw: Any, most: int) -> str:
    return " ".join(words(raw, most * 3).split())[:most]


def link(raw: Any, hosts: tuple[str, ...]) -> str | None:
    """An address a posting may link to: https, no credentials and on the source's own hosts."""
    url = str(raw or "").strip()
    try:
        host = guarded.check_address(url)
    except FetchError:
        return None
    if hosts and host.removeprefix("www.") not in hosts:
        return None
    return url if len(url) <= 1000 else None


def moment(raw: Any) -> str | None:
    """A date the source stated, as ISO 8601 in UTC; None when it stated none we can read."""
    if raw is None or raw == "" or isinstance(raw, bool):
        return None
    try:
        if isinstance(raw, int | float):
            when = datetime.fromtimestamp(raw / 1000 if raw > 10**11 else raw, UTC)
        elif re.match(r"^\d{4}-\d\d", str(raw)):
            when = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        else:
            when = parsedate_to_datetime(str(raw))
        when = when.replace(tzinfo=UTC) if when.tzinfo is None else when.astimezone(UTC)
    except ValueError, OverflowError, OSError, TypeError:
        return None
    return when.isoformat() if when.year > 2000 else None


_KINDS = {
    "fulltime": "full_time", "full": "full_time", "permanent": "full_time",
    "parttime": "part_time", "part": "part_time",
    "contract": "contract", "contractor": "contract", "freelance": "contract",
    "temporary": "temporary", "temp": "temporary",
    "intern": "internship", "internship": "internship",
    "volunteer": "volunteer",
}  # fmt: skip


def kind_of(raw: Any) -> str | None:
    for one in raw if isinstance(raw, list) else [raw]:
        found = _KINDS.get(re.sub(r"[^a-z]", "", str(one or "").lower()))
        if found:
            return found
    return None


_PERIODS = {
    "hour": "hour", "hourly": "hour", "day": "day", "daily": "day", "week": "week",
    "weekly": "week", "fortnightly": "fortnight", "month": "month", "monthly": "month",
    "year": "year", "yearly": "year", "annual": "year", "annually": "year",
}  # fmt: skip


def _amount(raw: Any) -> float | None:
    try:
        got = float(raw)
    except TypeError, ValueError:
        return None
    return got if 0 < got < 10**12 else None


def pay(low: Any, high: Any, currency: Any = None, period: Any = None) -> dict[str, Any] | None:
    """Pay as the source stated it; zero and nonsense count as not stated."""
    a, b = _amount(low), _amount(high)
    if a is None and b is None:
        return None
    code = str(currency or "").upper()
    said = re.sub(r"[^a-z]", "", str(period or "").lower()).removeprefix("per")
    return {
        "min": a,
        "max": b,
        "currency": code if re.fullmatch(r"[A-Z]{3}", code) else None,
        "period": _PERIODS.get(said),
    }


def posting(
    source: str,
    *,
    id: Any,
    url: Any,
    title: Any,
    company: Any,
    place: Any = None,
    remote: bool | None = None,
    kind: Any = None,
    posted: Any = None,
    expires: Any = None,
    pays: dict[str, Any] | None = None,
    pay_text: Any = None,
    tags: Iterable[Any] = (),
    text: Any = None,
) -> dict[str, Any] | None:
    """One posting in Core's shape, or None when it has no title or no link we may show."""
    address = link(url, SOURCES[source].link_hosts)
    name = line(title, 220)
    if not address or not name:
        return None
    return {
        "source": source,
        "id": _CONTROL.sub("", str(id or address))[:200],
        "url": address,
        "title": name,
        "company": line(company, 140),
        "place": line(place, 160),
        "remote": remote,
        "type": kind_of(kind),
        "posted_at": moment(posted),
        "expires_at": moment(expires),
        "pay": pays,
        "pay_text": line(pay_text, 120) or None,
        "tags": [t for t in (line(x, 40) for x in list(tags)[:14]) if t],
        "text": words(text),
    }


@dataclass(slots=True)
class Answer:
    items: list[dict[str, Any]] = field(default_factory=list)
    etag: str | None = None
    unchanged: bool = False
    name: str | None = None  # a board's own name for the employer


def _json(page: guarded.Page) -> Any:
    try:
        return json.loads(page.body)
    except ValueError as exc:
        raise FetchError("unavailable", "the answer is not JSON") from exc


def _rows(data: Any, key: str | None = None) -> list[dict[str, Any]]:
    rows = data.get(key) if key and isinstance(data, dict) else data
    if not isinstance(rows, list):
        raise FetchError("unavailable", "the answer has another shape than documented")
    return [r for r in rows if isinstance(r, dict)]


def _keep(rows: Iterable[dict[str, Any] | None]) -> list[dict[str, Any]]:
    return [r for r in rows if r is not None]


def _object(raw: Any) -> dict[str, Any]:
    return raw if isinstance(raw, dict) else {}


# ---- feeds ---------------------------------------------------------------------------------------


async def _feed(url: str, etag: str | None, accept: str = "application/json") -> guarded.Page:
    host = str(urlsplit(url).hostname)
    return await guarded.fetch(
        url, hosts=frozenset({host}), etag=etag, accept=accept, most=12 * MB, seconds=40
    )


async def _remotive(etag: str | None) -> Answer:
    page = await _feed("https://remotive.com/api/remote-jobs", etag)
    if page.status == 304:
        return Answer(unchanged=True)
    rows = _rows(_json(page), "jobs")
    return Answer(
        _keep(
            posting(
                "remotive",
                id=j.get("id"),
                url=j.get("url"),
                title=j.get("title"),
                company=j.get("company_name"),
                place=j.get("candidate_required_location"),
                remote=True,
                kind=j.get("job_type"),
                posted=j.get("publication_date"),
                pay_text=j.get("salary"),
                tags=j.get("tags") or [],
                text=j.get("description"),
            )
            for j in rows
        ),
        page.etag,
    )


async def _arbeitnow(etag: str | None) -> Answer:
    page = await _feed("https://www.arbeitnow.com/api/job-board-api", etag)
    if page.status == 304:
        return Answer(unchanged=True)
    rows = _rows(_json(page), "data")
    return Answer(
        _keep(
            posting(
                "arbeitnow",
                id=j.get("slug"),
                url=j.get("url"),
                title=j.get("title"),
                company=j.get("company_name"),
                place=j.get("location"),
                remote=j.get("remote") if isinstance(j.get("remote"), bool) else None,
                kind=j.get("job_types"),
                posted=j.get("created_at"),
                tags=j.get("tags") or [],
                text=j.get("description"),
            )
            for j in rows
        ),
        page.etag,
    )


def _repaired(raw: Any) -> str:
    """Remote OK sends UTF-8 that was read as Latin-1 once; undo that where it is certain."""
    text = str(raw or "")
    try:
        return text.encode("latin-1").decode("utf-8")
    except UnicodeError:
        return text


async def _remoteok(etag: str | None) -> Answer:
    page = await _feed("https://remoteok.com/api", etag)
    if page.status == 304:
        return Answer(unchanged=True)
    rows = [j for j in _rows(_json(page)) if j.get("position")]  # the first entry is the terms
    return Answer(
        _keep(
            posting(
                "remoteok",
                id=j.get("id"),
                url=j.get("url"),
                title=_repaired(j.get("position")),
                company=_repaired(j.get("company")),
                place=_repaired(j.get("location")),
                remote=True,
                posted=j.get("date") or j.get("epoch"),
                pays=pay(j.get("salary_min"), j.get("salary_max")),
                tags=j.get("tags") or [],
                text=_repaired(j.get("description")),
            )
            for j in rows
        ),
        page.etag,
    )


def _xml(body: bytes) -> ElementTree.Element:
    """Only UTF-8 and only without a document type, so no entity can be declared or expanded."""
    try:
        text = body.decode("utf-8")
        if "<!doctype" in text.lower() or "<!entity" in text.lower():
            raise FetchError("unavailable", "the feed declares entities")
        return ElementTree.fromstring(text)  # noqa: S314 (declarations are refused above)
    except (UnicodeError, ElementTree.ParseError) as exc:
        raise FetchError("unavailable", "the feed is not plain UTF-8 XML") from exc


async def _weworkremotely(etag: str | None) -> Answer:
    page = await _feed("https://weworkremotely.com/remote-jobs.rss", etag, "application/rss+xml")
    if page.status == 304:
        return Answer(unchanged=True)

    def one(item: ElementTree.Element) -> dict[str, Any] | None:
        def get(name: str) -> str:
            return (item.findtext(name) or "").strip()

        company, _, title = get("title").partition(": ")
        return posting(
            "weworkremotely",
            id=get("guid") or get("link"),
            url=get("link"),
            title=title or company,
            company=company if title else "",
            place=get("region"),
            remote=True,
            kind=get("type"),
            posted=get("pubDate"),
            expires=get("expires_at"),
            tags=[get("category"), *get("skills").split(",")],
            text=get("description"),
        )

    return Answer(_keep(one(i) for i in _xml(page.body).iter("item")), page.etag)


FEEDS: Final[dict[str, Callable[[str | None], Awaitable[Answer]]]] = {
    "remotive": _remotive,
    "arbeitnow": _arbeitnow,
    "remoteok": _remoteok,
    "weworkremotely": _weworkremotely,
}


# ---- asked per search ----------------------------------------------------------------------------


async def _jobicy(q: str) -> Answer:
    # words of one alternative are joined with AND; a comma would start another alternative
    params = {"count": "50", "tag": " ".join(q.replace(",", " ").split())}
    page = await guarded.fetch(
        "https://jobicy.com/api/jobs",
        hosts=frozenset({"jobicy.com"}),
        params=params,
        most=4 * MB,
    )
    return Answer(
        _keep(
            posting(
                "jobicy",
                id=j.get("id"),
                url=j.get("url"),
                title=j.get("jobTitle"),
                company=j.get("companyName"),
                place=j.get("jobGeo"),
                remote=True,
                kind=j.get("jobType"),
                posted=j.get("pubDate"),
                expires=j.get("expiryDate"),
                pays=pay(
                    j.get("salaryMin"),
                    j.get("salaryMax"),
                    j.get("salaryCurrency"),
                    j.get("salaryPeriod"),
                ),
                tags=j.get("jobIndustry") or [],
                text=j.get("jobDescription"),
            )
            for j in _rows(_json(page), "jobs")
        )
    )


async def _himalayas(q: str) -> Answer:
    page = await guarded.fetch(
        "https://himalayas.app/jobs/api/search",
        hosts=frozenset({"himalayas.app"}),
        params={"q": q, "sort": "recent"},
        most=4 * MB,
    )

    def where(j: dict[str, Any]) -> str:
        names = [str(n) for n in j.get("locationRestrictions") or []]
        return ", ".join(names[:4]) + (f" +{len(names) - 4}" if len(names) > 4 else "")

    return Answer(
        _keep(
            posting(
                "himalayas",
                id=j.get("guid"),
                url=j.get("applicationLink"),
                title=j.get("title"),
                company=j.get("companyName"),
                place=where(j),
                remote=True,
                kind=j.get("employmentType"),
                posted=j.get("pubDate"),
                expires=j.get("expiryDate"),
                pays=pay(
                    j.get("minSalary"), j.get("maxSalary"), j.get("currency"), j.get("salaryPeriod")
                ),
                tags=[str(c).replace("-", " ") for c in j.get("categories") or []],
                text=j.get("description") or j.get("excerpt"),
            )
            for j in _rows(_json(page), "jobs")
        )
    )


async def _hackernews(q: str) -> Answer:
    base, hosts = "https://hn.algolia.com/api/v1/", frozenset({"hn.algolia.com"})
    found = await guarded.fetch(
        base + "search_by_date",
        hosts=hosts,
        params={"tags": "story,author_whoishiring", "hitsPerPage": "6"},
    )
    threads = _rows(_json(found), "hits")
    thread = next((t for t in threads if "Who is hiring?" in str(t.get("title"))), None)
    if thread is None or not str(thread.get("objectID")).isdigit():
        raise FetchError("unavailable", "no current thread")
    story = int(thread["objectID"])
    page = await guarded.fetch(
        base + "search",
        hosts=hosts,
        params={"tags": f"comment,story_{story}", "query": q, "hitsPerPage": "60"},
    )

    def one(hit: dict[str, Any]) -> dict[str, Any] | None:
        if hit.get("parent_id") != story or not str(hit.get("objectID")).isdigit():
            return None  # an answer to a posting, not a posting
        text = words(hit.get("comment_text"))
        parts = [p.strip() for p in text.split("\n", 1)[0].split("|") if p.strip()]
        if len(parts) < 2:
            return None
        rest = " | ".join(parts[1:])
        mode = re.compile(r"https?:|\bremote\b|on-?site|hybrid|full.?time|part.?time", re.I)
        plain = [p for p in parts[1:] if not mode.search(p)]
        return posting(
            "hackernews",
            id=hit["objectID"],
            url=f"https://news.ycombinator.com/item?id={hit['objectID']}",
            title=(plain or parts[1:])[0],
            company=parts[0],
            place=plain[1] if len(plain) > 1 else "",
            remote=True if re.search(r"\bremote\b", rest, re.I) else None,
            kind=re.split(r"[|,/]", rest),
            posted=hit.get("created_at"),
            text=text,
        )

    return Answer(_keep(one(h) for h in _rows(_json(page), "hits")))


QUERIES: Final[dict[str, Callable[[str], Awaitable[Answer]]]] = {
    "jobicy": _jobicy,
    "himalayas": _himalayas,
    "hackernews": _hackernews,
}


# ---- boards of one employer ----------------------------------------------------------------------

_SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._%-]{0,80}$")
_BOARDS = {
    "boards.greenhouse.io": "greenhouse",
    "job-boards.greenhouse.io": "greenhouse",
    "boards.eu.greenhouse.io": "greenhouse",
    "job-boards.eu.greenhouse.io": "greenhouse",
    "jobs.lever.co": "lever",
    "jobs.eu.lever.co": "lever",
    "jobs.ashbyhq.com": "ashby",
}


def board_of(address: str) -> tuple[str, str]:
    """``(source, key)`` of an address a person typed: a known board and its name, or a page."""
    url = address.strip()
    if url and "://" not in url:
        url = "https://" + url
    host = guarded.check_address(url).lower()
    parts = urlsplit(url)
    source = _BOARDS.get(host)
    if source is None:
        return "page", parts._replace(fragment="", netloc=host).geturl()[:600]
    slug = next((p for p in parts.path.split("/") if p), "")
    if source == "greenhouse" and slug == "embed":
        match = re.search(r"(?:^|&)for=([^&]+)", parts.query)
        slug = match.group(1) if match else ""
    if not _SLUG.match(slug):
        raise FetchError("address", "the address does not name a board")
    return source, ("eu:" if source == "lever" and ".eu." in host else "") + slug


async def _board(host: str, path: str, params: dict[str, str], etag: str | None) -> guarded.Page:
    return await guarded.fetch(
        f"https://{host}{path}",
        hosts=frozenset({host}),
        params=params,
        etag=etag,
        most=12 * MB,
        seconds=30,
    )


async def _greenhouse(key: str, etag: str | None) -> Answer:
    path = f"/v1/boards/{quote(key, safe='')}/jobs"
    page = await _board("boards-api.greenhouse.io", path, {"content": "true"}, etag)
    if page.status == 304:
        return Answer(unchanged=True)
    rows = _rows(_json(page), "jobs")

    def one(j: dict[str, Any]) -> dict[str, Any] | None:
        place = str(_object(j.get("location")).get("name") or "")
        return posting(
            "greenhouse",
            id=j.get("id"),
            url=j.get("absolute_url"),
            title=j.get("title"),
            company=j.get("company_name") or key,
            place=place,
            remote=True if re.search(r"\bremote\b", place, re.I) else None,
            posted=j.get("first_published") or j.get("updated_at"),
            expires=j.get("application_deadline"),
            tags=[_object(d).get("name") for d in j.get("departments") or []],
            text=j.get("content"),
        )

    name = next((line(j["company_name"], 140) for j in rows if j.get("company_name")), None)
    return Answer(_keep(one(j) for j in rows), page.etag, name=name)


async def _lever(key: str, etag: str | None) -> Answer:
    host = "api.eu.lever.co" if key.startswith("eu:") else "api.lever.co"
    slug = key.removeprefix("eu:")
    page = await _board(host, f"/v0/postings/{quote(slug, safe='')}", {"mode": "json"}, etag)
    if page.status == 304:
        return Answer(unchanged=True)

    def one(j: dict[str, Any]) -> dict[str, Any] | None:
        about, money = _object(j.get("categories")), _object(j.get("salaryRange"))
        interval = re.sub(r"-(?:salary|wage)$", "", str(money.get("interval") or ""))
        return posting(
            "lever",
            id=j.get("id"),
            url=j.get("hostedUrl"),
            title=j.get("text"),
            company=slug,
            place=about.get("location"),
            remote=True if j.get("workplaceType") == "remote" else None,
            kind=about.get("commitment"),
            posted=j.get("createdAt"),
            pays=pay(money.get("min"), money.get("max"), money.get("currency"), interval),
            tags=[about.get("team"), about.get("department")],
            text=j.get("descriptionPlain") or j.get("description"),
        )

    return Answer(_keep(one(j) for j in _rows(_json(page))), page.etag)


async def _ashby(key: str, etag: str | None) -> Answer:
    path = f"/posting-api/job-board/{quote(key, safe='')}"
    page = await _board("api.ashbyhq.com", path, {"includeCompensation": "true"}, etag)
    if page.status == 304:
        return Answer(unchanged=True)
    rows = [j for j in _rows(_json(page), "jobs") if j.get("isListed") is not False]
    return Answer(
        _keep(
            posting(
                "ashby",
                id=j.get("id"),
                url=j.get("jobUrl"),
                title=j.get("title"),
                company=key,
                place=j.get("location"),
                remote=j.get("isRemote") if isinstance(j.get("isRemote"), bool) else None,
                kind=j.get("employmentType"),
                posted=j.get("publishedAt"),
                pay_text=_object(j.get("compensation")).get("compensationTierSummary"),
                tags=[j.get("department"), j.get("team")],
                text=j.get("descriptionPlain") or j.get("descriptionHtml"),
            )
            for j in rows
        ),
        page.etag,
    )


class _Data(HTMLParser):
    """The ``application/ld+json`` blocks of a page; nothing else of it is read."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.blocks: list[str] = []
        self.inside = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        kind = str(dict(attrs).get("type") or "").split(";")[0].strip().lower()
        self.inside = tag == "script" and kind == "application/ld+json"
        if self.inside:
            self.blocks.append("")

    def handle_endtag(self, tag: str) -> None:
        self.inside = False

    def handle_data(self, data: str) -> None:
        if self.inside:
            self.blocks[-1] += data


def _found(data: Any, depth: int = 0) -> Iterable[dict[str, Any]]:
    if depth > 6:
        return
    if isinstance(data, list):
        for one in data[:500]:
            yield from _found(one, depth + 1)
    elif isinstance(data, dict):
        kind = data.get("@type")
        if kind == "JobPosting" or (isinstance(kind, list) and "JobPosting" in kind):
            yield data
            return
        for name in ("@graph", "itemListElement", "item", "mainEntity"):
            if name in data:
                yield from _found(data[name], depth + 1)


def _address_of(raw: Any) -> str:
    out: list[str] = []
    for one in raw if isinstance(raw, list) else [raw]:
        at = _object(one).get("address") or (one if isinstance(one, str) else "")
        if isinstance(at, dict):
            country = at.get("addressCountry")
            country = _object(country).get("name") or country
            at = ", ".join(str(x) for x in (at.get("addressLocality"), country) if x)
        if at:
            out.append(str(at))
    return "; ".join(out[:3])


async def allowed(url: str) -> bool:
    """Whether the site's robots.txt lets a program read this page; no file means yes."""
    try:
        page = await guarded.fetch(
            urljoin(url, "/robots.txt"), accept="text/plain", most=MB // 2, seconds=8, hops=3
        )
    except FetchError as exc:
        if exc.code == "missing":
            return True
        raise
    rules = RobotFileParser()
    rules.parse(page.body.decode("utf-8", "replace").splitlines())
    return rules.can_fetch("resana-core", url)


def _stated(j: dict[str, Any], page_url: str, host: str) -> dict[str, Any] | None:
    money = _object(j.get("baseSalary"))
    value = _object(money.get("value")) or {"value": money.get("value")}
    target = urljoin(page_url, str(j.get("url") or ""))
    mark = j.get("identifier")
    mark = mark.get("value") if isinstance(mark, dict) else mark
    firm = j.get("hiringOrganization")
    return posting(
        "page",
        id=mark or f"{target}#{line(j.get('title'), 80)}",
        url=link(target, (host.removeprefix("www."),)) or page_url,
        title=j.get("title"),
        company=(firm.get("name") if isinstance(firm, dict) else firm) or host,
        place=_address_of(j.get("jobLocation")),
        remote=True if j.get("jobLocationType") == "TELECOMMUTE" else None,
        kind=j.get("employmentType"),
        posted=j.get("datePosted"),
        expires=j.get("validThrough"),
        pays=pay(
            value.get("minValue") or value.get("value"),
            value.get("maxValue") or value.get("value"),
            money.get("currency"),
            value.get("unitText"),
        ),
        text=j.get("description"),
    )


async def _page(key: str, etag: str | None) -> Answer:
    if not await allowed(key):
        raise FetchError("denied", "robots.txt")
    page = await guarded.fetch(key, accept="text/html", etag=etag, most=4 * MB, seconds=20, hops=3)
    if page.status == 304:
        return Answer(unchanged=True)
    if page.url != key and not await allowed(page.url):
        raise FetchError("denied", "robots.txt")
    reader = _Data()
    reader.feed(page.body.decode("utf-8", "replace"))
    host = guarded.check_address(page.url)
    items: list[dict[str, Any]] = []
    for block in reader.blocks[:40]:
        try:
            data = json.loads(block)
        except ValueError:
            continue
        items += _keep(_stated(j, page.url, host) for j in _found(data))
    if not items:
        raise FetchError("missing", "no JobPosting data on the page")
    return Answer(items, page.etag, name=items[0]["company"])


BOARDS: Final[dict[str, Callable[[str, str | None], Awaitable[Answer]]]] = {
    "greenhouse": _greenhouse,
    "lever": _lever,
    "ashby": _ashby,
    "page": _page,
}
