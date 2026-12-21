"""Who belongs to an organization and what was done in it: members with filters and one step for
several people, invitations, the member list as a file, and the audit log over its whole length."""

import csv
import io
import re
from datetime import UTC, datetime, time, timedelta
from typing import Annotated, Any
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Form
from fastapi.responses import Response
from sqlalchemy import cast, func, select
from sqlalchemy.types import Text as SqlText

from resana_core import audit
from resana_core.errors import ProblemError, invalid
from resana_core.kit.text import fold
from resana_core.models import AuditEvent, Invitation, Membership, Org, User
from resana_core.services import (
    automations,
    billing,
    invitation_receipts,
    job_access,
    orgs,
    textsearch,
)
from resana_core.services.orgs import MANAGERS, ROLES
from resana_core.web.core import Visit, Visitor, check_csrf, redirect, render
from resana_core.web.routes_org import _context, _error_text, _load

router = APIRouter(include_in_schema=False)
Text = Annotated[str, Form()]
OptText = Annotated[str, Form()]
Many = Annotated[list[str], Form()]
STATES = ("active", "invited", "disabled")
SORTS = ("joined", "name", "role")
INVITES = 20  # addresses in one form
SEVERAL = 100  # people in one step
LOG = 100
REPORT_LIMIT = 10_000
ACTORS = ("user", "agent", "service", "staff")


def _chosen(
    people: list[dict[str, Any]], *, q: str, role: str, status: str, sort: str
) -> list[dict[str, Any]]:
    words = [fold(w) for w in q.split()]
    found = [
        p
        for p in people
        if (not role or p["role"] == role)
        and (not status or p["status"] == status)
        and all(w in fold(f"{p['name']} {p['email']}") for w in words)
    ]
    if sort == "name":
        found.sort(key=lambda p: fold(p["name"]))
    elif sort == "role":
        found.sort(key=lambda p: (ROLES.index(p["role"]), fold(p["name"])))
    return found


async def _page(v: Visitor, org: Org, my_role: str, *, status: int = 200, **more: Any) -> Response:
    """The members page as the address asks for it; a refused form keeps what was typed."""
    ask = v.request.query_params
    filters = {
        "q": ask.get("q", "").strip()[:80],
        "role": ask.get("role", "") if ask.get("role") in ROLES else "",
        "status": ask.get("status", "") if ask.get("status") in STATES else "",
        "sort": ask.get("sort", "") if ask.get("sort") in SORTS else "",
    }
    people = await orgs.members(v.session, org.id)
    for p in people:
        if p["status"] == "invited":
            p["open_until"] = datetime.fromisoformat(p["expires_at"])
    return render(
        v,
        "orgs/members.html",
        status=status,
        section="members",
        people=_chosen(people, **filters),
        everyone=len(people),
        per_role={r: n for r in ROLES if (n := sum(p["role"] == r for p in people))},
        filters=filters,
        query=urlencode({k: x for k, x in filters.items() if x}),
        roles=ROLES,
        states=STATES,
        sorts=SORTS,
        most=INVITES,
        seats=await billing.seat_limit(v.session, org.id),
        **{"form": {}, "error": None, "notice": None} | more,
        **await _context(v, org, my_role),
    )


@router.get("/orgs/{org_id}/members", response_model=None)
async def members(org_id: str, v: Visit, invited: str = "", done: str = "") -> Response:
    loaded = await _load(v, org_id)
    if isinstance(loaded, Response):
        return loaded
    fa = v.t.locale == "fa"
    notice = v.t("org.invited_notice") if invited else None
    if done.isdigit():
        n = v.t.num(int(done))
        notice = f"برای {n} نفر انجام شد." if fa else f"Done for {n} people."
    return await _page(v, *loaded, notice=notice)


def _safe(value: str) -> str:
    """A cell a spreadsheet reads as text: a name such as ``=1+1`` is not a formula."""
    if value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


@router.get("/orgs/{org_id}/members.csv", response_model=None)
async def members_file(org_id: str, v: Visit) -> Response:
    loaded = await _load(v, org_id)
    if isinstance(loaded, Response):
        return loaded
    org, my_role = loaded
    if my_role not in MANAGERS:
        return redirect(v, f"/orgs/{org_id}/members")
    out = io.StringIO()
    sheet = csv.writer(out)
    sheet.writerow(["name", "email", "role", "status", "joined_or_invited_at"])
    people = await orgs.members(v.session, org.id)
    for p in people:
        at = p.get("joined_at") or p.get("invited_at") or ""
        sheet.writerow([_safe(p["name"]), _safe(p["email"]), p["role"], p["status"], at])
    await audit.record(
        v.session,
        org_id=org.id,
        product="core",
        actor={"type": "user", "id": v.me.id},
        action="member.list_exported",
        subject=org.id,
        meta={"count": len(people)},
    )
    return Response(
        "\ufeff" + out.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="members-{org.slug}.csv"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/orgs/{org_id}/members/invite", response_model=None)
async def invite(
    org_id: str,
    v: Visit,
    email: Text,
    role: Text,
    csrf: Text,
    name: OptText = "",
    note: OptText = "",
    language: OptText = "",
) -> Response:
    """One address or several. Each answers for itself: the ones that failed stay in the form."""
    check_csrf(v, csrf)
    loaded = await _load(v, org_id)
    if isinstance(loaded, Response):
        return loaded
    org, my_role = loaded
    addresses = list(dict.fromkeys(a for a in re.split(r"[\s,;،؛]+", email.strip()) if a))
    form = {"email": email, "name": name, "role": role, "note": note, "language": language}
    sent = 0
    failed: dict[str, tuple[str, int]] = {}
    for address in addresses[:INVITES] or [""]:
        try:
            async with v.session.begin_nested():
                await orgs.invite(
                    v.session,
                    v.rt,
                    org_id=org.id,
                    actor=v.me,
                    email=address,
                    role=role,
                    name=(name or None) if len(addresses) == 1 else None,
                    note=note,
                    language=language,
                )
            sent += 1
        except ProblemError as exc:
            failed[address] = (_error_text(v, exc), exc.status)
    left = addresses[INVITES:]
    if not failed and not left:
        return redirect(v, f"/orgs/{org_id}/members?invited=1")
    form["email"] = "\n".join([*(a for a in failed if a), *left])
    texts = [f"{a}: {said}" if len(addresses) > 1 else said for a, (said, _) in failed.items()]
    if left:
        most = v.t.num(INVITES)
        texts.append(
            f"هر بار تا {most} دعوت می‌فرستیم؛ بقیه در فرم مانده است."
            if v.t.locale == "fa"
            else f"Up to {most} addresses go out at a time; the rest stay in the form."
        )
    status = next((s for _, s in failed.values()), 422)
    notice = v.t("org.invited_notice") if sent else None
    if sent > 1:
        notice = f"{notice} ({v.t.num(sent)})"
    return await _page(
        v, org, my_role, status=status, form=form, error=" · ".join(texts), notice=notice
    )


async def _decisions(v: Visitor, owner_id: str) -> dict[str, tuple[str, str]]:
    form = await v.request.form()
    return {
        field[5:]: (str(stamp), str(form.get("owner_" + field[5:], "")))
        for field, stamp in form.items()
        if field.startswith("rule_") and str(stamp).startswith(owner_id + "/")
    }


@router.post("/orgs/{org_id}/members/several", response_model=None)
async def several(
    org_id: str,
    v: Visit,
    csrf: Text,
    action: Text,
    who: Many = [],  # noqa: B006
    role: OptText = "",
    sure: OptText = "",
) -> Response:
    """The same step for several people, after a page that names them. All of it or nothing: if
    one is refused (the last owner, say), nobody is changed."""
    check_csrf(v, csrf)
    loaded = await _load(v, org_id)
    if isinstance(loaded, Response):
        return loaded
    org, my_role = loaded
    fa = v.t.locale == "fa"
    if my_role not in MANAGERS:
        return redirect(v, f"/orgs/{org_id}/members")
    ids = set(who[:SEVERAL])
    people = [
        p
        for p in await orgs.members(v.session, org.id)
        if (p["user_id"] or p.get("invitation_id")) in ids
        and p["user_id"] != v.me.id
        and (p["user_id"] or action == "remove")
    ]
    if not people or action not in ("role", "remove") or (action == "role" and role not in ROLES):
        text = "افراد و کار را انتخاب کنید." if fa else "Choose the people and what to do."
        return await _page(v, org, my_role, status=422, error=text)
    if sure != "yes":
        return render(
            v,
            "orgs/members_sure.html",
            section="members",
            people=people,
            rules=await automations.owned_rules(
                v.session, org_id, {p["user_id"] for p in people if p["user_id"]}
            )
            if action == "remove"
            else [],
            rule_version=automations.review_version,
            action=action,
            new_role=role,
            **await _context(v, org, my_role),
        )
    try:
        for p in people:
            if not p["user_id"]:
                await orgs.revoke_invitation(
                    v.session, org_id=org.id, actor=v.me, invitation_id=p["invitation_id"]
                )
            elif action == "remove":
                await orgs.remove_member(
                    v.session,
                    org_id=org.id,
                    actor=v.me,
                    user_id=p["user_id"],
                    rt=v.rt,
                    decisions=await _decisions(v, p["user_id"]),
                )
            elif p["role"] != role:
                await orgs.change_role(
                    v.session, org_id=org.id, actor=v.me, user_id=p["user_id"], role=role
                )
    except ProblemError as exc:
        await v.rollback(org)
        said = f"{p['name']}: {_error_text(v, exc)}"
        none = "هیچ تغییری انجام نشد." if fa else "Nothing was changed."
        return await _page(v, org, my_role, status=exc.status, error=f"{said} {none}")
    return redirect(v, f"/orgs/{org_id}/members?done={len(people)}")


@router.post("/orgs/{org_id}/members/{user_id}/role-review", response_model=None)
async def review_role(
    org_id: str, user_id: str, v: Visit, role: Text, csrf: Text, review_id: OptText = ""
) -> Response:
    check_csrf(v, csrf)
    loaded = await _load(v, org_id)
    if isinstance(loaded, Response):
        return loaded
    org, my_role = loaded
    try:
        review = await job_access.review(
            v.session, v.rt, org_id=org.id, actor_id=v.me.id, user_id=user_id, role=role
        )
        fingerprint = review.fingerprint(v.me.id)
        if review_id and review_id == fingerprint:
            await orgs.change_role(
                v.session,
                org_id=org.id,
                actor=v.me,
                user_id=user_id,
                role=role,
                expected_role=review.current,
            )
            return redirect(v, f"/orgs/{org_id}/members?done=1")
        person = await v.session.get(User, user_id)
        return render(
            v,
            "orgs/members_access.html",
            section="members",
            person=person,
            review=review,
            review_id=fingerprint,
            stale=bool(review_id),
            status=409 if review_id else 200,
            **await _context(v, org, my_role),
        )
    except ProblemError as exc:
        await v.rollback(org)
        message = _error_text(v, exc)
        if exc.code == "job_review_unavailable" and v.t.locale == "fa":
            message = "بررسی دسترسی در کادر ممکن نشد. دوباره تلاش کنید."
        return await _page(v, org, my_role, status=exc.status, error=message)


@router.post("/orgs/{org_id}/members/{user_id}/role", response_model=None)
async def change_role(org_id: str, user_id: str, v: Visit, role: Text, csrf: Text) -> Response:
    check_csrf(v, csrf)
    loaded = await _load(v, org_id)
    if isinstance(loaded, Response):
        return loaded
    org, my_role = loaded
    try:
        await orgs.change_role(v.session, org_id=org.id, actor=v.me, user_id=user_id, role=role)
    except ProblemError as exc:
        await v.rollback(org)
        return await _page(v, org, my_role, status=exc.status, error=_error_text(v, exc))
    return redirect(v, f"/orgs/{org_id}/members")


@router.post("/orgs/{org_id}/members/{user_id}/remove", response_model=None)
async def remove(org_id: str, user_id: str, v: Visit, csrf: Text, sure: OptText = "") -> Response:
    check_csrf(v, csrf)
    loaded = await _load(v, org_id)
    if isinstance(loaded, Response):
        return loaded
    org, my_role = loaded
    try:
        if sure != "yes" and (my_role in MANAGERS or v.me.id == user_id):
            rules = await automations.owned_rules(v.session, org_id, {user_id})
            if rules:
                people = [
                    p for p in await orgs.members(v.session, org_id) if p["user_id"] == user_id
                ]
                if people:
                    return render(
                        v,
                        "orgs/members_sure.html",
                        section="members",
                        people=people,
                        rules=rules,
                        rule_version=automations.review_version,
                        action="remove",
                        new_role="",
                        single=user_id,
                        **await _context(v, org, my_role),
                    )
        await orgs.remove_member(
            v.session,
            org_id=org.id,
            actor=v.me,
            user_id=user_id,
            rt=v.rt,
            decisions=await _decisions(v, user_id),
        )
    except ProblemError as exc:
        await v.rollback(org)
        return await _page(v, org, my_role, status=exc.status, error=_error_text(v, exc))
    if user_id == v.me.id:
        return redirect(v, "/account")
    return redirect(v, f"/orgs/{org_id}/members")


@router.post("/orgs/{org_id}/invitations/{invitation_id}/revoke", response_model=None)
async def revoke_invite(org_id: str, invitation_id: str, v: Visit, csrf: Text) -> Response:
    check_csrf(v, csrf)
    loaded = await _load(v, org_id)
    if isinstance(loaded, Response):
        return loaded
    await orgs.revoke_invitation(v.session, org_id=org_id, actor=v.me, invitation_id=invitation_id)
    return redirect(v, f"/orgs/{org_id}/members")


@router.post("/orgs/{org_id}/invitations/{invitation_id}/again", response_model=None)
async def invite_again(org_id: str, invitation_id: str, v: Visit, csrf: Text) -> Response:
    """A new mail with a new link; the link of the earlier mail stops working."""
    check_csrf(v, csrf)
    loaded = await _load(v, org_id)
    if isinstance(loaded, Response):
        return loaded
    org, my_role = loaded
    row = await v.session.get(Invitation, invitation_id)
    try:
        if row is None or row.org_id != org.id or row.accepted_at or row.revoked_at:
            raise invalid("this invitation is no longer open", field="invitation")
        await orgs.invite(
            v.session,
            v.rt,
            org_id=org.id,
            actor=v.me,
            email=row.email,
            role=row.role,
            name=row.name,
            replaces=row.id,
        )
    except ProblemError as exc:
        await v.rollback(org)
        return await _page(v, org, my_role, status=exc.status, error=_error_text(v, exc))
    return redirect(v, f"/orgs/{org_id}/members?invited=1")


def _day(value: str, zone: ZoneInfo, *, end: bool = False) -> datetime | None:
    try:
        day = datetime.strptime(value, "%Y-%m-%d").date()  # noqa: DTZ007
    except ValueError:
        return None
    at = datetime.combine(day, time.min, zone)
    try:
        return (at + timedelta(days=1) if end else at).astimezone(UTC)
    except OverflowError:
        return None


@router.get("/orgs/{org_id}/audit/{event_id}/delivery", response_model=None)
async def invitation_receipt(org_id: str, event_id: int, v: Visit) -> Response:
    loaded = await _load(v, org_id)
    if isinstance(loaded, Response):
        return loaded
    org, role = loaded
    trace = (
        await invitation_receipts.for_event(v.session, org.id, event_id)
        if role in MANAGERS
        else None
    )
    if trace is None:
        return render(
            v,
            "error.html",
            status=404,
            title=v.t("errors.access_changed"),
            message=v.t("errors.access_help"),
            workspace_return=True,
        )
    return render(
        v,
        "orgs/invitation_receipt.html",
        section="audit",
        trace=trace,
        summary=trace.summary(),
        **await _context(v, org, role),
    )


@router.get("/orgs/{org_id}/audit", response_model=None)
async def audit_page(org_id: str, v: Visit, page: int = 1) -> Response:
    loaded = await _load(v, org_id)
    if isinstance(loaded, Response):
        return loaded
    org, role = loaded
    ctx = await _context(v, org, role)
    if role not in MANAGERS:
        return redirect(v, f"/orgs/{org_id}")
    ask = v.request.query_params
    filters = {k: ask.get(k, "").strip()[:80] for k in ("q", "product", "by", "since", "until")}
    query = audit.organization_events(org.id)
    if filters["product"]:
        query = query.where(AuditEvent.product == filters["product"])
    if filters["by"] in ACTORS:
        query = query.where(AuditEvent.actor["type"].astext == filters["by"])
    if filters["q"]:
        # the person a row names: by name, or by what the row itself says
        named = select(User.id).where(
            User.id.in_(select(Membership.user_id).where(Membership.org_id == org.id)),
            textsearch.has(filters["q"], User.name, User.email),
        )
        query = query.where(
            AuditEvent.actor["id"].astext.in_(named)
            | AuditEvent.subject.in_(named)
            | textsearch.has(
                filters["q"],
                AuditEvent.action,
                func.coalesce(AuditEvent.subject, ""),
                cast(AuditEvent.actor, SqlText),
            )
        )
    zone = ZoneInfo(v.me.timezone or "Asia/Tehran")
    if since := _day(filters["since"], zone):
        query = query.where(AuditEvent.at >= since)
    if until := _day(filters["until"], zone, end=True):
        query = query.where(AuditEvent.at < until)
    invalid_range = bool(
        (filters["since"] and not since)
        or (filters["until"] and not until)
        or (filters["by"] and filters["by"] not in ACTORS)
        or (since and until and since >= until)
    )
    if ask.get("export") == "csv":
        # Apply exactly the on-screen restrictions. Never export the free-form metadata,
        # since provider replies and historical payloads may contain personal details.
        fa = v.t.locale == "fa"
        if invalid_range:
            return Response(
                "فیلترها و بازهٔ زمانی را بررسی کنید."
                if fa
                else "Check your filters and date range.",
                status_code=422,
                media_type="text/plain",
            )
        report = (
            await v.session.execute(
                query.with_only_columns(
                    AuditEvent.id,
                    AuditEvent.at,
                    AuditEvent.product,
                    AuditEvent.actor["type"].astext.label("actor_type"),
                    AuditEvent.actor["id"].astext.label("actor_id"),
                    AuditEvent.action,
                    AuditEvent.subject,
                    AuditEvent.hash,
                )
                .order_by(AuditEvent.id.desc())
                .limit(REPORT_LIMIT + 1)
            )
        ).all()
        if len(report) > REPORT_LIMIT:
            return Response(
                "بازهٔ زمانی کوتاه‌تری انتخاب کنید." if fa else "Choose a shorter date range.",
                status_code=422,
                media_type="text/plain",
            )
        out = io.StringIO()
        sheet = csv.writer(out)
        sheet.writerow(
            [
                "event_id",
                "time_utc",
                "product",
                "actor_type",
                "actor_id",
                "action",
                "subject",
                "hash",
            ]
        )
        for event in report:
            sheet.writerow(
                [
                    event.id,
                    event.at.astimezone(UTC).isoformat(),
                    _safe(event.product),
                    _safe(event.actor_type or ""),
                    _safe(event.actor_id or ""),
                    _safe(event.action),
                    _safe(event.subject or ""),
                    event.hash,
                ]
            )
        await audit.record(
            v.session,
            org_id=org.id,
            product="core",
            actor={"type": "user", "id": v.me.id},
            action="audit.exported",
            subject=org.id,
            meta={"count": len(report), "filtered": any(filters.values())},
        )
        return Response(
            "\ufeff" + out.getvalue(),
            media_type="text/csv",
            headers={
                "Content-Disposition": f'attachment; filename="audit-{org.id}.csv"',
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )
    matches = await v.session.scalar(select(func.count()).select_from(query.subquery())) or 0
    page = min(max(page, 1), max((matches + LOG - 1) // LOG, 1))
    events = (
        await v.session.scalars(
            query.order_by(AuditEvent.id.desc()).offset((page - 1) * LOG).limit(LOG)
        )
    ).all()
    ids = {e.actor.get("id") for e in events} | {e.subject for e in events}
    named_rows = await v.session.execute(
        select(User.id, User.name).where(
            User.id.in_([i for i in ids if i]),
            User.id.in_(select(Membership.user_id).where(Membership.org_id == org.id)),
        )
    )
    intact, count = await audit.verify_chain(v.session, org.id)
    today = datetime.now(zone).date()
    quick_ranges = []
    for days in (1, 7, 30, 90):
        bounds = {
            "since": (today - timedelta(days=days - 1)).isoformat(),
            "until": today.isoformat(),
        }
        selected = all(filters[k] == value for k, value in bounds.items())
        params = urlencode({k: x for k, x in (filters | bounds).items() if x})
        quick_ranges.append((days, selected, params))
    return render(
        v,
        "orgs/audit.html",
        section="audit",
        events=events,
        names={user_id: name for user_id, name in named_rows},
        intact=intact,
        count=count,
        filters=filters,
        actors=ACTORS,
        quick_ranges=quick_ranges,
        invalid_range=invalid_range,
        zone=zone.key,
        matches=matches,
        report_limit=REPORT_LIMIT,
        page=page,
        more=page * LOG < matches,
        query=urlencode({k: x for k, x in filters.items() if x}),
        **ctx,
    )
