"""One search over what a person may already open in an organization. Each source repeats the
rule of the page it links to; a source the person's role does not reach is not searched.

``find`` looks through what Core keeps. ``products`` asks every product the company uses, as the
person and with the person's rights, through the product's own read tool ``search_records``."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core import scopes
from resana_core.errors import invalid
from resana_core.models import (
    AgentRun,
    Automation,
    MarketApplication,
    MarketJob,
    Membership,
    Org,
    OrgAgent,
    SavedPrompt,
    User,
)
from resana_core.registry import ProductEntry
from resana_core.runtime import Runtime
from resana_core.services import access, candidate_steps, orgs, textsearch

if TYPE_CHECKING:
    from sqlalchemy.orm import InstrumentedAttribute

    from resana_core.mcp.gateway import Gateway, Principal

EACH = 6
PAGE = 20
RECRUITERS = (*orgs.MANAGERS, "recruiter")
KINDS = ("jobs", "candidates", "people", "runs", "automations", "agents", "prompts")
TOOL = "search_records"
WAIT = 6.0  # seconds a product has to answer


@dataclass(frozen=True, slots=True)
class Source:
    rows: Select[*tuple[Any, ...]]
    created: InstrumentedAttribute[datetime]
    view: Callable[[Any], dict[str, Any]]


def day_bounds(since: str, until: str, tz: str) -> tuple[datetime | None, datetime | None]:
    """Include both calendar days in the reader's zone, even on a clock change."""

    def boundary(value: str, *, end: bool = False) -> datetime | None:
        if not value:
            return None
        if not isinstance(value, str) or len(value) != 10 or value[4] != "-" or value[7] != "-":
            raise invalid("use YYYY-MM-DD", field="until" if end else "since")
        try:
            day = date.fromisoformat(value)
            if end:
                day += timedelta(days=1)
            return datetime.combine(day, time.min, ZoneInfo(tz)).astimezone(UTC)
        except (TypeError, ValueError, OverflowError) as exc:
            raise invalid("use YYYY-MM-DD", field="until" if end else "since") from exc

    start, stop = boundary(since), boundary(until, end=True)
    if start and stop and start >= stop:
        raise invalid("the end day must be on or after the start day", field="until")
    return start, stop


def words_of(q: str) -> str:
    q = " ".join(q.split())
    if not 2 <= len(q) <= 80:
        raise invalid("write 2 to 80 characters", field="q")
    return q


def _sources(org: Org, role: str, user_id: str, q: str, locale: str) -> dict[str, Source]:
    base, has = f"/orgs/{org.id}", textsearch.has
    out: dict[str, Source] = {}
    if role in RECRUITERS:
        title = (
            func.coalesce(func.nullif(MarketJob.title_en, ""), MarketJob.title)
            if locale == "en"
            else MarketJob.title
        )
        out["jobs"] = Source(
            select(
                MarketJob.id,
                title.label("title"),
                MarketJob.city,
                MarketJob.status,
                MarketJob.product,
            )
            .where(
                MarketJob.org_id == org.id,
                has(q, MarketJob.title, MarketJob.title_en, MarketJob.city, MarketJob.search_text),
            )
            .order_by(MarketJob.updated_at.desc(), MarketJob.id),
            MarketJob.created_at,
            lambda j: {
                "id": j.id,
                "title": j.title,
                "note": j.city or "",
                "status": j.status,
                "link": f"{base}/jobs?job={j.id}" if j.product == "core" else f"/jobs/{j.id}",
            },
        )
        out["candidates"] = Source(
            candidate_steps.authorized()
            .join(User, User.id == MarketApplication.user_id)
            .where(MarketApplication.org_id == org.id, has(q, User.name, MarketJob.title, MarketJob.title_en))
            .with_only_columns(
                MarketApplication.id, User.name, MarketJob.id.label("job_id"),
                title.label("job"), MarketApplication.status,
            )
            .order_by(MarketApplication.created_at.desc(), MarketApplication.id),
            MarketApplication.created_at,
            lambda a: {
                "id": a.id,
                "title": a.name,
                "note": a.job,
                "status": a.status,
                "link": f"{base}/jobs?job={a.job_id}&review={a.id}#record-{a.id}",
            },
        )  # fmt: skip
    out["people"] = Source(
        select(User.id, User.name, Membership.role)
        .join(Membership, Membership.user_id == User.id)
        .where(
            Membership.org_id == org.id,
            User.disabled_at.is_(None),
            has(q, User.name, User.email),
        )
        .order_by(User.name, User.id),
        Membership.created_at,
        lambda u: {
            "id": u.id,
            "title": u.name,
            "note": "",
            "role": u.role,
            "link": f"{base}/members",
        },
    )
    message = AgentRun.input["message"].astext
    out["runs"] = Source(
        select(AgentRun.id, AgentRun.title, AgentRun.agent, AgentRun.status, message.label("asked"))
        .where(
            AgentRun.org_id == org.id,
            AgentRun.on_behalf_of == user_id,
            has(q, AgentRun.title, message),
        )
        .order_by(AgentRun.created_at.desc(), AgentRun.id),
        AgentRun.created_at,
        lambda r: {
            "id": r.id,
            "title": r.title or str(r.asked or r.agent)[:120],
            "note": "",
            "status": r.status,
            "link": f"/copilot?org={org.id}&run={r.id}",
        },
    )
    if access.allowed(org, role, "automations"):
        out["automations"] = Source(
            select(Automation.id, Automation.name, Automation.status)
            .where(Automation.org_id == org.id, has(q, Automation.name))
            .order_by(Automation.name, Automation.id),
            Automation.created_at,
            lambda a: {
                "id": a.id,
                "title": a.name,
                "note": "",
                "status": a.status,
                "link": f"{base}/automations/{a.id}",
            },
        )
    out["agents"] = Source(
        select(OrgAgent.id, OrgAgent.name, OrgAgent.purpose, OrgAgent.status)
        .where(
            OrgAgent.org_id == org.id,
            or_(OrgAgent.shared.is_(True), OrgAgent.owner_id == user_id),
            has(q, OrgAgent.name, OrgAgent.purpose),
        )
        .order_by(OrgAgent.name, OrgAgent.id),
        OrgAgent.created_at,
        lambda a: {
            "id": a.id,
            "title": a.name,
            "note": a.purpose,
            "status": a.status,
            "link": f"{base}/agents/{a.id}",
        },
    )
    out["prompts"] = Source(
        select(SavedPrompt.id, SavedPrompt.title)
        .where(
            SavedPrompt.org_id == org.id,
            or_(SavedPrompt.shared.is_(True), SavedPrompt.owner_id == user_id),
            has(q, SavedPrompt.title),
        )
        .order_by(SavedPrompt.title, SavedPrompt.id),
        SavedPrompt.created_at,
        lambda p: {"id": p.id, "title": p.title, "note": "", "link": f"{base}/prompts/{p.id}"},
    )
    return out


async def find(
    session: AsyncSession,
    *,
    org: Org,
    role: str,
    user_id: str,
    q: str,
    kind: str | None = None,
    page: int = 1,
    since: str = "",
    until: str = "",
    tz: str = "UTC",
    locale: str = "fa",
) -> dict[str, Any]:
    """A few of each kind, or with ``kind`` a page of that kind; ``totals`` counts every match."""
    q = words_of(q)
    start, stop = day_bounds(since, until, tz)
    if kind and kind not in KINDS:
        raise invalid("unknown kind", field="kind", allowed=list(KINDS))
    sources = _sources(org, role, user_id, q, locale)
    if kind:
        sources = {k: s for k, s in sources.items() if k == kind}
    size, page = (PAGE, max(1, page)) if kind else (EACH, 1)
    groups: dict[str, list[dict[str, Any]]] = {}
    totals: dict[str, int] = {}
    if textsearch.words(q):  # signs alone, such as a half-space, are no words
        for name, source in sources.items():
            query = source.rows
            if start:
                query = query.where(source.created >= start)
            if stop:
                query = query.where(source.created < stop)
            total = await session.scalar(
                select(func.count()).select_from(query.order_by(None).subquery())
            )
            if not total:
                continue
            page = min(page, -(-total // size))
            if start or stop:
                query = query.add_columns(source.created.label("record_time"))
            rows = await session.execute(query.offset((page - 1) * size).limit(size))
            totals[name] = total
            groups[name] = []
            for row in rows:
                item = source.view(row)
                if start or stop:
                    item["created_on"] = row.record_time.astimezone(ZoneInfo(tz)).date().isoformat()
                groups[name].append(item)
    return {
        "q": q,
        "groups": groups,
        "totals": totals,
        "searched": list(sources),
        "page": page if totals else 1,
        "pages": max([-(-n // size) for n in totals.values()] or [1]) if kind else 1,
    }


def _at_home(entry: ProductEntry, link: Any) -> str | None:
    """The address only when it is a page of that product: no product sends a person elsewhere."""
    if not isinstance(link, str) or "\\" in link or any(ord(c) < 32 for c in link):
        return None
    try:
        home, there = urlsplit(entry.public_url or ""), urlsplit(link)
    except ValueError:
        return None
    if home.scheme not in ("http", "https") or not home.netloc:
        return None
    if (there.scheme, there.netloc) != (home.scheme, home.netloc):
        return None
    return there.geturl()


# Only browser search opts into localization. Signed links, invitation URLs, MCP results
# and pages a product has already localized must keep the exact destination it returned.
_RECORD_PATHS = {
    ("fori", "branch"): "branches",
    ("moaref", "referral_job"): "jobs",
    ("pazira", "onboarding"): "new-hires",
    ("niroo", "hire"): "hires",
    ("kadr", "job"): "jobs",
    ("ahanroba", "mission"): "missions",
    ("tik", "verification_request"): "requests",
    ("sohbat", "interview"): "org/interviews",
    ("sohbat", "kit"): "org/kits",
    ("tavan", "assessment"): "org/assessments",
    ("tavan", "test"): "tests",
    ("vaght", "booking"): "app/bookings",
    ("vaght", "event_type"): "app/event-types",
    ("shafaf", "company"): "companies",
    ("shafaf", "role"): "salaries",
    ("jooya", "opportunity"): "opportunities",
    ("masir", "goal"): "goals",
    ("jaryan", "application"): "tracker",
    ("vitrin", "resume"): "resumes",
    ("separ", "case"): "cases",
    ("separ", "lawyer"): "lawyers",
    ("tajrobe", "mentor"): "mentors",
    ("tajrobe", "session"): "sessions",
    ("tajrobe", "question"): "questions",
}
_BY_SLUG = {("tavan", "test"), ("shafaf", "company"), ("shafaf", "role")}


def _record_link(entry: ProductEntry, item: dict[str, Any], locale: str | None) -> str | None:
    link = _at_home(entry, item.get("url"))
    if link is None or locale not in ("en", "fa"):
        return link
    key = (entry.id, str(item.get("kind")))
    route = _RECORD_PATHS.get(key)
    if route is None:
        return link
    # Kadr and Niroo auto-detect the language on bare URLs. Give these two an explicit
    # locale even for English so the browser preference cannot override the workspace.
    if entry.id not in ("kadr", "niroo") and locale == ("en" if entry.id == "ahanroba" else "fa"):
        return link
    home = (entry.public_url or "").rstrip("/")
    prefix = f"{home}/{route}/"
    if not link.startswith(prefix):
        return link
    value = link[len(prefix) :]
    if not value.replace("-", "").replace("_", "").isalnum():
        return link
    if key not in _BY_SLUG and value != item.get("id"):
        return link
    return f"{home}/{locale}/{route}/{value}"


def _records(entry: ProductEntry, result: Any, *, locale: str | None = None) -> dict[str, Any]:
    items = result.get("items") if isinstance(result, dict) else None
    rows = [
        {
            "id": str(i.get("id") or ""),
            "title": str(i["title"])[:160],
            "note": str(i.get("note") or "")[:160],
            "kind": str(i.get("kind") or "")[:60],
            "link": link,
        }
        for i in (items if isinstance(items, list) else [])
        if isinstance(i, dict) and i.get("title") and (link := _record_link(entry, i, locale))
    ][:EACH]
    total = result.get("total") if isinstance(result, dict) else None
    return {
        "product": entry.id,
        "name": entry.name,
        "items": rows,
        "total": total if isinstance(total, int) and total >= len(rows) else len(rows),
    }


def reader(rt: Runtime, *, user: User, org_id: str) -> Principal:
    """The signed-in person themselves, reading through Core's own web as the chat does."""
    from resana_core.mcp.gateway import Principal

    return Principal(
        user_id=user.id,
        org_id=org_id,
        agent="resana.search",
        client_id=rt.settings.copilot_client_id,
        scope=" ".join(sorted(scopes.AGENT)),
        tools=(f"*.{TOOL}",),
        locale=user.locale,
    )


async def products(
    gateway: Gateway,
    principal: Principal,
    q: str,
    *,
    only: str | None = None,
    locale: str | None = None,
) -> dict[str, Any]:
    """What the company's products find, each with the person's own rights there. A product that
    does not offer the search is named in ``without``, one that does not answer in ``silent``."""
    q = words_of(q)
    if not textsearch.words(q):
        # Some products would interpret a normalized empty string as "list all".
        return {"found": [], "searched": [], "silent": [], "without": []}
    entries = (await gateway.rt.registry()).products
    used = await gateway.used(principal)
    if only is not None:
        # An old bookmark must never silently send the query to other tools.
        if only not in used or entries[only].tools.get(TOOL) != "read":
            raise invalid("this product is not available for search", field="kind")
        used = [only]

    async def ask(product: str) -> dict[str, Any] | str:
        # Skip discovery entirely for unregistered tools. A missing opt-in is
        # distinct from a registered service timing out.
        if entries[product].tools.get(TOOL) != "read":
            return "without"
        name = f"{product}.{TOOL}"
        try:
            async with asyncio.timeout(WAIT):  # each has its own time; none waits for another
                async with gateway.rt.sessionmaker() as session:
                    tool = await gateway.resolve(session, principal, name)
                if tool is None:
                    return "silent" if gateway.federation.down(product) else "without"
                if tool.tool_class != "read":  # not declared: calling it would ask a person
                    return "without"
                outcome = await gateway.call(principal, name, {"q": q, "limit": EACH})
        except TimeoutError:
            return "silent"
        if (
            outcome.status != "ok"
            or not isinstance(outcome.result, dict)
            or not isinstance(outcome.result.get("items"), list)
        ):
            return "silent"
        return _records(entries[product], outcome.result, locale=locale)

    answers = dict(zip(used, await asyncio.gather(*map(ask, used)), strict=True))
    found = [a for a in answers.values() if isinstance(a, dict)]
    return {
        "found": [a for a in found if a["items"]],
        "searched": [a["product"] for a in found],
        "silent": [p for p, a in answers.items() if a == "silent"],
        "without": [p for p, a in answers.items() if a == "without"],
    }
