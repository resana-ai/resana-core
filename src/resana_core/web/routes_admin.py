from datetime import UTC, date, datetime, timedelta
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Form, Query
from fastapi.responses import Response
from sqlalchemy import func, select

from resana_core import audit, registry
from resana_core.errors import ProblemError
from resana_core.models import (
    AiCall,
    HolidayOverride,
    HolidayRule,
    Message,
    Org,
    Plan,
    Product,
    PromptVersion,
    Subscription,
    User,
    VerificationRequest,
)
from resana_core.services import billing, holidays, orgs, textsearch
from resana_core.web.core import Visit, Visitor, check_csrf, redirect, render

router = APIRouter(prefix="/admin", include_in_schema=False)
Text = Annotated[str, Form()]
OptText = Annotated[str, Form()]
PageNo = Annotated[int, Query(ge=1, le=10_000)]
ROWS = 100


def _staff(v: Visitor) -> Response | None:
    if v.user is None:
        return redirect(v, "/signin?next=/admin")
    if not v.me.is_staff:
        return render(
            v,
            "error.html",
            status=403,
            title=v.t("errors.forbidden_title"),
            message=v.t("errors.staff_only"),
        )
    return None


@router.get("", response_model=None)
async def dashboard(v: Visit) -> Response:
    if gate := _staff(v):
        return gate
    since = datetime.now(UTC) - timedelta(days=30)
    stats = {
        "users": await v.session.scalar(select(func.count()).select_from(User)) or 0,
        "orgs": await v.session.scalar(
            select(func.count()).select_from(Org).where(Org.deleted_at.is_(None))
        )
        or 0,
        "verified": await v.session.scalar(
            select(func.count()).select_from(Org).where(Org.verified_at.is_not(None))
        )
        or 0,
        "pending_verifications": await v.session.scalar(
            select(func.count())
            .select_from(VerificationRequest)
            .where(VerificationRequest.status == "pending")
        )
        or 0,
        "messages_30d": await v.session.scalar(
            select(func.count()).select_from(Message).where(Message.created_at > since)
        )
        or 0,
        "messages_failed": await v.session.scalar(
            select(func.count())
            .select_from(Message)
            .where(Message.created_at > since, Message.status == "failed")
        )
        or 0,
        "ai_calls_30d": await v.session.scalar(
            select(func.count()).select_from(AiCall).where(AiCall.created_at > since)
        )
        or 0,
        "ai_failed": await v.session.scalar(
            select(func.count())
            .select_from(AiCall)
            .where(AiCall.created_at > since, AiCall.status != "ok")
        )
        or 0,
    }
    routes = [(name, model, external) for name, model, external, _ in v.rt.llm.routes()]
    return render(
        v,
        "admin/dashboard.html",
        section="dashboard",
        stats=stats,
        routes=routes,
        storage=v.rt.storage.name,
        scanner=v.rt.scanner is not None,
        smtp=v.rt.mailer.configured,
        sms=v.rt.sms.name if v.rt.sms else None,
        payments=v.rt.payments is not None,
        embedder=[m.id for m in v.rt.llm.embedding_pool()[:3]] or None,
        products=await v.rt.ai.tools.seen(),
    )


@router.get("/orgs", response_model=None)
async def orgs_page(v: Visit, q: str = "", page: PageNo = 1) -> Response:
    if gate := _staff(v):
        return gate
    query = select(Org).where(Org.deleted_at.is_(None))
    if q:
        columns = (Org.name, func.coalesce(Org.name_en, ""), Org.slug, Org.id)
        query = query.where(textsearch.has(q, *columns))
    matches = await v.session.scalar(select(func.count()).select_from(query.subquery())) or 0
    query = query.order_by(Org.created_at.desc(), Org.id).offset((page - 1) * ROWS).limit(ROWS)
    rows = (await v.session.scalars(query)).all()
    subs = {
        (s.org_id, s.product): s.plan_id
        for s in (
            await v.session.scalars(
                select(Subscription).where(Subscription.org_id.in_([o.id for o in rows]))
            )
        ).all()
    }
    pending = (
        await v.session.execute(
            select(VerificationRequest, Org)
            .join(Org, Org.id == VerificationRequest.org_id)
            .where(VerificationRequest.status == "pending")
            .order_by(VerificationRequest.submitted_at)
        )
    ).all()
    plans = (
        await v.session.scalars(
            select(Plan).where(Plan.price_once_irr == 0).order_by(Plan.product, Plan.position)
        )
    ).all()
    return render(
        v,
        "admin/orgs.html",
        section="orgs",
        orgs=rows,
        subs=subs,
        pending=pending,
        plans=plans,
        q=q,
        matches=matches,
        page=page,
        more=page * ROWS < matches,
    )


@router.post("/orgs/{org_id}/plan", response_model=None)
async def set_plan(org_id: str, v: Visit, plan_id: Text, csrf: Text) -> Response:
    check_csrf(v, csrf)
    if gate := _staff(v):
        return gate
    plan = await v.session.get(Plan, plan_id)
    if plan is None:
        return redirect(v, "/admin/orgs")
    await billing.change_plan(
        v.session,
        org_id=org_id,
        product=plan.product,
        plan_id=plan.id,
        actor={"type": "staff", "id": v.me.id},
    )
    return redirect(v, "/admin/orgs")


@router.post("/verifications/{request_id}", response_model=None)
async def decide(
    request_id: str, v: Visit, decision: Text, csrf: Text, note: OptText = ""
) -> Response:
    check_csrf(v, csrf)
    if gate := _staff(v):
        return gate
    await orgs.decide_verification(
        v.session, v.rt, request_id=request_id, staff=v.me, approve=decision == "approve", note=note
    )
    return redirect(v, "/admin/orgs")


@router.get("/users", response_model=None)
async def users(v: Visit, q: str = "", page: PageNo = 1) -> Response:
    if gate := _staff(v):
        return gate
    query = select(User)
    if q:
        query = query.where(textsearch.has(q, User.name, User.email, User.id))
    query = query.where(User.erased_at.is_(None))
    matches = await v.session.scalar(select(func.count()).select_from(query.subquery())) or 0
    query = query.order_by(User.created_at.desc(), User.id).offset((page - 1) * ROWS).limit(ROWS)
    return render(
        v,
        "admin/users.html",
        section="users",
        users=(await v.session.scalars(query)).all(),
        q=q,
        matches=matches,
        page=page,
        more=page * ROWS < matches,
    )


@router.post("/users/{user_id}/toggle", response_model=None)
async def toggle_user(user_id: str, v: Visit, field: Text, csrf: Text) -> Response:
    check_csrf(v, csrf)
    if gate := _staff(v):
        return gate
    target = await v.session.get(User, user_id)
    if target is None or target.id == v.me.id or target.erased_at is not None:
        return redirect(v, "/admin/users")  # an erased account can never be switched back on
    if field == "disabled":
        target.disabled_at = None if target.disabled_at else datetime.now(UTC)
    elif field == "staff":
        target.is_staff = not target.is_staff
    await audit.record(
        v.session,
        org_id=None,
        product="core",
        actor={"type": "staff", "id": v.me.id},
        action=f"user.{field}_toggled",
        subject=target.id,
    )
    return redirect(v, "/admin/users")


@router.get("/holidays", response_model=None)
async def holidays_page(v: Visit, year: int | None = None) -> Response:
    if gate := _staff(v):
        return gate
    year = year or datetime.now(UTC).year
    rules = (
        await v.session.scalars(
            select(HolidayRule).order_by(HolidayRule.calendar, HolidayRule.month, HolidayRule.day)
        )
    ).all()
    overrides = (
        await v.session.scalars(
            select(HolidayOverride).order_by(HolidayOverride.day.desc()).limit(100)
        )
    ).all()
    return render(
        v,
        "admin/holidays.html",
        section="holidays",
        rules=rules,
        overrides=overrides,
        year=year,
        computed=await holidays.compute(v.session, year),
    )


@router.post("/holidays/overrides", response_model=None)
async def add_override(
    v: Visit, day: Text, action: Text, title_fa: Text, csrf: Text, title_en: OptText = ""
) -> Response:
    check_csrf(v, csrf)
    if gate := _staff(v):
        return gate
    try:
        parsed = date.fromisoformat(day)
    except ValueError:
        return redirect(v, "/admin/holidays")
    await holidays.add_override(
        v.session, staff=v.me, day=parsed, action=action, title_fa=title_fa, title_en=title_en
    )
    return redirect(v, f"/admin/holidays?year={parsed.year}")


@router.post("/holidays/rules/{rule_id}/toggle", response_model=None)
async def toggle_rule(rule_id: int, v: Visit, csrf: Text) -> Response:
    check_csrf(v, csrf)
    if gate := _staff(v):
        return gate
    rule = await v.session.get(HolidayRule, rule_id)
    if rule is not None:
        rule.active = not rule.active
    return redirect(v, "/admin/holidays")


@router.get("/ai", response_model=None)
async def ai_page(v: Visit) -> Response:
    if gate := _staff(v):
        return gate
    calls = (
        await v.session.scalars(select(AiCall).order_by(AiCall.created_at.desc()).limit(100))
    ).all()
    prompts = (
        await v.session.scalars(
            select(PromptVersion).order_by(PromptVersion.prompt_id, PromptVersion.version.desc())
        )
    ).all()
    routes = v.rt.llm.routes()
    return render(v, "admin/ai.html", section="ai", calls=calls, prompts=prompts, routes=routes)


@router.get("/plans", response_model=None)
async def plans_page(v: Visit, selected: str = "") -> Response:
    if gate := _staff(v):
        return gate
    rows = (await v.session.scalars(select(Plan).order_by(Plan.product, Plan.position))).all()
    products = {p.id: p for p in await v.session.scalars(select(Product))}
    return render(
        v,
        "admin/plans.html",
        section="plans",
        plans=rows,
        labels={k: p.limits for k, p in products.items()},
        catalogue=products,
        selected=next((p for p in rows if p.id == selected), None),
    )


@router.post("/plans/{plan_id}", response_model=None)
async def save_plan(plan_id: str, v: Visit) -> Response:
    form = await v.request.form()
    check_csrf(v, str(form.get("csrf") or ""))
    if gate := _staff(v):
        return gate
    plan = await v.session.get(Plan, plan_id, with_for_update=True)
    if plan is None:
        return redirect(v, "/admin/plans")

    def amount(key: str, previous: int) -> int:
        raw = str(form.get(key, previous)).strip()
        if len(raw) > 19 or not raw.isdecimal():
            raise ValueError("expected a nonnegative whole number")
        return int(raw)

    def one_time_price() -> int:
        value = amount("price_once_irr", plan.price_once_irr)
        if bool(value) != bool(plan.price_once_irr):
            raise ValueError("the purchase type belongs to the product catalogue")
        return value

    try:
        monthly = amount("price_month_irr", plan.price_month_irr)
        yearly = amount("price_year_irr", plan.price_year_irr)
        once = one_time_price()
        limits = dict(plan.limits)
        for key in plan.limits:
            field = f"limit_{key}"
            if field in form:
                raw = str(form[field]).strip()
                limits[key] = None if raw in ("", "-", "∞") else amount(field, 0)
        registry.validate_plan(
            {
                "price_month_irr": monthly,
                "price_year_irr": yearly,
                "price_once_irr": once,
                "limits": limits,
                **({"checkout_item": plan.checkout_item} if plan.checkout_item else {}),
                **({"min_seats": plan.min_seats} if plan.min_seats else {}),
            }
        )
    except ValueError as exc:
        raise ProblemError(422, "validation_error", str(exc)) from exc
    plan.price_month_irr, plan.price_year_irr, plan.price_once_irr = monthly, yearly, once
    plan.limits = limits
    if "visibility" in form or "public" in form:
        plan.public = form.get("public") == "on"
    chosen = quote(plan.id, safe="")
    return redirect(v, f"/admin/plans?selected={chosen}#plan-{chosen}")
