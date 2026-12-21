"""The job search pages: every source at once, saved searches with alerts, employers' boards and
the chats a person links. Without scripts the same pages work; a script only fills in the sources
that answer per search as each one answers."""

import json
import re
from datetime import datetime
from typing import Annotated, Any
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Form
from fastapi.responses import Response

from resana_core.errors import ProblemError
from resana_core.kit.text import to_ascii_digits
from resana_core.providers.job_sources import SOURCES, TYPES
from resana_core.services import (
    discovery,
    job_alerts,
    job_channels,
    job_import,
    job_search,
    person_chats,
    schedule,
)
from resana_core.web.core import Visit, Visitor, check_csrf, client_ip, redirect, render
from resana_core.web.problems import explain

router = APIRouter(include_in_schema=False)
Text = Annotated[str, Form()]
PAGE = 40
BUSY = "too many searches; wait a minute"
_RANK = re.compile(
    r"\b(senior|sr|junior|jr|lead|staff|principal|mid|remote|hybrid|the|of|and|for|at|ii|iii)\b\.?",
    re.IGNORECASE,
)


def similar(title: str) -> str:
    """The words of a title that name the work, for "more like this"."""
    core = re.split(r"[(\[|/–—,]| - ", title, maxsplit=1)[0]
    return " ".join(_RANK.sub(" ", core).split()[:4]) or title[:60]


def _raw(v: Visitor) -> dict[str, Any]:
    names = ("q", "place", "company", "type", "days", "remote", "pay", "order", "sources")
    return {k: v.request.query_params[k] for k in names if k in v.request.query_params}


async def _limit(
    v: Visitor, name: str, limit: int, say: str = "too many tries; wait a moment"
) -> None:
    who = v.user.id if v.user else client_ip(v.request)
    allowed, _ = await v.rt.limiter.hit(f"{name}:{who}", limit=limit, window_seconds=60)
    if not allowed:
        raise ProblemError(429, "rate_limited", say)


async def _results(v: Visitor, query: dict[str, Any], *, live: bool = False) -> dict[str, Any]:
    found = await job_search.search(
        v.session, v.rt, query, user_id=v.user.id if v.user else None, live=live, limit=200
    )
    page = v.request.query_params.get("page", "1")
    number = max(1, int(page)) if page.isdecimal() and len(page) < 4 else 1
    shown = found["items"][(number - 1) * PAGE : number * PAGE]
    for item in shown:
        item["similar"] = similar(item["title"])
    return {
        "found": found,
        "shown": shown,
        "page": number,
        "more": len(found["items"]) > number * PAGE,
        "params": job_search.given(query),
        "products": await job_search.products(v.session),
        "due": [s for s in found["sources"] if s.get("due")],
        "label": job_search.label,
        "when": lambda raw: datetime.fromisoformat(raw) if raw else None,
        "source_info": SOURCES,
        "saved_id": v.request.query_params.get("saved"),
    }


async def page(v: Visitor, *, note: dict[str, Any] | None = None) -> Response:
    """``/discover`` without a chosen site."""
    error, status, results, query = None, 200, None, None
    raw = dict(note["query"]) if note else _raw(v)
    saved = v.request.query_params.get("saved")
    if saved and v.user and not raw:
        raw = dict((await job_alerts.mine(v.session, v.user.id, saved)).query)
    try:
        query = job_search.clean(raw)
        if any(
            query[k] for k in ("q", "place", "company", "type", "days", "remote", "pay", "sources")
        ):
            live = v.request.query_params.get("live") == "1"
            await _limit(v, "job-page-live" if live else "job-page", 10 if live else 60, BUSY)
            results = await _results(v, query, live=live)
    except ProblemError as exc:
        error, status = explain(v.t, exc), exc.status
    return render(
        v,
        "market/search.html",
        status=status,
        error=error,
        query=query or {**job_search.clean({}), **{k: x for k, x in raw.items() if k != "sources"}},
        note=note,
        results=results,
        sites=discovery.SOURCES,
        types=TYPES,
        periods=job_search.DAYS,
        ai=v.rt.llm.configured,
        **(results or {"params": {}}),
    )


@router.get("/discover/results", response_model=None)
async def fragment(v: Visit, read: str = "", key: str = "") -> Response:
    """The results alone, after asking one source of this search."""
    try:
        query = job_search.clean(_raw(v))
        await _limit(v, "job-read", 60, BUSY)
        if read:
            plan = await job_search.plan(
                v.session, v.rt, query, user_id=v.user.id if v.user else None, onward=False
            )
            one = next((s for s in plan if s["id"] == read and s["key"] == (key or s["key"])), None)
            if one and not one["state"] and read not in job_search.FEEDS:
                await v.session.commit()  # nothing stays locked while another site answers
                await job_search.refresh(v.rt, read, one["key"])
        context = await _results(v, query)
    except ProblemError as exc:
        return render(v, "market/_none.html", status=exc.status, error=explain(v.t, exc))
    return render(v, "market/_results.html", **context)


@router.post("/discover/sentence", response_model=None)
async def sentence(v: Visit, csrf: Text, text: Text = "") -> Response:
    """Filters from a sentence, shown in the form with the results they give."""
    check_csrf(v, csrf)
    if v.user is None:
        return redirect(v, "/signin?next=/discover")
    try:
        await _limit(v, "job-search-ai", 10, BUSY)
        made = await job_search.from_sentence(v.rt, text=text, locale=v.t.locale)
    except ProblemError as exc:
        note = {"query": {}, "text": text, "left_out": [], "failed": explain(v.t, exc)}
        return await page(v, note=note)
    return await page(v, note={**made, "text": text})


# ---- saved searches ------------------------------------------------------------------------------------


async def _saved_page(
    v: Visitor,
    *,
    error: str | None = None,
    status: int = 200,
    typed: dict[str, Any] | None = None,
    link: dict[str, str] | None = None,
) -> Response:
    me = v.me
    try:
        query = job_search.clean(dict(typed["query"]) if typed else _raw(v))
    except ProblemError as exc:
        query, error, status = job_search.clean({}), explain(v.t, exc), exc.status
    linked = await person_chats.chats(v.session, me.id)
    done = v.request.query_params.get("done")
    return render(
        v,
        "market/saved.html",
        status=status,
        error=error,
        done=done if done in ("saved", "removed", "on", "off", "board", "unlinked") else None,
        rows=[job_alerts.view(r) for r in await job_alerts.saved(v.session, me.id)],
        boards=[job_search.board_view(b) for b in await job_search.boards(v.session, me.id)],
        query=query,
        typed=typed or {},
        types=TYPES,
        periods=job_search.DAYS,
        bots={p: person_chats.bot(v.rt, p) is not None for p in person_chats.CHATS},
        linked=linked,
        link=link,
        mail=me.email_verified_at is not None,
        week=schedule.DAYS,
        given=job_search.given,
        label=job_search.label,
        when=lambda raw: datetime.fromisoformat(raw) if raw else None,
    )


@router.get("/discover/saved", response_model=None)
async def saved(v: Visit) -> Response:
    if v.user is None:
        back = v.request.url.path + (f"?{v.request.url.query}" if v.request.url.query else "")
        return redirect(v, "/signin?" + urlencode({"next": back}))
    return await _saved_page(v)


@router.post("/discover/saved", response_model=None)
async def save(v: Visit, csrf: Text) -> Response:
    check_csrf(v, csrf)
    form = await v.request.form()

    def one(name: str) -> str:
        return str(form.get(name) or "")

    names = ("q", "place", "company", "type", "days", "remote", "pay")
    every = one("every")
    typed: dict[str, Any] = {
        "name": one("name"),
        "query": {k: one(k) for k in names if one(k)},
        "channels": [str(c) for c in form.getlist("channels")],
        "every": every,
        "at": one("at") or "09:00",
        "day": one("day") or "sat",
        "schedule": None,
    }
    if every in ("daily", "weekly"):
        days = list(schedule.DAYS) if every == "daily" else [typed["day"]]
        typed["schedule"] = {"days": days, "at": typed["at"]}
    try:
        async with v.session.begin_nested():
            await job_alerts.save(v.session, v.rt, user=v.me, raw=typed)
    except ProblemError as exc:
        return await _saved_page(v, error=explain(v.t, exc), status=exc.status, typed=typed)
    return redirect(v, "/discover/saved?done=saved")


@router.post("/discover/saved/{search_id}/{what}", response_model=None)
async def change(search_id: str, what: str, v: Visit, csrf: Text) -> Response:
    check_csrf(v, csrf)
    if what == "remove":
        await v.session.delete(await job_alerts.mine(v.session, v.me.id, search_id))
        return redirect(v, "/discover/saved?done=removed")
    if what not in ("on", "off"):
        raise ProblemError(404, "not_found", "unknown action")
    await job_alerts.switch(v.session, user=v.me, search_id=search_id, on=what == "on")
    return redirect(v, f"/discover/saved?done={what}")


@router.post("/discover/boards", response_model=None)
async def board(v: Visit, csrf: Text, address: Text = "") -> Response:
    check_csrf(v, csrf)
    try:
        v.me  # noqa: B018 (sign-in first)
        await _limit(v, "job-board", 6)
        await job_search.add_board(v.session, v.rt, user_id=v.me.id, address=address)
    except ProblemError as exc:
        return await _saved_page(
            v, error=explain(v.t, exc), status=exc.status, typed={"address": address, "query": {}}
        )
    return redirect(v, "/discover/saved?done=board#boards")


@router.post("/discover/boards/{board_id}/remove", response_model=None)
async def drop_board(board_id: str, v: Visit, csrf: Text) -> Response:
    check_csrf(v, csrf)
    await job_search.remove_board(v.session, user_id=v.me.id, board_id=board_id)
    return redirect(v, "/discover/saved?done=removed#boards")


@router.post("/discover/chats/{provider}", response_model=None)
async def chat(provider: str, v: Visit, csrf: Text, remove: Text = "") -> Response:
    check_csrf(v, csrf)
    if remove:
        if provider in person_chats.CHATS:
            await person_chats.unlink(v.session, user_id=v.me.id, provider=provider)
        return redirect(v, "/discover/saved?done=unlinked#chats")
    try:
        await _limit(v, "job-chat", 6)
        link = await person_chats.start_link(v.session, v.rt, user_id=v.me.id, provider=provider)
    except ProblemError as exc:
        return await _saved_page(v, error=explain(v.t, exc), status=exc.status)
    return await _saved_page(v, link=link)


# ---- a channel its owner connects --------------------------------------------------------------------------


async def _channels_page(v: Visitor, *, status: int = 200, **more: Any) -> Response:
    context: dict[str, Any] = {"error": None, "code": None} | more
    done = v.request.query_params.get("done")
    rows = await job_channels.mine(v.session, v.me.id)
    views = {x["id"]: x for x in await job_channels.views(v.session, v.me.id)}
    return render(
        v,
        "market/channels.html",
        status=status,
        done=done if done in ("stopped", "ended") else None,
        bots={p: person_chats.bot(v.rt, p) is not None for p in job_channels.HOSTS},
        rows=[
            views[r.id] | {"posts": await job_channels.jobs(v.session, r)}
            for r in rows
            if r.state != "waiting"
        ],
        waiting=[views[r.id] for r in rows if r.state == "waiting"],
        **context,
    )


@router.get("/discover/channels", response_model=None)
async def channels(v: Visit) -> Response:
    if v.user is None:
        return redirect(v, "/signin?next=/discover/channels")
    return await _channels_page(v)


@router.post("/discover/channels", response_model=None)
async def connect_channel(v: Visit, csrf: Text, provider: Text = "", agree: Text = "") -> Response:
    check_csrf(v, csrf)
    v.me  # noqa: B018 (sign-in first)
    if agree != "1":
        unsaid = ProblemError(422, "agreement_needed", "confirm that the channel is yours")
        return await _channels_page(v, error=explain(v.t, unsaid), status=422)
    try:
        await _limit(v, "job-channel", 6)
        code = await job_channels.start(v.session, v.rt, user_id=v.me.id, provider=provider)
    except ProblemError as exc:
        return await _channels_page(v, error=explain(v.t, exc), status=exc.status)
    return await _channels_page(v, code=code)


@router.post("/discover/channels/{channel_id}", response_model=None)
async def end_channel(channel_id: str, v: Visit, csrf: Text, post: Text = "") -> Response:
    check_csrf(v, csrf)
    if post:
        await job_channels.end_job(
            v.session, user_id=v.me.id, channel_id=channel_id, message_id=post
        )
    else:
        await job_channels.stop(v.session, user_id=v.me.id, channel_id=channel_id)
    return redirect(v, f"/discover/channels?done={'ended' if post else 'stopped'}")


# ---- a job from a link or a text -------------------------------------------------------------------------


def _pasted(form: Any) -> dict[str, Any]:
    """The draft as the person left it in the form."""

    def one(name: str) -> str:
        return str(form.get(name) or "").strip()

    pairs = zip(form.getlist("contact_kind"), form.getlist("contact"), strict=False)
    amounts = {
        k: to_ascii_digits(one(k)).replace("٫", ".").replace(",", "").replace("٬", "")
        for k in ("min", "max")
    }
    paid = any(amounts.values())
    return {
        "title": one("title"),
        "company": one("company"),
        "place": one("place"),
        "mode": one("mode") or None,
        "type": one("type") or None,
        "level": one("level") or None,
        "pay": {**amounts, "currency": one("currency") or None, "period": one("period")}
        if paid
        else None,
        "pay_text": one("pay_text") or None,
        "tags": [x.strip() for x in re.split(r"[,،\n]", one("tags")) if x.strip()],
        "contacts": [
            {"kind": str(kind), "value": str(value).strip()}
            for kind, value in pairs
            if str(value).strip()
        ],
        "expires_at": to_ascii_digits(one("expires_at")) or None,
        "text": str(form.get("text") or ""),
    }


def _saved_filters(v: Visitor) -> str:
    return urlencode(
        {
            k: v.request.query_params[k][:100]
            for k in ("q", "show", "page")
            if k in v.request.query_params
        }
    )


async def _import_page(v: Visitor, *, status: int = 200, **more: Any) -> Response:
    context: dict[str, Any] = {
        "error": None, "found": None, "draft": None, "origin": {}, "missing": [], "same": [],
        "row": None, "typed": "",
    } | more  # fmt: skip
    if context["draft"]:  # a refused form comes back with what was typed, whatever it was
        context["draft"] = {"pay": None, "tags": [], "contacts": [], **context["draft"]}
    done = v.request.query_params.get("done")
    params = v.request.query_params
    q = params.get("q", "").strip()[:100]
    bucket = params.get("show", "all")
    if bucket not in ("all", "current", "expired", "review", "similar"):
        bucket = "all"
    raw_page = to_ascii_digits(params.get("page", ""))[:6]
    page = int(raw_page) if raw_page.isdecimal() else 1
    results = await job_import.shortlist(
        v.session,
        v.me.id,
        today=datetime.now(ZoneInfo(v.me.timezone or "Asia/Tehran")).date(),
        query=q,
        bucket=bucket,
        page=page,
    )
    return render(
        v,
        "market/import.html",
        status=status,
        done=done if done in ("saved", "there", "changed", "removed") else None,
        **results,
        q=q,
        bucket=bucket,
        browse=urlencode({"q": q, "show": bucket}),
        retained=_saved_filters(v),
        types=TYPES,
        when=lambda raw: datetime.fromisoformat(raw) if raw else None,
        **context,
    )


@router.post("/discover/import", response_model=None)
async def read_job(v: Visit, csrf: Text, text: Text = "") -> Response:
    """A draft from one link or text, to check. Nothing is saved yet."""
    check_csrf(v, csrf)
    if v.user is None:
        return redirect(v, "/signin?next=/discover/imported")
    try:
        await _limit(v, "job-import", 20)
        found = await job_import.read(v.session, user_id=v.me.id, raw=text, origin=None)
    except ProblemError as exc:
        return await _import_page(v, status=exc.status, error=explain(v.t, exc), typed=text)
    return await _import_page(
        v, found=found, draft=found["draft"], origin=found["origin"], missing=found["missing"],
        same=found["same"], typed="" if found["draft"] else text,
    )  # fmt: skip


@router.get("/discover/imported", response_model=None)
async def imported(v: Visit, job: str = "") -> Response:
    if v.user is None:
        return redirect(v, "/signin?next=/discover/imported")
    if not job:
        return await _import_page(v)
    row = await job_import.one(v.session, v.me.id, job)
    return await _import_page(
        v, row=row.id, draft=row.draft, origin=row.origin, revision=row.updated_at.isoformat()
    )


@router.post("/discover/imported", response_model=None)
async def keep_job(v: Visit, csrf: Text) -> Response:
    check_csrf(v, csrf)
    form = await v.request.form()
    draft = _pasted(form)
    try:
        origin = json.loads(str(form.get("origin") or "{}"))
    except ValueError:
        origin = {}
    origin = job_import.normalize_origin(
        origin if isinstance(origin, dict) and origin else {"platform": "text"}
    )
    try:
        async with v.session.begin_nested():
            _, new = await job_import.save(v.session, user_id=v.me.id, draft=draft, origin=origin)
    except ProblemError as exc:
        return await _import_page(
            v, status=exc.status, error=explain(v.t, exc), draft=draft, origin=origin
        )
    return redirect(v, f"/discover/imported?done={'saved' if new else 'there'}")


@router.post("/discover/imported/{job_id}", response_model=None)
async def change_job(job_id: str, v: Visit, csrf: Text, do: Text = "save") -> Response:
    check_csrf(v, csrf)
    row = await job_import.one(v.session, v.me.id, job_id, writing=True)
    form = await v.request.form()
    filters = _saved_filters(v)
    suffix = "&" + filters + "#saved" if filters else ""
    revision = row.updated_at.isoformat()
    if "revision" in form and form["revision"] != revision:
        return await _import_page(
            v,
            status=409,
            row=row.id,
            draft=row.draft,
            origin=row.origin,
            revision=revision,
            error=(
                "آگهی در صفحهٔ دیگری تغییر کرده است. آخرین نسخه را بررسی کنید."
                if v.t.locale == "fa"
                else "This job changed in another tab. Review the latest version before continuing."
            ),
        )
    if do == "remove":
        await v.session.delete(row)
        return redirect(v, "/discover/imported?done=removed" + suffix)
    draft = _pasted(form)
    origin = row.origin
    try:
        async with v.session.begin_nested():
            await job_import.change(v.session, user_id=v.me.id, job_id=job_id, draft=draft)
    except ProblemError as exc:
        return await _import_page(
            v,
            status=exc.status,
            error=explain(v.t, exc),
            row=job_id,
            draft=draft,
            origin=origin,
            revision=revision,
        )
    return redirect(v, "/discover/imported?done=changed" + suffix)
