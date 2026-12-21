"""What agents remember about a person, and how freely they may act: for the person themselves and,
by an owner or admin, for everyone in a company."""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from urllib.parse import urlencode

from fastapi import APIRouter, Form
from fastapi.responses import Response
from sqlalchemy import select

from resana_core.agents import policy, service
from resana_core.errors import ProblemError, forbidden, invalid, not_found
from resana_core.models import AutonomyProfile, Membership, MemoryItem, Org
from resana_core.services.orgs import MANAGERS
from resana_core.web.core import Visit, Visitor, check_csrf, redirect, render
from resana_core.web.problems import explain

router = APIRouter(include_in_schema=False)
Text = Annotated[str, Form()]
OptText = Annotated[str, Form()]
PAGE = "/account/assistant"
MOST = 1000  # changes or messages a day
DONE = {
    "remembered": ("Your agents know this now.", "دستیارها حالا این را می‌دانند."),
    "forgotten": ("Forgotten.", "پاک شد."),
    "limits": ("The rule holds from now on.", "ذخیره شد و از همین الان اعمال می‌شود."),
}


async def _orgs(v: Visitor) -> list[tuple[Org, str]]:
    rows = await v.session.execute(
        select(Org, Membership.role)
        .join(Membership, Membership.org_id == Org.id)
        .where(Membership.user_id == v.me.id, Org.deleted_at.is_(None))
        .order_by(Org.name)
    )
    return [(org, role) for org, role in rows]


async def _chosen(v: Visitor, org_id: str) -> tuple[Org, str]:
    found = next(((o, r) for o, r in await _orgs(v) if o.id == org_id), None)
    if found is None:
        raise not_found("organization")
    return found


async def _rule(v: Visitor, org_id: str, user_id: str) -> dict[str, Any]:
    row = await v.session.scalar(
        select(AutonomyProfile).where(
            AutonomyProfile.org_id == org_id,
            AutonomyProfile.user_id == user_id,
            AutonomyProfile.agent == "*",
        )
    )
    settings = v.rt.settings
    caps = policy.default_caps(settings) | (row.caps if row else {})
    return {"set": row is not None, "mode": row.mode if row else "", "caps": caps}


async def _page(v: Visitor, org_id: str, *, status: int = 200, **more: Any) -> Response:
    mine = await _orgs(v)
    org, role = next(((o, r) for o, r in mine if o.id == org_id), mine[0] if mine else (None, ""))
    context: dict[str, Any] = {"notes": [], "own": None, "company": None, "holds": None}
    if org is not None:
        context["notes"] = [
            n
            for n in await service.recall(
                v.session, org_id=org.id, user_id=v.me.id, agent=None, query=None
            )
            if n.user_id
        ]
        context["own"] = await _rule(v, org.id, v.me.id)
        context["company"] = await _rule(v, org.id, "")
        mode, caps = await policy.rule_for(
            v.session, v.rt.settings, org_id=org.id, user_id=v.me.id, agent="*"
        )
        context["holds"] = {"mode": mode, "caps": caps}
    return render(
        v,
        "account/assistant.html",
        status=status,
        section="assistant",
        mine=mine,
        org=org,
        manager=role in MANAGERS,
        modes=policy.AUTONOMY_MODES,
        default=v.rt.settings.agents_default_autonomy,
        most=MOST,
        **{"error": None, "notice": None, "typed": {}} | context | more,
    )


def _refused(v: Visitor) -> Response | None:
    return redirect(v, f"/signin?{urlencode({'next': PAGE})}") if v.user is None else None


@router.get(PAGE, response_model=None)
async def assistant_page(v: Visit, org: str = "", done: str = "") -> Response:
    if gate := _refused(v):
        return gate
    said = DONE.get(done)
    return await _page(v, org, notice=said[v.t.locale == "fa"] if said else None)


@router.post(f"{PAGE}/notes", response_model=None)
async def remember(
    v: Visit, csrf: Text, org: Text, key: OptText = "", value: OptText = ""
) -> Response:
    check_csrf(v, csrf)
    if gate := _refused(v):
        return gate
    try:
        await _chosen(v, org)
        await service.remember(
            v.session,
            v.rt.settings,
            org_id=org,
            user_id=v.me.id,
            agent="*",
            key=key,
            value=value,
            source=v.me.id,
        )
    except ProblemError as exc:
        await v.rollback()
        typed = {"key": key, "value": value}
        return await _page(v, org, status=exc.status, error=explain(v.t, exc), typed=typed)
    return redirect(v, f"{PAGE}?{urlencode({'org': org, 'done': 'remembered'})}#notes")


@router.post(f"{PAGE}/notes/{{item_id}}/forget", response_model=None)
async def forget(item_id: str, v: Visit, csrf: Text) -> Response:
    check_csrf(v, csrf)
    if gate := _refused(v):
        return gate
    item = await v.session.get(MemoryItem, item_id)
    if item is None or item.user_id != v.me.id:
        return await _page(v, "", status=404, error=v.t("errors.not_found_title"))
    org_id = item.org_id
    await v.session.delete(item)
    return redirect(v, f"{PAGE}?{urlencode({'org': org_id, 'done': 'forgotten'})}#notes")


def _count(value: str, field: str) -> int:
    if not value.isdecimal() or int(value) > MOST:
        raise invalid(f"a whole number from 0 to {MOST}", field=field)
    return int(value)


@router.post(f"{PAGE}/limits", response_model=None)
async def limits(
    v: Visit,
    csrf: Text,
    org: Text,
    scope: Text,
    mode: OptText = "",
    write_per_day: OptText = "0",
    outward_per_day: OptText = "0",
) -> Response:
    """Less freedom holds at once. More of it needs a sign-in of the last minutes, as the API does:
    somebody at an open laptop does not switch the questions off."""
    check_csrf(v, csrf)
    if gate := _refused(v):
        return gate
    settings = v.rt.settings
    try:
        _, role = await _chosen(v, org)
        if scope not in ("me", "org"):
            raise invalid("scope is me or org")
        if scope == "org" and role not in MANAGERS:
            raise forbidden("only owners and admins set autonomy for the organization")
        who = v.me.id if scope == "me" else ""
        caps = {
            "write_per_day": _count(write_per_day, "write_per_day"),
            "outward_per_day": _count(outward_per_day, "outward_per_day"),
        }
        before = await _rule(v, org, who)
        old = before["mode"] or settings.agents_default_autonomy
        new = mode or settings.agents_default_autonomy
        if new not in policy.AUTONOMY_MODES:
            raise invalid("unknown autonomy mode", field="mode")
        more = policy.AUTONOMY_MODES.index(new) > policy.AUTONOMY_MODES.index(old) or any(
            caps[k] > int(before["caps"].get(k, 0)) for k in caps
        )
        fresh = timedelta(seconds=settings.agents_step_up_seconds)
        if more and (v.browser is None or v.browser.created_at < datetime.now(UTC) - fresh):
            why = "sign in again to change agent autonomy"
            raise ProblemError(403, "step_up_required", why)  # noqa: TRY301
        await service.set_profile(
            v.session,
            org_id=org,
            user_id=who,
            agent="*",
            mode=new,
            caps=caps,
            actor=v.me.id,
        )
    except ProblemError as exc:
        await v.rollback()
        return await _page(v, org, status=exc.status, error=explain(v.t, exc))
    return redirect(v, f"{PAGE}?{urlencode({'org': org, 'done': 'limits'})}#limits")
