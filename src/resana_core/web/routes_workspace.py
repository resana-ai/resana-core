"""The pages where people set up their workspace: home and briefs, search, API keys, and for an
organization its AI guide, automations, agents, prompts, webhooks, limits, health and access.

Every form works without scripts. A form that fails comes back with what was typed and the reason.
"""

import json
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime
from functools import partial
from typing import Annotated, Any
from urllib.parse import urlencode

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import Response
from sqlalchemy import select
from starlette.datastructures import FormData

from resana_core.agents import service
from resana_core.errors import ProblemError, invalid, not_found
from resana_core.models import ExternalPost, MemoryItem, Org, User, WebhookSubscription
from resana_core.services import (
    access,
    ai_guide,
    ai_usage,
    alerts,
    api_keys,
    automations,
    briefs,
    connectors,
    deliveries,
    health,
    installs,
    library,
    org_agents,
    orgs,
    platform_links,
    recipes,
    schedule,
    search,
    transfer,
    webhooks,
    work,
)
from resana_core.web.core import Visit, Visitor, check_csrf, redirect, render
from resana_core.web.problems import explain, say
from resana_core.web.routes_org import _context, _load

router = APIRouter(include_in_schema=False)
Text = Annotated[str, Form()]
OptText = Annotated[str, Form()]
RECRUITERS = (*orgs.MANAGERS, "recruiter")


def _signed_out(v: Visitor) -> Response | None:
    if v.user is not None:
        return None
    return redirect(v, f"/signin?{urlencode({'next': v.request.url.path})}")


async def _enter(
    v: Visitor, org_id: str, area: str | None = None, *, managers: bool = False
) -> tuple[Org, str, dict[str, Any]] | Response:
    """The org page's shared context, or the answer for someone who may not open it."""
    loaded = await _load(v, org_id)
    if isinstance(loaded, Response):
        return loaded
    org, role = loaded
    if (area and not access.allowed(org, role, area)) or (managers and role not in orgs.MANAGERS):
        return render(
            v,
            "error.html",
            status=403,
            title=v.t("errors.forbidden_title"),
            message=(
                "نقش شما به این بخش دسترسی ندارد. مالک سازمان می‌تواند آن را باز کند."
                if v.t.locale == "fa"
                else "Your role does not include this. An owner can open it for your role."
            ),
        )
    return org, role, await _context(v, org, role)


async def _try(
    v: Visitor, org: Org | None, work_: Callable[[], Awaitable[Any]], *, writes: bool = True
) -> tuple[Any, str | None, int]:
    """The result, or the reason it was refused after everything it wrote is undone. A savepoint
    keeps the rows the page already loaded usable. Work that calls a model commits first and
    writes nothing here (``writes=False``)."""
    try:
        if not writes:
            return await work_(), None, 200
        async with v.session.begin_nested():
            return await work_(), None, 200
    except ProblemError as exc:
        if org is not None:
            await v.session.refresh(org)
        return None, explain(v.t, exc), exc.status


async def _limit(v: Visitor, name: str, limit: int, seconds: int) -> None:
    allowed, retry = await v.rt.limiter.hit(
        f"{name}:{v.me.id}", limit=limit, window_seconds=seconds
    )
    if not allowed:
        raise ProblemError(429, "rate_limited", "too many tries; wait a moment", retry_after=retry)


async def _names(v: Visitor, ids: set[str]) -> dict[str, str]:
    if not ids:
        return {}
    rows = await v.session.execute(select(User.id, User.name).where(User.id.in_(ids)))
    return {uid: name for uid, name in rows}


def _many(form: FormData, name: str) -> list[str]:
    return [str(x) for x in form.getlist(name)]


# ---- home and briefs ------------------------------------------------------------------------------


async def _my_org(v: Visitor, org_id: str) -> tuple[Org | None, str | None, list[dict[str, Any]]]:
    mine = await orgs.my_orgs(v.session, v.me.id)
    # Never replay a bookmarked query or a posted form in some other team.
    if org_id:
        chosen = next((o for o in mine if o["id"] == org_id), None)
        if chosen is None:
            raise not_found("organization")
    else:
        chosen = mine[0] if mine else None
    if chosen is None:
        return None, None, mine
    return await orgs.get_org(v.session, chosen["id"]), chosen["role"], mine


def _first_steps(org_id: str | None, *, fa: bool) -> dict[str, dict[str, str]]:
    """What an empty card says: what will come there, and the page where the person starts it."""
    org = f"/orgs/{org_id}"
    rows = {
        "approvals": ("bot", "/copilot", "وقتی دستیاری بخواهد چیزی بفرستد یا تغییر دهد، اینجا از شما می‌پرسد.", "گفت‌وگو با دستیار", "When an assistant wants to send or change something, it asks you here.", "Ask the assistant"),
        "meetings": ("clock", "/account/calendar", "جلسه‌هایتان را اینجا می‌بینید. ساعت‌های آزادتان را بنویسید.", "ساعت‌های آزاد من", "Meetings booked with you come here. Say when you are free.", "Set my hours"),
        "followups": ("chat", f"{org}/follow-ups", "هر چه از متقاضی‌ها خواسته باشید، پاسخشان اینجا می‌آید.", "پیگیری متقاضی‌ها", "Applicants’ replies to what you asked of them come here.", "Open follow-ups"),
        "applicants": ("add", f"{org}/jobs", "یک آگهی منتشر کنید تا درخواست‌های جدید را اینجا ببینید.", "ساخت آگهی", "Publish a job and new applications show here.", "Post a job"),
        "agents": ("bot", f"{org}/agents", "کارهایی که به دستیارها می‌سپارید و نتیجه‌شان اینجاست.", "دستیارهای سازمان", "Work you give to assistants, and what came of it, shows here.", "See our agents"),
        "automations": ("bolt", f"{org}/automations", "اگر یکی از خودکارسازی‌ها از کار بیفتد، اینجا می‌بینید.", "خودکارسازی‌ها", "An automation that stops or fails shows here.", "Open automations"),
        "notices": ("tune", "/account/notifications#email-settings", "همه را خوانده‌اید. می‌توانید تعیین کنید چه خبری کجا به شما برسد.", "تنظیم اعلان‌ها", "You have read them all. Choose what reaches you, and where.", "Notification settings"),
        "applications": ("search", "/discover", "وضعیت درخواست‌هایی را که می‌فرستید اینجا می‌بینید.", "پیدا کردن شغل", "Applications you send are followed up here.", "Find a job"),
    }  # fmt: skip
    return {
        name: {"icon": mark, "link": link, "text": fa_text if fa else text, "label": fa_label if fa else label}
        for name, (mark, link, fa_text, fa_label, text, label) in rows.items()
    }  # fmt: skip


@router.get("/home", response_model=None)
async def home(v: Visit, org: str = "", saved: str = "") -> Response:
    if gate := _signed_out(v):
        return gate
    row, role, mine = await _my_org(v, org)
    seen = await work.read(v.session, user=v.me, org=row, role=role, locale=v.t.locale)
    order = [card.id for card in seen["cards"]]
    can = work.available(row, role)
    everything = {c: work.TITLES[c][0 if v.t.locale == "fa" else 1] for c in can}
    latest = await briefs.recent(v.session, v.me.id, row.id, 1) if row else []
    return render(
        v,
        "home.html",
        org=row,
        role=role,
        orgs=mine,
        cards=seen["cards"],
        steps=_first_steps(row.id if row else None, fa=v.t.locale == "fa"),
        first=seen["first"],
        order=[*order, *(c for c in can if c not in order)],
        shown=order,
        everything=everything,
        latest=latest[0] if latest else None,
        now=datetime.now(UTC),
        notice=v.t("account.saved") if saved else None,
    )


@router.post("/home/layout", response_model=None)
async def save_home(v: Visit) -> Response:
    form = await v.request.form()
    check_csrf(v, str(form.get("csrf") or ""))
    row, role, _ = await _my_org(v, str(form.get("org") or ""))
    if row is None or role is None or row.id != form.get("org"):
        raise not_found("organization")
    if form.get("do") == "reset":
        cards = None
    else:
        ranks = {}
        for name in work.CARDS:
            place = str(form.get(f"place_{name}") or "")
            ranks[name] = int(place) if place.isascii() and place.isdigit() else 99
        cards = sorted((c for c in _many(form, "card") if c in work.CARDS), key=ranks.__getitem__)
    await work.save_layout(v.session, user_id=v.me.id, org=row, role=role, cards=cards)
    return redirect(v, f"/home?org={row.id}&saved=1")


async def _brief_page(
    v: Visitor, org: Org, role: str, chosen: Any, *, status: int = 200, **more: Any
) -> Response:
    history = await briefs.recent(v.session, v.me.id, org.id)
    plan = briefs.plan_view(await briefs.plan(v.session, v.me.id, org.id))
    can = work.available(org, role)
    return render(
        v,
        "brief.html",
        status=status,
        org=org,
        brief=chosen or (history[0] if history else None),
        history=history,
        plan=plan,
        sections={c: work.TITLES[c][0 if v.t.locale == "fa" else 1] for c in can},
        days=schedule.DAYS,
        has_model=v.rt.llm.configured,
        **more,
    )


@router.get("/home/brief", response_model=None)
async def brief(v: Visit, id: str = "", org: str = "", saved: str = "") -> Response:
    if gate := _signed_out(v):
        return gate
    chosen = await briefs.get(v.session, v.me.id, id) if id else None
    row, role, _ = await _my_org(v, chosen.org_id if chosen else org)
    if row is None or role is None:
        return redirect(v, "/home")
    if chosen and chosen.org_id != row.id:
        raise not_found("brief")
    return await _brief_page(
        v, row, role, chosen, notice=v.t("account.saved") if saved else None, error=None
    )


@router.post("/home/brief", response_model=None)
async def brief_action(v: Visit) -> Response:
    form = await v.request.form()
    check_csrf(v, str(form.get("csrf") or ""))
    row, role, _ = await _my_org(v, str(form.get("org") or ""))
    if row is None or role is None or row.id != form.get("org"):
        raise not_found("organization")
    org, held = row, role
    if form.get("do") == "now":

        async def make() -> Any:
            await _limit(v, "brief", 6, 3600)
            await v.session.commit()  # nothing stays open while the model writes
            slot = "now:" + datetime.now(UTC).isoformat(timespec="minutes")
            return await briefs.prepare(
                v.rt, user_id=v.me.id, org_id=org.id, slot=slot, notify=False
            )

        made, error, status = await _try(v, org, make, writes=False)
        if error:
            return await _brief_page(v, org, held, None, status=status, error=error, notice=None)
        return redirect(v, f"/home/brief?org={org.id}" + (f"&id={made.id}" if made else ""))

    async def save() -> Any:
        return await briefs.save_plan(
            v.session,
            user=v.me,
            org=org,
            role=held,
            raw={
                "enabled": form.get("enabled") == "on",
                "schedule": {"days": _many(form, "day"), "at": form.get("at")},
                "sections": _many(form, "section"),
                "email": form.get("email") == "on",
                "use_ai": form.get("use_ai") == "on",
            },
        )

    _, error, status = await _try(v, org, save)
    if error:
        return await _brief_page(v, org, held, None, status=status, error=error, notice=None)
    return redirect(v, f"/home/brief?org={org.id}&saved=1")


# ---- search ---------------------------------------------------------------------------------------


@router.get("/search", response_model=None)
async def find(
    v: Visit,
    q: str = "",
    org: str = "",
    kind: str = "",
    page: int = 1,
    since: str = "",
    until: str = "",
) -> Response:
    if gate := _signed_out(v):
        return gate
    row, role, mine = await _my_org(v, org)
    found, records, error = None, None, None
    products = (await v.rt.registry()).products
    searchable: list[str] = []
    only = kind.removeprefix("product:") if kind.startswith("product:") else None
    dated = bool(since or until)
    zone = v.me.timezone or "Asia/Tehran"
    if row is not None and role is not None:
        reader = search.reader(v.rt, user=v.me, org_id=row.id)
        searchable = [
            key
            for key in await v.rt.ai.tools.used(reader)
            if products[key].tools.get(search.TOOL) == "read"
        ]
    if row is not None and role is not None and q.strip():
        where, held = row, role

        async def look() -> Any:
            return await search.find(
                v.session,
                org=where,
                role=held,
                user_id=v.me.id,
                q=q,
                kind=kind if kind in search.KINDS else None,
                page=page,
                since=since,
                until=until,
                tz=zone,
                locale=v.t.locale,
            )

        if dated and (kind == "products" or only is not None):
            error = (
                "برای جست‌وجو در محصول‌ها تاریخ‌ها را پاک کنید."
                if v.t.locale == "fa"
                else "Remove the dates to search connected products."
            )
        elif dated:
            try:
                search.day_bounds(since, until, zone)
            except ProblemError:
                error = (
                    "تاریخ‌ها را بررسی کنید. تاریخ پایان باید برابر یا بعد از تاریخ شروع باشد."
                    if v.t.locale == "fa"
                    else "Check both dates. The end must be on or after the start."
                )
        if not error and kind != "products" and only is None:
            found, error, _ = await _try(v, row, look, writes=False)
            if dated and found:
                for group in found["groups"].values():
                    for record in group:
                        record["day"] = v.t.date(date.fromisoformat(record["created_on"]))
        if not dated and error is None and (kind in ("", "products") or only is not None):
            principal = search.reader(v.rt, user=v.me, org_id=row.id)
            await v.session.commit()  # the products answer in their own time

            async def ask() -> Any:
                await _limit(v, "search", 40, 60)
                return await search.products(
                    v.rt.ai.tools, principal, q, only=only, locale=v.t.locale
                )

            records, error, _ = await _try(v, row, ask, writes=False)
    return render(
        v,
        "search.html",
        org=row,
        orgs=mine,
        q=q[:80],
        kind=kind,
        since=since[:10],
        until=until[:10],
        zone=zone,
        found=found,
        records=records,
        products=products,
        searchable=searchable,
        error=error,
    )


# ---- API keys -------------------------------------------------------------------------------------


async def _keys_page(v: Visitor, *, status: int = 200, **more: Any) -> Response:
    mine = []
    for item in await orgs.my_orgs(v.session, v.me.id):
        row = await orgs.get_org(v.session, item["id"])
        if access.allowed(row, item["role"], "api_keys"):
            mine.append(item)
    context = {"typed": {}, "secret": None, "error": None, "notice": None} | more
    return render(
        v,
        "account/keys.html",
        status=status,
        section="keys",
        orgs=mine,
        names={o["id"]: o["name"] for o in await orgs.my_orgs(v.session, v.me.id)},
        keys=[api_keys.view(k) for k in await api_keys.mine(v.session, v.me.id)],
        scopes=[(s, api_keys.label(s, v.t.locale)) for s in api_keys.ALLOWED],
        periods=api_keys.DAYS,
        api=v.rt.settings.public_url.rstrip("/") + "/platform/v1",
        **context,
    )


@router.get("/account/keys", response_model=None)
async def keys(v: Visit, revoked: str = "") -> Response:
    if gate := _signed_out(v):
        return gate
    done = "کلید لغو شد." if v.t.locale == "fa" else "The key was revoked."
    return await _keys_page(v, notice=done if revoked else None)


@router.post("/account/keys", response_model=None)
async def make_key(v: Visit) -> Response:
    form = await v.request.form()
    check_csrf(v, str(form.get("csrf") or ""))
    org_id, name, wanted = (
        str(form.get("org") or ""),
        str(form.get("name") or ""),
        _many(form, "scope"),
    )
    days = str(form.get("days") or "")

    async def make() -> Any:
        return await api_keys.create(
            v.session,
            user=v.me,
            org_id=org_id,
            name=name,
            wanted=wanted,
            days=int(days) if days.isascii() and days.isdigit() else 0,
        )

    made, error, status = await _try(v, None, make)
    if error:
        typed = {"org": org_id, "name": name, "scopes": wanted, "days": days}
        return await _keys_page(v, status=status, error=error, typed=typed)
    return await _keys_page(v, status=201, secret=made[1])


@router.post("/account/keys/{key_id}/revoke", response_model=None)
async def revoke_key(key_id: str, v: Visit, csrf: Text) -> Response:
    check_csrf(v, csrf)
    await api_keys.revoke(v.session, user=v.me, key_id=key_id)
    return redirect(v, "/account/keys?revoked=1")


# ---- AI guide, memory and use ---------------------------------------------------------------------


async def _guide_page(
    v: Visitor, org: Org, ctx: dict[str, Any], *, status: int = 200, compare: str = "", **more: Any
) -> Response:
    history = await ai_guide.history(v.session, org.id)
    notes = (
        await v.session.scalars(
            select(MemoryItem)
            .where(MemoryItem.org_id == org.id, MemoryItem.user_id == "")
            .order_by(MemoryItem.updated_at.desc())
            .limit(100)
        )
    ).all()
    current = history[0] if history else None
    proposed = None
    if compare:
        proposed = next((g for g in history[1:] if str(g.version) == compare), None)
        if not proposed:
            raise not_found("version")
    context = {"typed": None, "error": None, "notice": None} | more
    return render(
        v,
        "orgs/ai.html",
        status=status,
        section="ai",
        guide=ai_guide.view(current),
        proposed=proposed,
        changes=ai_guide.changes(current, proposed) if current and proposed else {},
        future=ai_guide.text_of(proposed.body) if proposed else "",
        preview=ai_guide.text_of(current.body) if current else "",
        history=history,
        names=await _names(v, {g.created_by for g in history if g.created_by}),
        notes=notes,
        limits={"voice": ai_guide.VOICE, **{k: n for k, (n, _) in ai_guide.LISTS.items()}},
        **ctx,
        **context,
    )


@router.get("/orgs/{org_id}/ai", response_model=None)
async def ai_page(org_id: str, v: Visit, saved: str = "", compare: str = "") -> Response:
    entered = await _enter(v, org_id, "ai_guide")
    if isinstance(entered, Response):
        return entered
    org, _, ctx = entered
    return await _guide_page(
        v, org, ctx, compare=compare, notice=v.t("account.saved") if saved else None
    )


@router.post("/orgs/{org_id}/ai", response_model=None)
async def save_ai(org_id: str, v: Visit) -> Response:
    form = await v.request.form()
    check_csrf(v, str(form.get("csrf") or ""))
    entered = await _enter(v, org_id, "ai_guide")
    if isinstance(entered, Response):
        return entered
    org, role, ctx = entered
    typed = {k: str(form.get(k) or "") for k in ("voice", *ai_guide.LISTS)}
    base = str(form.get("version") or "0")
    version = int(base) if len(base) <= 9 and base.isascii() and base.isdigit() else 0
    do = str(form.get("do") or "save")

    async def change() -> Any:
        if do == "restore":
            old = str(form.get("restore") or "")
            return await ai_guide.restore(
                v.session,
                org_id=org.id,
                actor_id=v.me.id,
                version=int(old) if len(old) <= 9 and old.isascii() and old.isdigit() else 0,
                base=version,
            )
        if do in ("remember", "forget") and role not in orgs.MANAGERS:
            raise ProblemError(
                403, "forbidden", "your role in this organization does not include this"
            )
        if do == "remember":
            return await service.remember(
                v.session,
                v.rt.settings,
                org_id=org.id,
                user_id="",
                agent="*",
                key=str(form.get("key") or ""),
                value=str(form.get("value") or "")[:2000],
                source=v.me.id,
            )
        if do == "forget":
            return await service.forget(
                v.session,
                org_id=org.id,
                user_id=v.me.id,
                item_id=str(form.get("item") or ""),
                manager=True,
            )
        return await ai_guide.save(
            v.session, org_id=org.id, actor_id=v.me.id, body=dict(typed), version=version
        )

    _, error, status = await _try(v, org, change)
    if error:
        return await _guide_page(
            v, org, ctx, status=status, error=error, typed=typed if do == "save" else None
        )
    return redirect(v, f"/orgs/{org.id}/ai?saved=1")


async def _usage_page(
    v: Visitor, org: Org, ctx: dict[str, Any], days: int, *, status: int = 200, **more: Any
) -> Response:
    chosen = days if days in ai_usage.PERIODS else 30
    context = {"error": None, "notice": None} | more
    return render(
        v,
        "orgs/usage.html",
        status=status,
        section="usage",
        report=await ai_usage.report(v.session, org.id, days=chosen, tz=v.me.timezone),
        failures=await ai_usage.failures(v.session, org.id),
        periods=ai_usage.PERIODS,
        warning=ai_usage.warning_settings(org) if ctx["manager"] else {},
        warning_choices=ai_usage.WARNINGS,
        managers=await ai_usage.managers(v.session, org.id) if ctx["manager"] else [],
        has_model=v.rt.llm.configured,
        **ctx,
        **context,
    )


@router.get("/orgs/{org_id}/ai/usage", response_model=None)
async def usage_page(org_id: str, v: Visit, days: int = 30, saved: str = "") -> Response:
    entered = await _enter(v, org_id, "usage")
    if isinstance(entered, Response):
        return entered
    org, _, ctx = entered
    return await _usage_page(v, org, ctx, days, notice=v.t("account.saved") if saved else None)


@router.post("/orgs/{org_id}/ai/usage", response_model=None)
async def save_usage(
    org_id: str, v: Visit, csrf: Text, monthly_tokens: OptText = "", paused: OptText = ""
) -> Response:
    check_csrf(v, csrf)
    entered = await _enter(v, org_id, managers=True)
    if isinstance(entered, Response):
        return entered
    org, _, ctx = entered
    most = monthly_tokens.strip().replace(",", "").replace("٬", "")
    form = await v.request.form()
    percent = str(form.get("warning_percent") or "").strip()

    async def change() -> Any:
        if most and (not most.isdecimal() or len(most) > 10):
            raise invalid("must be a number", field="monthly_tokens")
        if percent and (not percent.isdecimal() or len(percent) > 2):
            raise invalid("choose a monthly cap and a warning threshold")
        return await ai_usage.save_limits(
            v.session,
            org_id=org.id,
            actor_id=v.me.id,
            paused=paused == "on",
            monthly_tokens=int(most) if most else None,
            warning_percent=int(percent) if percent else None,
            recipients=_many(form, "warning_recipient"),
        )

    _, error, status = await _try(v, org, change)
    if error:
        return await _usage_page(v, org, ctx, 30, status=status, error=error)
    return redirect(v, f"/orgs/{org.id}/ai/usage?saved=1")


# ---- automations ----------------------------------------------------------------------------------


def _rule_from(form: FormData) -> dict[str, Any]:
    """The rule a form describes. Rows left empty are not rows."""
    kind = str(form.get("trigger") or "event")
    trigger: dict[str, Any] = (
        {"type": "schedule", "days": _many(form, "day"), "at": str(form.get("at") or "")}
        if kind == "schedule"
        else {"type": "event", "event": str(form.get("event") or "")}
    )
    rows = zip(
        _many(form, "cond_field"), _many(form, "cond_op"), _many(form, "cond_value"), strict=False
    )
    conditions = [
        {"field": f.strip(), "op": op, "value": value.strip()} for f, op, value in rows if f.strip()
    ]
    actions = []
    given = zip(
        _many(form, "act_type"),
        _many(form, "act_to"),
        _many(form, "act_agent"),
        _many(form, "act_text"),
        _many(form, "act_channel"),
        _many(form, "act_webhook"),
        strict=False,
    )
    for name, to, agent, text, channel, hook in given:
        if name == "notify" and text.strip():
            actions.append({"type": "notify", "to": to, "text": text.strip()})
        elif name == "agent" and text.strip():
            actions.append({"type": "agent", "agent": agent, "message": text.strip()})
        elif name == "channel" and text.strip():
            actions.append({"type": "channel", "connection": channel, "text": text.strip()})
        elif name == "applicant" and text.strip():
            actions.append({"type": "applicant", "text": text.strip()})
        elif name == "webhook" and hook:
            actions.append({"type": "webhook", "webhook": hook})
    return {
        "name": str(form.get("name") or ""),
        "trigger": trigger,
        "conditions": conditions,
        "ask_first": form.get("ask_first") == "on",
        "send_without_asking": form.get("send_without_asking") == "on",
        "actions": actions,
        "max_per_day": str(form.get("max_per_day") or "50"),
        "sentence": str(form.get("sentence") or ""),
    }


async def _agent_choices(v: Visitor, org_id: str) -> list[tuple[str, str]]:
    fixed = v.rt.ai.definitions.get(await v.rt.registry(), "resana.hire_copilot")
    out = [("resana.hire_copilot", fixed.name.get(v.t.locale) or fixed.id)] if fixed else []
    rows = await org_agents.visible(v.session, org_id, v.me.id)
    return out + [(org_agents.ref(r), r.name) for r in rows if r.status == "active"]


async def _events(v: Visitor, org_id: str) -> set[str]:
    return {e for names in (await alerts.groups(v.session, org_id)).values() for e in names}


EMPTY_RULE: dict[str, Any] = {
    "name": "",
    "trigger": {"type": "event", "event": ""},
    "conditions": [],
    "ask_first": False,
    "actions": [],
    "max_per_day": 50,
    "sentence": "",
}


async def _rule_page(
    v: Visitor,
    org: Org,
    ctx: dict[str, Any],
    row: Any,
    rule: dict[str, Any],
    *,
    status: int = 200,
    **more: Any,
) -> Response:
    context: dict[str, Any] = {
        "error": None, "notice": None, "trial": None, "questions": [], "drafted": None,
    } | more  # fmt: skip
    runs = await automations.runs(v.session, org.id, row.id, 20) if row else []
    owner = await v.session.get(User, row.owner_id) if row else None
    posts = {
        p.id: p
        for p in await v.session.scalars(
            select(ExternalPost).where(
                ExternalPost.org_id == org.id, ExternalPost.source.in_([r.id for r in runs])
            )
        )
    }
    kind = connectors.CHANNEL_KIND
    return render(
        v,
        "orgs/automation.html",
        status=status,
        section="automations",
        row=row,
        owner=owner.name if owner else None,
        rule=rule,
        catalogue=await automations.catalogue(v.session, org.id, v.t.locale),
        agents=await _agent_choices(v, org.id),
        agent_names=dict(await _agent_choices(v, org.id)),
        ops=automations.OPS,
        audiences=automations.AUDIENCES,
        days=schedule.DAYS,
        runs=runs,
        posts=posts,
        channels=[
            (c.id, f"{c.provider.title()}: {c.display_name}")
            for c in await connectors.list_connections(v.session, org.id, kind)
            if c.status == "active" and c.provider in connectors.MESSENGERS
        ],
        hooks=(
            await v.session.scalars(
                select(WebhookSubscription).where(
                    WebhookSubscription.org_id == org.id, WebhookSubscription.status == "active"
                )
            )
        ).all(),
        say=partial(say, v.t),
        has_model=v.rt.llm.configured,
        **ctx,
        **context,
    )


@router.get("/orgs/{org_id}/automations", response_model=None)
async def automation_list(org_id: str, v: Visit, deleted: str = "") -> Response:
    entered = await _enter(v, org_id, "automations")
    if isinstance(entered, Response):
        return entered
    org, _, ctx = entered
    rows = await automations.listing(v.session, org.id)
    recent = await automations.runs(v.session, org.id, None, 200)
    last: dict[str, Any] = {}
    for run in recent:
        last.setdefault(run.automation_id, run)
    gone = "خودکارسازی حذف شد." if v.t.locale == "fa" else "The automation was deleted."
    return render(
        v,
        "orgs/automations.html",
        recipes=recipes.offered(await _events(v, org.id), v.t.locale),
        section="automations",
        rows=rows,
        last=last,
        names=await _names(v, {r.owner_id for r in rows}),
        has_model=v.rt.llm.configured,
        error=None,
        notice=gone if deleted else None,
        **ctx,
    )


@router.get("/orgs/{org_id}/automations/{automation_id}", response_model=None)
async def automation_page(
    org_id: str, automation_id: str, v: Visit, saved: str = "", event: str = "", recipe: str = ""
) -> Response:
    entered = await _enter(v, org_id, "automations")
    if isinstance(entered, Response):
        return entered
    org, _, ctx = entered
    if automation_id == "new":
        rule = {**EMPTY_RULE, "trigger": {"type": "event", "event": event[:140]}}
        if recipe:
            rule |= recipes.rule(recipe, await _events(v, org.id), v.t.locale) or {}
        return await _rule_page(v, org, ctx, None, rule)
    row = await automations.get(v.session, org.id, automation_id)
    rule = {**automations.raw_of(row), "sentence": row.sentence or ""}
    return await _rule_page(v, org, ctx, row, rule, notice=v.t("account.saved") if saved else None)


@router.post("/orgs/{org_id}/automations/{automation_id}", response_model=None)
async def automation_action(org_id: str, automation_id: str, v: Visit) -> Response:
    form = await v.request.form()
    check_csrf(v, str(form.get("csrf") or ""))
    entered = await _enter(v, org_id, "automations")
    if isinstance(entered, Response):
        return entered
    org, _, ctx = entered
    row = (
        None if automation_id == "new" else await automations.get(v.session, org.id, automation_id)
    )
    do = str(form.get("do") or "save")
    base = f"/orgs/{org.id}/automations"
    rule = _rule_from(form)

    if do == "draft":

        async def propose() -> Any:
            await _limit(v, "automation-draft", 10, 600)
            return await automations.draft(
                v.session,
                v.rt,
                org_id=org.id,
                actor=v.me,
                sentence=str(form.get("sentence") or ""),
                locale=v.t.locale,
            )

        made, error, status = await _try(v, org, propose, writes=False)
        if row is not None:
            await v.session.refresh(row)
        if error:
            return await _rule_page(v, org, ctx, row, rule, status=status, error=error)
        proposal = {**EMPTY_RULE, **made["draft"], "sentence": made["sentence"]}
        problem = made["problem"]
        reason = (
            explain(
                v.t,
                invalid(problem["detail"], field=problem["field"] or ""),
            )
            if problem
            else None
        )
        return await _rule_page(
            v,
            org,
            ctx,
            row,
            proposal,
            questions=made["questions"],
            drafted=made["model"],
            error=reason,
        )
    if do == "try":

        async def dry() -> Any:
            return await automations.trial(v.session, v.rt, org_id=org.id, actor=v.me, raw=rule)

        result, error, status = await _try(v, org, dry)
        return await _rule_page(v, org, ctx, row, rule, status=status, error=error, trial=result)

    async def change() -> Any:
        if do in ("resume", "pause") and row is not None:
            return await automations.set_status(
                v.session, v.rt, org.id, row.id, v.me, do == "resume"
            )
        if do == "delete" and row is not None:
            return await automations.remove(v.session, org.id, row.id, v.me)
        revision = str(form.get("revision") or "")
        return await automations.save(
            v.session,
            v.rt,
            org_id=org.id,
            actor=v.me,
            raw=rule,
            automation_id=row.id if row else None,
            revision=int(revision) if row and revision.isdigit() else None,
            active=True if do == "save_on" else None,
        )

    made, error, status = await _try(v, org, change)
    if error:
        if row is not None:
            await v.session.refresh(row)
            if do in ("resume", "pause", "delete"):
                rule = {**automations.raw_of(row), "sentence": row.sentence or ""}
        return await _rule_page(v, org, ctx, row, rule, status=status, error=error)
    if do == "delete":
        return redirect(v, f"{base}?deleted=1")
    return redirect(v, f"{base}/{made.id}?saved=1")


# ---- the organization's agents --------------------------------------------------------------------


EMPTY_AGENT: dict[str, Any] = {
    "name": "", "purpose": "", "instructions": "", "tools": [], "autonomy": "act_with_approval",
    "limits": {}, "schedule": None, "task": "", "shared": True,
}  # fmt: skip


def _agent_from(form: FormData) -> dict[str, Any]:
    timed = form.get("scheduled") == "on"
    return {
        "name": str(form.get("name") or ""),
        "purpose": str(form.get("purpose") or ""),
        "instructions": str(form.get("instructions") or ""),
        "tools": _many(form, "tool"),
        "autonomy": str(form.get("autonomy") or ""),
        "limits": {k: str(form.get(k) or "").strip() for k in org_agents.LIMITS},
        "schedule": {"days": _many(form, "day"), "at": str(form.get("at") or "")}
        if timed
        else None,
        "task": str(form.get("task") or ""),
        "shared": form.get("shared") == "on",
    }


async def _agent_page(
    v: Visitor,
    org: Org,
    role: str,
    ctx: dict[str, Any],
    row: Any,
    values: dict[str, Any],
    *,
    status: int = 200,
    **more: Any,
) -> Response:
    owner = await v.session.get(User, row.owner_id) if row else None
    groups: dict[str, list[dict[str, Any]]] = {}
    for tool in await org_agents.tool_catalogue(v.session, v.rt, org.id, v.t.locale):
        groups.setdefault(tool["product"], []).append(tool)
    context = {"error": None, "notice": None} | more
    return render(
        v,
        "orgs/agent.html",
        status=status,
        section="agents",
        row=row,
        ref=org_agents.ref(row) if row else None,
        owner=owner.name if owner else None,
        agent=values,
        groups=groups,
        modes=org_agents.MODES,
        bounds=org_agents.LIMITS,
        days=schedule.DAYS,
        may_edit=access.allowed(org, role, "agents")
        and (row is None or row.owner_id == v.me.id or role in orgs.MANAGERS),
        runs=await org_agents.runs_of(v.session, org.id, org_agents.ref(row), v.me.id, role)
        if row
        else [],
        has_model=v.rt.llm.configured,
        **ctx,
        **context,
    )


@router.get("/orgs/{org_id}/agents", response_model=None)
async def agent_list(org_id: str, v: Visit, deleted: str = "") -> Response:
    entered = await _enter(v, org_id)
    if isinstance(entered, Response):
        return entered
    org, role, ctx = entered
    rows = await org_agents.visible(v.session, org.id, v.me.id)
    gone = "دستیار حذف شد." if v.t.locale == "fa" else "The agent was deleted."
    return render(
        v,
        "orgs/agents.html",
        section="agents",
        rows=rows,
        may_make=access.allowed(org, role, "agents"),
        names=await _names(v, {r.owner_id for r in rows}),
        has_model=v.rt.llm.configured,
        error=None,
        notice=gone if deleted else None,
        **ctx,
    )


@router.get("/orgs/{org_id}/agents/{agent_id}", response_model=None)
async def agent_page(org_id: str, agent_id: str, v: Visit, saved: str = "") -> Response:
    entered = await _enter(v, org_id, "agents" if agent_id == "new" else None)
    if isinstance(entered, Response):
        return entered
    org, role, ctx = entered
    if agent_id == "new":
        return await _agent_page(v, org, role, ctx, None, EMPTY_AGENT)
    row = await org_agents.get(v.session, org.id, agent_id, v.me.id)
    return await _agent_page(
        v,
        org,
        role,
        ctx,
        row,
        org_agents.view(row),
        notice=v.t("account.saved") if saved else None,
    )


@router.post("/orgs/{org_id}/agents/{agent_id}", response_model=None)
async def agent_action(org_id: str, agent_id: str, v: Visit) -> Response:
    form = await v.request.form()
    check_csrf(v, str(form.get("csrf") or ""))
    entered = await _enter(v, org_id, "agents")
    if isinstance(entered, Response):
        return entered
    org, role, ctx = entered
    row = None if agent_id == "new" else await org_agents.get(v.session, org.id, agent_id, v.me.id)
    do = str(form.get("do") or "save")
    values = _agent_from(form)

    async def change() -> Any:
        if do in ("resume", "pause") and row is not None:
            return await org_agents.set_status(v.session, org.id, row.id, v.me, do == "resume")
        if do == "delete" and row is not None:
            return await org_agents.remove(v.session, org.id, row.id, v.me)
        revision = str(form.get("revision") or "")
        return await org_agents.save(
            v.session,
            v.rt,
            org_id=org.id,
            actor=v.me,
            raw=values,
            agent_id=row.id if row else None,
            revision=int(revision) if row and revision.isdigit() else None,
        )

    made, error, status = await _try(v, org, change)
    if error:
        if row is not None:
            await v.session.refresh(row)
            if do != "save":
                values = org_agents.view(row)
        return await _agent_page(v, org, role, ctx, row, values, status=status, error=error)
    if do == "delete":
        return redirect(v, f"/orgs/{org.id}/agents?deleted=1")
    return redirect(v, f"/orgs/{org.id}/agents/{made.id}?saved=1")


# ---- saved prompts --------------------------------------------------------------------------------


async def _prompt_page(
    v: Visitor,
    org: Org,
    role: str,
    ctx: dict[str, Any],
    row: Any,
    typed: dict[str, Any] | None = None,
    *,
    status: int = 200,
    **more: Any,
) -> Response:
    history = await library.versions(v.session, row.id) if row else []
    used = next((h for h in history if row and h.version == row.version), None)
    values = typed or {
        "title": row.title if row else "",
        "text": used.text if used else "",
        "shared": row.shared if row else False,
        "note": "",
    }
    context = {"error": None, "notice": None} | more
    return render(
        v,
        "orgs/prompt.html",
        status=status,
        section="prompts",
        row=row,
        prompt=values,
        history=history,
        blanks=library.blanks(values["text"]),
        names=await _names(v, {h.created_by for h in history if h.created_by}),
        may_edit=access.allowed(org, role, "prompts")
        and (row is None or row.owner_id == v.me.id or role in orgs.MANAGERS),
        **ctx,
        **context,
    )


@router.get("/orgs/{org_id}/prompts", response_model=None)
async def prompt_list(org_id: str, v: Visit, deleted: str = "") -> Response:
    entered = await _enter(v, org_id)
    if isinstance(entered, Response):
        return entered
    org, role, ctx = entered
    rows = await library.listing(v.session, org.id, v.me.id)
    gone = "دستور حذف شد." if v.t.locale == "fa" else "The prompt was deleted."
    return render(
        v,
        "orgs/prompts.html",
        section="prompts",
        rows=rows,
        names=await _names(v, {p.owner_id for p, _ in rows}),
        may_make=access.allowed(org, role, "prompts"),
        error=None,
        notice=gone if deleted else None,
        **ctx,
    )


@router.get("/orgs/{org_id}/prompts/{prompt_id}", response_model=None)
async def prompt_page(org_id: str, prompt_id: str, v: Visit, saved: str = "") -> Response:
    entered = await _enter(v, org_id, "prompts" if prompt_id == "new" else None)
    if isinstance(entered, Response):
        return entered
    org, role, ctx = entered
    row = None if prompt_id == "new" else await library.get(v.session, org.id, prompt_id, v.me.id)
    return await _prompt_page(
        v, org, role, ctx, row, notice=v.t("account.saved") if saved else None
    )


@router.post("/orgs/{org_id}/prompts/{prompt_id}", response_model=None)
async def prompt_action(org_id: str, prompt_id: str, v: Visit) -> Response:
    form = await v.request.form()
    check_csrf(v, str(form.get("csrf") or ""))
    entered = await _enter(v, org_id, "prompts")
    if isinstance(entered, Response):
        return entered
    org, role, ctx = entered
    row = None if prompt_id == "new" else await library.get(v.session, org.id, prompt_id, v.me.id)
    do = str(form.get("do") or "save")
    typed: dict[str, Any] = {
        "title": str(form.get("title") or ""),
        "text": str(form.get("text") or "").replace("\r\n", "\n"),
        "shared": form.get("shared") == "on",
        "note": str(form.get("note") or ""),
    }

    async def change() -> Any:
        if do == "delete" and row is not None:
            return await library.remove(v.session, org.id, row.id, v.me.id)
        if do == "use" and row is not None:
            number = str(form.get("use") or "")
            return await library.use_version(
                v.session,
                org.id,
                row.id,
                v.me.id,
                int(number) if number.isascii() and number.isdigit() else 0,
            )
        base = str(form.get("version") or "")
        return await library.save(
            v.session,
            org_id=org.id,
            user_id=v.me.id,
            prompt_id=row.id if row else None,
            base=int(base) if row and base.isdigit() else None,
            **typed,
        )

    made, error, status = await _try(v, org, change)
    if error:
        if row is not None:
            await v.session.refresh(row)
        return await _prompt_page(
            v, org, role, ctx, row, typed if do == "save" else None, status=status, error=error
        )
    if do == "delete":
        return redirect(v, f"/orgs/{org.id}/prompts?deleted=1")
    return redirect(v, f"/orgs/{org.id}/prompts/{made.id}?saved=1")


# ---- webhooks -------------------------------------------------------------------------------------


async def _hook_page(
    v: Visitor, org: Org, ctx: dict[str, Any], sub: Any, *, status: int = 200, **more: Any
) -> Response:
    groups = await alerts.groups(v.session, org.id)
    context = {"typed": None, "secret": None, "error": None, "notice": None} | more
    return render(
        v,
        "orgs/webhook.html",
        status=status,
        section="webhooks",
        sub=sub,
        groups=groups,
        deliveries=await webhooks.deliveries(v.session, sub, 30) if sub else [],
        outcomes=webhooks.OUTCOMES,
        can_retry=webhooks.can_retry,
        **ctx,
        **context,
    )


@router.get("/orgs/{org_id}/webhooks", response_model=None)
async def hook_list(org_id: str, v: Visit, deleted: str = "") -> Response:
    entered = await _enter(v, org_id, managers=True)
    if isinstance(entered, Response):
        return entered
    org, _, ctx = entered
    rows = (
        await v.session.scalars(
            select(WebhookSubscription)
            .where(WebhookSubscription.org_id == org.id, WebhookSubscription.status != "deleted")
            .order_by(WebhookSubscription.created_at.desc())
        )
    ).all()
    gone = "وب‌هوک حذف شد." if v.t.locale == "fa" else "The webhook was deleted."
    return render(
        v,
        "orgs/webhooks.html",
        section="webhooks",
        rows=rows,
        error=None,
        notice=gone if deleted else None,
        **ctx,
    )


@router.get("/orgs/{org_id}/webhooks/{sub_id}", response_model=None)
async def hook_page(org_id: str, sub_id: str, v: Visit, saved: str = "") -> Response:
    entered = await _enter(v, org_id, managers=True)
    if isinstance(entered, Response):
        return entered
    org, _, ctx = entered
    sub = None if sub_id == "new" else await webhooks.get(v.session, org.id, sub_id)
    done = {
        "1": v.t("account.saved"),
        "retry": "ارسال دوباره با همان شناسه در صف است."
        if v.t.locale == "fa"
        else "Retry queued with the original event ID.",
        "test": "پیام آزمایشی در راه است؛ نتیجه را پایین صفحه ببینید."
        if v.t.locale == "fa"
        else "A test delivery is queued; its result appears below.",
    }
    return await _hook_page(v, org, ctx, sub, notice=done.get(saved))


@router.post("/orgs/{org_id}/webhooks/{sub_id}", response_model=None)
async def hook_action(org_id: str, sub_id: str, v: Visit) -> Response:
    form = await v.request.form()
    check_csrf(v, str(form.get("csrf") or ""))
    entered = await _enter(v, org_id, managers=True)
    if isinstance(entered, Response):
        return entered
    org, _, ctx = entered
    sub = None if sub_id == "new" else await webhooks.get(v.session, org.id, sub_id)
    do = str(form.get("do") or "save")
    chosen = _many(form, "event")
    owners = {e.split(".", 1)[0] for e in chosen}
    typed: dict[str, Any] = {
        "product": sub.product if sub else next(iter(sorted(owners)), "core"),
        "url": str(form.get("url") or "").strip(),
        "events": chosen,
        "description": str(form.get("description") or ""),
    }
    actor = {"type": "user", "id": v.me.id}

    async def change() -> Any:
        if sub is None:
            groups = await alerts.groups(v.session, org.id)
            if len(owners) > 1:
                raise invalid("choose the events of one product", field="events")
            if typed["product"] not in groups:
                raise invalid("choose an event of an installed product", field="events")
            return await webhooks.create(
                v.session,
                v.rt,
                org_id=org.id,
                product=typed["product"],
                url=typed["url"],
                events=[e for e in typed["events"] if e in groups[typed["product"]]],
                actor=actor,
                description=typed["description"],
            )
        if do == "retry":
            await _limit(v, "webhook-retry", 10, 60)
            await webhooks.retry(
                v.session,
                sub,
                str(form.get("delivery_id") or ""),
                str(form.get("attempts") or ""),
                actor,
            )
            return sub, None
        if do == "rotate":
            return sub, await webhooks.rotate(v.session, sub, actor)
        if do == "test":
            await _limit(v, "webhook-test", 5, 60)
            await webhooks.send_test(v.session, v.rt, sub)
            return sub, None
        if do in ("pause", "resume"):
            return await webhooks.update(
                v.session, v.rt, sub, actor=actor, active=do == "resume"
            ), None
        if do == "delete":
            sub.status = "deleted"
            await webhooks.note_deleted(v.session, sub, actor)
            return sub, None
        return await webhooks.update(
            v.session,
            v.rt,
            sub,
            actor=actor,
            url=typed["url"],
            events=typed["events"],
            description=typed["description"],
        ), None

    made, error, status = await _try(v, org, change)
    if error:
        if sub is not None:
            await v.session.refresh(sub)
        return await _hook_page(
            v, org, ctx, sub, status=status, error=error, typed=typed if do == "save" else None
        )
    row, secret = made
    if do == "delete":
        return redirect(v, f"/orgs/{org.id}/webhooks?deleted=1")
    if secret:
        return await _hook_page(v, org, ctx, row, status=201, secret=secret)
    done = do if do in ("test", "retry") else "1"
    anchor = "#log" if done in ("test", "retry") else ""
    return redirect(v, f"/orgs/{org.id}/webhooks/{row.id}?saved={done}{anchor}")


# ---- health, access, export and import ------------------------------------------------------------


@router.get("/orgs/{org_id}/health", response_model=None)
async def health_page(org_id: str, v: Visit) -> Response:
    entered = await _enter(v, org_id, managers=True)
    if isinstance(entered, Response):
        return entered
    org, _, ctx = entered
    return await _health_page(v, org, ctx)


async def _health_page(
    v: Visitor, org: Org, ctx: dict[str, Any], *, status: int = 200, **more: Any
) -> Response:
    installed = set(await installs.products_of(v.session, org.id))
    context = {"error": None, "notice": None} | more
    return render(
        v,
        "orgs/health.html",
        status=status,
        section="health",
        report=await health.report(v.session, v.rt, org.id),
        services=await platform_links.overview(v.session, v.rt, org.id, installed),
        posts=await platform_links.channels(v.session, org.id),
        own=await connectors.list_connections(v.session, org.id),
        **ctx,
        **context,
    )


@router.post("/orgs/{org_id}/health/test", response_model=None)
async def test_connection(org_id: str, v: Visit, csrf: Text, name: Text) -> Response:
    check_csrf(v, csrf)
    entered = await _enter(v, org_id, managers=True)
    if isinstance(entered, Response):
        return entered
    org, _, ctx = entered

    async def ask() -> Any:
        await _limit(v, "connection-test", 10, 600)
        return await platform_links.test(v.session, v.rt, org_id=org.id, name=name, actor=v.me)

    said, error, status = await _try(v, org, ask)
    if error:
        return await _health_page(v, org, ctx, status=status, error=error)
    works = "کار می‌کند" if v.t.locale == "fa" else "It works"
    return await _health_page(v, org, ctx, notice=f"{works}: {said['detail']}")


def _moment(raw: str) -> datetime | None:
    try:
        found = datetime.fromisoformat(raw) if raw else None
    except ValueError:
        return None
    return found if found is None or found.tzinfo else found.replace(tzinfo=UTC)


async def _deliveries_page(
    v: Visitor, org: Org, ctx: dict[str, Any], *, status: int = 200, **more: Any
) -> Response:
    asked = v.request.query_params
    channel, state = asked.get("channel", ""), asked.get("state", "")
    channel = channel if channel in deliveries.CHANNELS else ""
    state = state if state in deliveries.STATES else ""
    page = await deliveries.listing(
        v.session, org.id, channel=channel, state=state, before=_moment(asked.get("before", ""))
    )
    context = {"error": None, "notice": None} | more
    return render(
        v,
        "orgs/deliveries.html",
        status=status,
        section="deliveries",
        page=page,
        totals=await deliveries.totals(v.session, org.id),
        channel=channel,
        state=state,
        **ctx,
        **context,
    )


@router.get("/orgs/{org_id}/deliveries", response_model=None)
async def deliveries_page(org_id: str, v: Visit, again: str = "") -> Response:
    entered = await _enter(v, org_id, managers=True)
    if isinstance(entered, Response):
        return entered
    org, _, ctx = entered
    queued = "پیام دوباره فرستاده می‌شود." if v.t.locale == "fa" else "It is queued again."
    return await _deliveries_page(v, org, ctx, notice=queued if again else None)


@router.post("/orgs/{org_id}/deliveries/{delivery_id}/retry", response_model=None)
async def retry_delivery(org_id: str, delivery_id: str, v: Visit, csrf: Text) -> Response:
    check_csrf(v, csrf)
    entered = await _enter(v, org_id, managers=True)
    if isinstance(entered, Response):
        return entered
    org, _, ctx = entered
    _, error, status = await _try(
        v, org, lambda: deliveries.retry(v.session, org.id, delivery_id, v.me)
    )
    if error:
        return await _deliveries_page(v, org, ctx, status=status, error=error)
    return redirect(v, f"/orgs/{org.id}/deliveries?again=1")


async def _access_page(
    v: Visitor, org: Org, ctx: dict[str, Any], *, status: int = 200, **more: Any
) -> Response:
    context = {"error": None, "notice": None} | more
    return render(
        v,
        "orgs/access.html",
        status=status,
        section="access",
        areas=access.view(org),
        roles=("owner", "admin", "recruiter", "hiring_manager", "interviewer", "viewer"),
        always=access.ALWAYS,
        **ctx,
        **context,
    )


@router.get("/orgs/{org_id}/access", response_model=None)
async def access_page(org_id: str, v: Visit, saved: str = "") -> Response:
    entered = await _enter(v, org_id)
    if isinstance(entered, Response):
        return entered
    org, _, ctx = entered
    return await _access_page(v, org, ctx, notice=v.t("account.saved") if saved else None)


@router.post("/orgs/{org_id}/access", response_model=None)
async def save_access(org_id: str, v: Visit) -> Response:
    form = await v.request.form()
    check_csrf(v, str(form.get("csrf") or ""))
    entered = await _enter(v, org_id)
    if isinstance(entered, Response):
        return entered
    org, _, ctx = entered

    async def change() -> Any:
        rules = {area: _many(form, f"area_{area}") for area in access.BOUNDS}
        return await access.save(v.session, org_id=org.id, actor_id=v.me.id, rules=rules)

    _, error, status = await _try(v, org, change)
    if error:
        return await _access_page(v, org, ctx, status=status, error=error)
    return redirect(v, f"/orgs/{org.id}/access?saved=1")


async def _transfer_page(
    v: Visitor, org: Org, ctx: dict[str, Any], *, status: int = 200, **more: Any
) -> Response:
    context: dict[str, Any] = {
        "error": None, "notice": None, "results": None, "data": None, "applied": False,
        "parts": transfer.PARTS, "source": None,
    } | more  # fmt: skip
    return render(
        v, "orgs/transfer.html", say=partial(say, v.t), status=status, section="transfer", all_parts=transfer.PARTS,
        **ctx, **context,
    )  # fmt: skip


@router.get("/orgs/{org_id}/transfer", response_model=None)
async def transfer_page(org_id: str, v: Visit) -> Response:
    entered = await _enter(v, org_id, "export")
    if isinstance(entered, Response):
        return entered
    org, _, ctx = entered
    return await _transfer_page(v, org, ctx)


@router.post("/orgs/{org_id}/transfer/export", response_model=None)
async def export(org_id: str, v: Visit, csrf: Text) -> Response:
    check_csrf(v, csrf)
    entered = await _enter(v, org_id, "export")
    if isinstance(entered, Response):
        return entered
    org, _, _ = entered
    data = await transfer.export(v.session, org=org, actor=v.me)
    return Response(
        json.dumps(data, ensure_ascii=False, indent=2),
        media_type="application/json",
        headers={
            "Content-Disposition": 'attachment; filename="resana-setup.json"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/orgs/{org_id}/transfer/import", response_model=None)
async def bring_in(
    org_id: str,
    v: Visit,
    csrf: Text,
    file: Annotated[UploadFile | None, File()] = None,
    data: OptText = "",
    do: OptText = "preview",
) -> Response:
    """Import writes rules, agents and the guide at once, so it stays with owners and admins."""
    check_csrf(v, csrf)
    entered = await _enter(v, org_id, managers=True)
    if isinstance(entered, Response):
        return entered
    org, _, ctx = entered
    raw = data.encode() if data else await file.read(transfer.MAX_BYTES + 1) if file else b""
    chosen = [p for p in _many(await v.request.form(), "part") if p in transfer.PARTS]
    parts = chosen or list(transfer.PARTS)

    async def run() -> Any:
        parsed = transfer.parse(raw)
        return parsed, await transfer.bring_in(
            v.session, v.rt, org=org, actor=v.me, data=parsed, parts=parts, apply=do == "apply"
        )

    made, error, status = await _try(v, org, run)
    if error:
        return await _transfer_page(v, org, ctx, status=status, error=error, parts=parts)
    parsed, results = made
    await v.session.refresh(org)
    return await _transfer_page(
        v,
        org,
        ctx,
        results=results,
        applied=do == "apply",
        data=None if do == "apply" else raw.decode(errors="replace"),
        parts=parts,
        source=str(parsed.get("organization") or "")[:160],
    )
