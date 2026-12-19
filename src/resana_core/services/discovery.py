"""Read-only, opt-in labour market sources. Never forward a Core token to a provider."""

import asyncio
import json
import re
from contextlib import AsyncExitStack
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo

import httpx
import httpx2
import structlog
from jsonschema import Draft202012Validator
from mcp import Client, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

from resana_core.errors import invalid
from resana_core.providers import job_sources
from resana_core.settings import Settings

LOG = structlog.get_logger(__name__)
SOURCES = {
    "iran-jobs": ("Iran Jobs", "بازار کار ایران"),
    "jobvision": ("Jobvision", "جاب‌ویژن"),
    "jobinja": ("Jobinja", "جابینجا"),
    "irantalent": ("IranTalent", "ایران‌تلنت"),
    "ponisha": ("Ponisha", "پونیشا"),
    "linkedin": ("LinkedIn", "لینکدین"),
    "x": ("X / Twitter", "ایکس / توییتر"),
}
HOSTS = {
    "jobvision": "jobvision.ir",
    "jobinja": "jobinja.ir",
    "irantalent": "irantalent.com",
    "ponisha": "ponisha.ir",
}
# A fixed server and fixed read operation for each capability. The peer never chooses the tool.
TOOLS = {
    "iran-jobs": "job_search job_companies job_top_companies job_market job_salary",
    "jobvision": "jv_search jv_job jv_company jv_companies jv_interviews jv_pay_stats jv_market jv_locations jv_options",
    "jobinja": "jj_search_jobs jj_job jj_company jj_company_jobs jj_search_companies jj_top_companies jj_market jj_skills jj_salary_stats jj_filters",
    "irantalent": "it_search_jobs it_job it_company it_companies it_company_reviews it_top_companies it_salary it_salary_reports it_lookups it_job_market",
    "ponisha": "pn_search_projects pn_project pn_bids pn_user_projects pn_market pn_skills pn_categories pn_trend",
}
LIMIT = asyncio.Semaphore(3)


def links(q: str) -> dict[str, str]:
    return {
        "linkedin": "https://www.linkedin.com/jobs/search/?" + urlencode({"keywords": q}),
        "x": "https://x.com/search?" + urlencode({"q": q, "f": "live"}),
        "jobinja": "https://jobinja.ir/jobs?" + urlencode({"filters[keywords][]": q}),
        "jobvision": "https://jobvision.ir/jobs/keyword/" + quote(q, safe=""),
        "irantalent": "https://www.irantalent.com/jobs?" + urlencode({"keyword": q}),
        "ponisha": "https://ponisha.ir/search/projects?" + urlencode({"query": q}),
        "iran-jobs": "https://mcpfarsi.ir/servers/iran-jobs/",
    }


async def _client(settings: Settings, source: str, stack: AsyncExitStack) -> Client | None:
    url = settings.market_mcp_urls.get(source)
    if url:
        if not url.get_secret_value().startswith("https://"):
            raise ValueError("MCP endpoint requires HTTPS")
        key = settings.market_mcp_tokens.get(source)
        headers = {"Authorization": f"Bearer {key.get_secret_value()}"} if key else {}
        http = await stack.enter_async_context(httpx2.AsyncClient(headers=headers, timeout=20))
        return Client(streamable_http_client(url.get_secret_value(), http_client=http), cache=None)
    if source in settings.market_stdio and source in TOOLS:
        return Client(
            stdio_client(StdioServerParameters(command=f"{source}-mcp", env={})), cache=None
        )
    return None


async def research(
    settings: Settings, source: str, tool: str, arguments: dict[str, Any], *, schema: bool = False
) -> dict[str, Any]:
    if tool not in TOOLS.get(source, "").split():
        raise invalid("Unknown research operation")
    encoded = json.dumps(arguments, ensure_ascii=False)
    if len(encoded) > 1600 or private_terms(encoded):
        raise invalid("Only public search terms and filters are allowed")
    try:
        async with asyncio.timeout(35), LIMIT, AsyncExitStack() as stack:
            client = await _client(settings, source, stack)
            if client is None:
                return {"status": "not_connected"}
            await stack.enter_async_context(client)
            listing = await client.list_tools()
            target = next((item for item in listing.tools if item.name == tool), None)
            if target is None:
                return {"status": "missing_tool"}
            if schema:
                return {"status": "ok", "input": target.input_schema}
            if not Draft202012Validator(target.input_schema).is_valid(arguments):
                return {"status": "invalid_filters"}
            reply = await client.call_tool(tool, arguments)
            if reply.is_error:
                return {"status": "provider_error"}
            data = _answer(reply.structured_content, reply.content)
            if data is None:
                return {"status": "provider_error"}
            return {"status": "ok", "data": data}
    except Exception as exc:
        LOG.warning("market.source_failed", source=source, operation=tool, kind=type(exc).__name__)
        return {"status": "unavailable"}


IRAN_SITES = ("jobinja", "jobvision", "irantalent")
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_PHONE = re.compile(r"(?<!\d)(?:(?:\+|00)98[\s().-]*|0)9(?:[\s().-]*\d){9}(?!\d)")


def private_terms(value: str) -> bool:
    """Apply the same rules to Persian, Arabic and Latin digits in searches and filters."""
    text = value.translate(_DIGITS).replace("\u200c", "").replace("\u200e", "")
    return "@" in text or "://" in text or bool(_PHONE.search(text))


def _answer(structured: Any, content: Any) -> dict[str, Any] | None:
    """MCP servers publish an object, JSON text, or a single wrapped return value."""
    data = structured
    if data is None and content:
        data = getattr(content[0], "text", None)
    if isinstance(data, dict) and set(data) == {"result"}:
        data = data["result"]
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except ValueError:
            return None
    if not isinstance(data, dict) or "error" in data:
        return None
    return data


def _amounts(low: Any, high: Any) -> dict[str, int | float]:
    """Discard invalid amounts without filling a missing bound with a fictional zero."""
    values = {
        k: v for k, v in (("min", low), ("max", high)) if type(v) in (int, float) and 0 < v < 10**12
    }
    if len(values) == 2 and values["min"] > values["max"]:
        return {}
    return values


def _salary(source: str, job: dict[str, Any]) -> dict[str, int | float]:
    """Keep monthly pay separate from a fixed project budget. Values are in toman."""
    if source == "irantalent":
        monthly = job.get("salary_toman_per_month")
        if isinstance(monthly, dict):
            return _amounts(monthly.get("from"), monthly.get("to"))
    if source == "jobvision":
        stated = str(job.get("salary_million_toman") or "").translate(_DIGITS).strip()
        match = re.fullmatch(
            r"(\d{1,6}(?:\.\d{1,6})?)(?:\s*[-–]\s*(\d{1,6}(?:\.\d{1,6})?))?", stated
        )
        if match:
            low = int(Decimal(match[1]) * 1_000_000)
            high = int(Decimal(match[2]) * 1_000_000) if match[2] else None
            return _amounts(low, high)
    return {}


def _instant(source: str, raw: Any) -> str | None:
    if not isinstance(raw, str):
        return None
    if source == "ponisha" and re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}", raw):
        try:
            when = datetime.fromisoformat(raw).replace(tzinfo=ZoneInfo("Asia/Tehran"))
        except ValueError:
            return None
        return when.astimezone(UTC).isoformat()
    # Jobinja's listing age can be a number of days. Never treat it as an epoch.
    if source != "jobinja" and re.match(r"^20\d\d-\d\d-\d\d", raw):
        return job_sources.moment(raw)
    return None


def _work(job: dict[str, Any]) -> tuple[bool | None, str | None]:
    remote = job.get("remote") if isinstance(job.get("remote"), bool) else None
    mode = str(job.get("work_type") or "").lower()
    if mode in {"remote", "on_site", "hybrid"}:
        remote = mode == "remote"
    if job.get("internship") is True:
        return remote, "internship"
    label = job.get("employment") or job.get("contract") or mode
    kind = {
        "تمام وقت": "full_time",
        "پاره وقت": "part_time",
        "کارآموزی": "internship",
        "پروژه ای": "contract",
        "project-based": "contract",
    }.get(str(label).replace("\u200c", " ").strip()) or job_sources.kind_of(label)
    return remote, kind


def _next_page(data: dict[str, Any], page: int, limit: int) -> bool:
    if type(data.get("pages")) is int:
        return bool(page < data["pages"])
    if type(data.get("total")) is int:
        return bool(page * limit < data["total"])
    return bool(data.get("jobs") or data.get("projects"))


def _job_cards(source: str, data: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    """A restricted Iran Jobs query expects only the sites that were actually requested."""
    sites: tuple[str, ...] = (source,)
    if source == "iran-jobs":
        pick = args.get("site", "all")
        sites = (pick,) if pick in IRAN_SITES else IRAN_SITES
    blocks = data if source == "iran-jobs" else {source: data}
    failed: list[str] = []
    items: list[dict[str, Any]] = []
    page = args.get("page", 1)
    more = False
    for site in sites:
        block = blocks.get(site)
        if not isinstance(block, dict) or "error" in block:
            failed.append(site)
            continue
        try:
            found = cards(site, block)
        except ValueError, TypeError:
            failed.append(site)
            continue
        items.extend(found)
        more |= _next_page(block, page, args.get("limit", 10))
    result: dict[str, Any] = {"items": items, "status": "ok", "has_more": more}
    if failed:
        result.update(
            failed=failed, status="partial" if len(failed) < len(sites) else "unavailable"
        )
    return result


def cards(source: str, data: dict[str, Any]) -> list[dict[str, Any]]:
    jobs = data.get("projects" if source == "ponisha" else "jobs")
    if source not in HOSTS or not isinstance(jobs, list):
        raise TypeError("Missing list")
    items = []
    expired = 0
    now = datetime.now(UTC)
    for job in jobs[:50]:
        if not isinstance(job, dict):
            continue
        ends = _instant(source, job.get("bidding_ends")) if source == "ponisha" else None
        if job.get("expired") or (ends and datetime.fromisoformat(ends) <= now):
            expired += 1
            continue
        title = job_sources.line(job.get("title") or job.get("title_fa"), 220)
        url = job_sources.link(job.get("url"), (HOSTS[source],))
        if not title or not url:
            continue
        company = job.get("company")
        if isinstance(company, dict):
            company = (
                "" if company.get("anonymous") else company.get("name") or company.get("name_fa")
            )
        budget = job.get("budget") if source == "ponisha" else None
        remote, kind = _work(job)
        skills = job.get("skills")
        tags = [job_sources.line(t, 40) for t in skills[:14]] if isinstance(skills, list) else []
        bids = job.get("bids")
        items.append(
            {
                "source": source,
                "url": url,
                "title": title,
                "id": str(job.get("id") or "")[:160],
                "company": job_sources.line(company, 130),
                "city": job_sources.line(
                    job.get("city") or job.get("city_fa") or job.get("location"), 80
                ),
                "budget": _amounts(budget.get("min"), budget.get("max"))
                if isinstance(budget, dict)
                else {},
                "bids": bids if type(bids) is int and bids >= 0 else None,
                "salary": _salary(source, job),
                "remote": remote,
                "type": kind,
                "tags": [t for t in tags if t],
                "posted_at": _instant(source, job.get("posted")),
                "expires_at": ends,
            }
        )
    if expired < min(len(jobs), 50) and not items:
        raise ValueError("Unknown result format")
    return items


async def search(
    settings: Settings, source: str, q: str, filters: dict[str, Any]
) -> dict[str, Any]:
    q = q.strip()
    if source not in SOURCES or not 1 <= len(q) <= 100 or private_terms(q):
        raise invalid("Enter a public job title or skill")
    result: dict[str, Any] = {
        "source": source,
        "link": links(q)[source],
        "items": [],
        "status": "open_source",
    }
    if {"query", "keyword", "q"} & filters.keys():
        raise invalid("Supply the search term once")
    if source == "linkedin":
        return result
    if source == "x":
        if not settings.x_bearer_token:
            return result
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                response = await client.get(
                    "https://api.x.com/2/tweets/search/recent",
                    params={"query": q, "max_results": 10},
                    headers={
                        "Authorization": "Bearer " + settings.x_bearer_token.get_secret_value()
                    },
                )
                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, dict) or (
                    payload.get("errors") and not payload.get("data")
                ):
                    return {**result, "status": "unavailable"}
                posts = payload.get("data", [])
                if not isinstance(posts, list):
                    return {**result, "status": "unavailable"}
                result.update(
                    status="ok",
                    items=[
                        {
                            "source": "x",
                            "url": f"https://x.com/i/web/status/{post['id']}",
                            "title": str(post["text"])[:320],
                        }
                        for post in posts
                        if str(post["id"]).isdigit()
                    ],
                )
        except httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError:
            result["status"] = "unavailable"
        return result
    args = {"query" if source == "ponisha" else "keyword": q, **filters}
    if source == "irantalent" and "remote" in args:
        remote = args.pop("remote")
        if not isinstance(remote, bool) or (remote and args.get("work_type", "remote") != "remote"):
            raise invalid("Choose a single work location")
        if remote:
            args["work_type"] = "remote"
    if source == "ponisha" and "min_budget" in args and "max_budget" in args:
        low, high = args["min_budget"], args["max_budget"]
        if type(low) is not int or type(high) is not int or low > high:
            raise invalid("Check the project budget range")
    reply = await research(settings, source, TOOLS[source].split()[0], args)
    result["status"] = reply["status"]
    if result["status"] == "ok":
        result.update(_job_cards(source, reply["data"], args))
    return result
