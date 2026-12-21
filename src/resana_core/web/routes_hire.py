"""A verified employer can recruit on Core, including with no other product installed."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from urllib.parse import urlencode
from uuid import uuid4

from fastapi import APIRouter, Form
from fastapi.responses import JSONResponse, Response
from sqlalchemy import select

from resana_core import audit
from resana_core.errors import ProblemError, forbidden, invalid, not_found
from resana_core.models import (
    Connection,
    ExternalPost,
    Grant,
    MarketApplication,
    MarketJob,
    Org,
    Product,
)
from resana_core.services import (
    candidate_steps,
    connectors,
    discovery,
    files,
    hiring_plans,
    installs,
    marketplace,
    orgs,
)
from resana_core.web import routes_job_search
from resana_core.web.core import (
    GROUPS,
    HIRE,
    SHARED,
    TALENT,
    Visit,
    Visitor,
    check_csrf,
    redirect,
    render,
)
from resana_core.web.routes_org import _context, _load

router = APIRouter(include_in_schema=False)
Text = Annotated[str, Form()]
RECRUITERS = (*orgs.MANAGERS, "recruiter")
STAGES = ("in_review", "interview", "offer", "hired", "rejected")


@router.get("/products", response_model=None)
@router.get("/orgs/{org_id}/products", response_model=None)
async def products_page(v: Visit, org_id: str = "") -> Response:
    installed: set[str] = set()
    ctx: dict[str, Any] = {}
    if org_id:
        loaded = await _load(v, org_id)
        if isinstance(loaded, Response):
            return loaded
        org, role = loaded
        ctx = {"org": org, "role": role, "manager": role in orgs.MANAGERS}
        installed = await installs.products_of(v.session, org_id)
    rows = (await v.session.scalars(select(Product))).all()
    return render(
        v,
        "products.html",
        groups=GROUPS,
        installed=installed,
        catalog={p.id: p for p in rows},
        **ctx,
    )


@router.post("/orgs/{org_id}/products/{product}", response_model=None)
async def activate(org_id: str, product: str, v: Visit, csrf: Text, action: Text) -> Response:
    check_csrf(v, csrf)
    await orgs.require_role(v.session, org_id, v.me.id, orgs.MANAGERS)
    if product not in (*HIRE, *SHARED, *TALENT) or action not in ("install", "uninstall"):
        raise invalid("Unknown operation")
    actor = {"type": "user", "id": v.me.id}
    if action == "install":
        await installs.install(
            v.session, org_id=org_id, product=product, actor=actor, source="owner"
        )
    else:
        await installs.uninstall(v.session, org_id=org_id, product=product, actor=actor)
    return redirect(v, f"/orgs/{org_id}/products#{product}")


@router.get("/orgs/{org_id}/jobs", response_model=None)
async def hiring(org_id: str, v: Visit, job: str = "", edit: bool = False) -> Response:
    return await _pipeline(org_id, v, job, edit=edit)


async def _pipeline(
    org_id: str,
    v: Visitor,
    job: str,
    *,
    edit: bool = False,
    error: str = "",
    values: dict[str, str] | None = None,
) -> Response:
    loaded = await _load(v, org_id)
    if isinstance(loaded, Response):
        return loaded
    org, role = loaded
    if role not in RECRUITERS:
        raise forbidden("Recruiter access required")
    jobs = (
        await v.session.scalars(
            select(MarketJob)
            .where(MarketJob.org_id == org_id, MarketJob.product == "core")
            .order_by(MarketJob.created_at.desc())
        )
    ).all()
    current = next((j for j in jobs if j.id == job), None) if job else (jobs[0] if jobs else None)
    if job and current is None:
        raise not_found("job")
    if edit and (not current or current.status == "closed"):
        raise not_found("job")
    if current and edit and values is None:
        values = {
            "title": current.title,
            "description": current.description_fa or current.description_en or "",
            "minimum": str(current.salary_min or ""),
            "maximum": str(current.salary_max or ""),
            "skills": ", ".join(current.skills),
            "city": current.city or "",
            "mode": current.remote_type or "hybrid",
            "revision": current.updated_at.isoformat(),
            "screening": "\n".join(
                str(q.get("text") or q.get("question") or "") for q in current.questions
            ),
            "require_answers": "yes"
            if current.questions and all(q.get("required") for q in current.questions)
            else "",
        }
    window = v.request.query_params.get("days", "")
    days = int(window) if window in ("7", "30", "90") else 0
    applicants = []
    if current:
        rows = await v.session.scalars(
            select(MarketApplication)
            .join(Grant, Grant.id == MarketApplication.grant_id)
            .where(
                MarketApplication.org_id == org_id,
                MarketApplication.job_id == current.id,
                MarketApplication.created_at >= datetime.now(UTC) - timedelta(days=days)
                if days
                else MarketApplication.created_at.is_not(None),
                Grant.user_id == MarketApplication.user_id,
                Grant.org_id == org_id,
                Grant.product == "core",
                Grant.revoked_at.is_(None),
                MarketApplication.status != "withdrawn",
            )
            .order_by(MarketApplication.created_at.desc())
        )
        applicants = [
            (
                a,
                files.signed_url(v.rt, a.file_id, download=True, application_id=a.id)
                if a.file_id
                else None,
            )
            for a in rows
        ]
    desk = await _context(v, org, role)
    return render(
        v,
        "orgs/jobs.html",
        channel_panel=await _channel_panel(v, org, current)
        if current and role in orgs.MANAGERS and _broadcastable(org, current)
        else None,
        channel_error=v.request.query_params.get("broadcast", ""),
        checklists={a.id: hiring_plans.done(current, a) for a, _ in applicants} if current else {},
        can_verify=hiring_plans.actionable,
        plan_tools=hiring_plans.targets(desk["products"], org_id, v.t.locale),
        published=v.request.query_params.get("published"),
        plan_issue=v.request.query_params.get("issue", ""),
        section="jobs",
        jobs=jobs,
        current=current,
        applicants=applicants,
        invitations=await candidate_steps.grouped(v.session, [item.id for item, _ in applicants]),
        invite_origins=await candidate_steps.origins(v.session, v.rt.settings),
        invite_statuses=candidate_steps.ACTIVE,
        expanded=v.request.query_params.get("review", ""),
        invite_error=v.request.query_params.get("invite_error", ""),
        days=days or None,
        age={a.id: max(0, (datetime.now(UTC) - a.updated_at).days) for a, _ in applicants},
        stages=STAGES,
        form=values or {},
        edit=edit,
        error=error,
        **desk,
    )


@router.post("/orgs/{org_id}/jobs", response_model=None)
async def post_job(
    org_id: str,
    v: Visit,
    csrf: Text,
    title: Text,
    description: Text,
    city: Text = "",
    mode: Text = "hybrid",
    skills: Text = "",
    minimum: Text = "",
    maximum: Text = "",
    editing: Text = "",
    revision: Text = "",
    screening: Text = "",
    require_answers: Text = "",
) -> Response:
    check_csrf(v, csrf)
    await orgs.require_role(v.session, org_id, v.me.id, RECRUITERS)
    values = {
        "title": title,
        "description": description,
        "minimum": minimum,
        "maximum": maximum,
        "mode": mode,
        "skills": skills,
        "city": city,
        "revision": revision,
        "screening": screening,
        "require_answers": require_answers,
    }

    async def failed(key: str) -> Response:
        return await _pipeline(
            org_id, v, editing, edit=bool(editing), error=v.t(key), values=values
        )

    if (
        mode not in ("remote", "onsite", "hybrid")
        or len(city) > 80
        or not 3 <= len(title.strip()) <= 200
        or not 30 <= len(description.strip()) <= 20000
        or len(skills) > 500
    ):
        return await failed("hire.invalid")
    if any(x and (not x.isdecimal() or len(x) > 16) for x in (minimum, maximum)) or (
        maximum and (not minimum or int(minimum) > int(maximum))
    ):
        return await failed("hire.pay_error")
    questions = [line.strip() for line in screening.splitlines() if line.strip()]
    if (
        len(questions) > 5
        or any(len(q) > 300 for q in questions)
        or len(set(questions)) != len(questions)
    ):
        return await failed("hire.bad_questions")
    existing = None
    if editing:
        existing = await v.session.scalar(
            select(MarketJob)
            .where(
                MarketJob.org_id == org_id,
                MarketJob.product == "core",
                MarketJob.id == editing,
                MarketJob.status != "closed",
            )
            .with_for_update()
        )
        if not existing:
            raise not_found("job")
        if revision != existing.updated_at.isoformat():
            return await failed("hire.stale")
    body = {
        "external_id": uuid4().hex,
        "title": title,
        "description_fa": description,
        "city": city,
        "remote_type": mode,
        "skills": [skill.strip() for skill in skills.replace("،", ",").split(",") if skill.strip()],
        "questions": [{"text": q, "required": require_answers == "yes"} for q in questions],
        "salary": {"min": minimum, "max": maximum, "visible": bool(minimum)},
    }
    # Older API clients do not post the new controls. Preserve any saved questions.
    if existing and "screening" not in await v.request.form():
        body.pop("questions")
    if (existing and not existing.description_fa) or (not existing and v.t.locale == "en"):
        body.update(description_fa="", description_en=description)
    try:
        if existing:
            body.pop("external_id")
            job = await marketplace.patch_job(
                v.session,
                org_id=org_id,
                job_id=existing.id,
                body=body,
                public_url=v.rt.settings.public_url,
            )
        else:
            job = await marketplace.upsert_job(
                v.session,
                org_id=org_id,
                product="core",
                public_url=v.rt.settings.public_url,
                body=body,
            )
    except ProblemError as exc:
        await v.rollback()
        return await failed("hire.verify" if exc.status == 403 else "hire.invalid")
    await audit.record(
        v.session,
        org_id=org_id,
        product="core",
        actor={"type": "user", "id": v.me.id},
        action="job.edited" if editing else "job.published",
        subject=job.id,
    )
    return redirect(v, f"/orgs/{org_id}/jobs?job={job.id}")


@router.post("/orgs/{org_id}/jobs/{job_id}", response_model=None)
async def job_action(
    org_id: str, job_id: str, v: Visit, csrf: Text, stage: Text, application: Text = ""
) -> Response:
    check_csrf(v, csrf)
    await orgs.require_role(v.session, org_id, v.me.id, RECRUITERS)
    job = await v.session.scalar(
        select(MarketJob)
        .where(MarketJob.id == job_id, MarketJob.product == "core", MarketJob.org_id == org_id)
        .with_for_update()
    )
    if job is None:
        raise not_found("job")
    if application:
        if stage not in STAGES:
            raise invalid("Unknown stage")
        applicant = await v.session.scalar(
            select(MarketApplication)
            .join(Grant, Grant.id == MarketApplication.grant_id)
            .where(
                MarketApplication.id == application,
                MarketApplication.job_id == job.id,
                MarketApplication.org_id == org_id,
                Grant.org_id == org_id,
                Grant.product == "core",
                Grant.user_id == MarketApplication.user_id,
                Grant.revoked_at.is_(None),
            )
            .with_for_update()
        )
        if applicant is None or applicant.status in ("withdrawn", "hired", "rejected"):
            raise not_found("application")
        if await hiring_plans.blocked(v.session, job, applicant, stage):
            return redirect(
                v,
                f"/orgs/{org_id}/jobs?job={job_id}&review={applicant.id}&issue=blocked#record-{applicant.id}",
            )
        await marketplace.sync_status(
            v.session,
            product="core",
            application_id=applicant.id,
            product_status=stage,
            product_ref=None,
        )
    else:
        await marketplace.patch_job(
            v.session,
            org_id=org_id,
            job_id=job.id,
            body={"status": stage},
            public_url=v.rt.settings.public_url,
        )
    await audit.record(
        v.session,
        org_id=org_id,
        product="core",
        actor={"type": "user", "id": v.me.id},
        action="application.stage" if application else "job.status",
        subject=application or job.id,
        meta={"status": stage},
    )
    return redirect(v, f"/orgs/{org_id}/jobs?job={job.id}")


@router.post("/orgs/{org_id}/applications/{application_id}/invitations", response_model=None)
async def share_invite(
    org_id: str,
    application_id: str,
    v: Visit,
    csrf: Text,
    product: Text,
    link: Text = "",
    days: Annotated[int, Form()] = 7,
    remove: Text = "",
) -> Response:
    check_csrf(v, csrf)
    await orgs.require_role(v.session, org_id, v.me.id, RECRUITERS)
    job = await v.session.scalar(
        select(MarketApplication.job_id).where(
            MarketApplication.org_id == org_id, MarketApplication.id == application_id
        )
    )
    if not job:
        raise not_found("application")
    error = ""
    try:
        await candidate_steps.share(
            v.session,
            v.rt.settings,
            org=org_id,
            application=application_id,
            actor=v.me.id,
            product=product,
            link=link.strip(),
            days=days,
            remove=remove,
        )
    except ProblemError as exc:
        if exc.status not in (409, 422):
            raise
        error = "&invite_error=1"
    return redirect(
        v, f"/orgs/{org_id}/jobs?job={job}&review={application_id}{error}#next-{application_id}"
    )


def located_filters(v: Visitor, source: str) -> dict[str, Any]:
    """Translate the visible controls exactly. Never shorten pay or silently drop a skill."""
    query = v.request.query_params
    options: dict[str, Any] = {}

    def number(field: str, low: int, high: int) -> int:
        raw = query[field].strip()
        if not raw.isdecimal() or len(raw) > 15 or not low <= int(raw) <= high:
            raise invalid("Check the amount", field=field)
        return int(raw)

    def choice(field: str, allowed: tuple[str, ...]) -> None:
        if value := query.get(field):
            if value not in allowed:
                raise invalid("Check the selection", field=field)
            options[field] = value

    if source in ("jobvision", "jobinja"):
        for field in ("city", "province") if source == "jobinja" else ("city",):
            value = query.get(field, "").strip()
            if len(value) > 50:
                raise invalid("Shorten the place name", field=field)
            if value:
                options[field] = value
        choice(
            "experience",
            ("under_2", "3_6", "7_plus")
            if source == "jobinja"
            else ("none", "under-2", "2-5", "5-8", "8-12", "over-12"),
        )
        choice("sort", ("relevance", "newest", "salary"))
        if query.get("salary"):
            options["min_salary" if source == "jobinja" else "salary_min"] = number(
                "salary", 1, 300
            )
        if query.get("internship") == "yes":
            options["internship"] = True
        if source == "jobvision":
            choice("posted_within", ("3d", "1w", "15d", "1m"))
    if source == "irantalent":
        if query.get("urgent") == "yes":
            options["urgent"] = True
        choice("work_type", ("on_site", "remote", "hybrid"))
    if source == "ponisha":
        choice("sort", ("newest", "ending_soon", "fewest_bids", "most_bids"))
        if query.get("skills"):
            skills = [s.strip() for s in query["skills"].replace("،", ",").split(",") if s.strip()]
            if not 1 <= len(skills) <= 5:
                raise invalid("Enter up to five skills", field="skills")
            options["skills"] = skills
        for field in ("min_budget", "max_budget"):
            if query.get(field):
                options[field] = number(field, 0, 999_999_999_999)
    elif source not in ("linkedin", "x") and query.get("remote") == "yes":
        options["remote"] = True
    return options


@router.get("/discover", response_model=None)
async def discover(v: Visit, q: str = "", source: str = "", page: int = 1) -> Response:
    if not source:
        return await routes_job_search.page(v)
    if source not in discovery.SOURCES:
        raise not_found("source")
    result = None
    params = dict(v.request.query_params)
    if q.strip():
        if not v.user:
            return redirect(v, "/signin?" + urlencode({"next": "/discover?" + urlencode(params)}))
        allowed, _ = await v.rt.limiter.hit("research:" + v.me.id, limit=15, window_seconds=60)
        try:
            options = located_filters(v, source)
            if not 1 <= page <= 100:
                raise invalid("Choose a valid page", field="page")
            if source not in ("linkedin", "x"):
                options["page"] = page
            result = (
                await discovery.search(v.rt.settings, source, q, options)
                if allowed
                else {"status": "busy"}
            )
        except ValueError, ProblemError:
            result = {"status": "invalid_filters"}
    return render(
        v,
        "market/discover.html",
        source=source,
        sources=discovery.SOURCES,
        q=q,
        filters=params,
        result=result,
        page=page,
        more=urlencode({**params, "page": page + 1}),
        previous=urlencode({**params, "page": page - 1}),
        clear=urlencode({"source": source, "q": q, "lang": v.t.locale}),
    )


@router.post("/orgs/{org_id}/draft", response_model=None)
async def draft(
    org_id: str,
    v: Visit,
    csrf: Text,
    title: Text,
    mode: Text,
    task: Text = "vacancy",
    skills: Text = "",
    description: Text = "",
) -> Response:
    from fastapi.responses import JSONResponse

    from resana_core.services import ai

    check_csrf(v, csrf)
    await orgs.require_role(v.session, org_id, v.me.id, RECRUITERS)
    allowed, _ = await v.rt.limiter.hit(f"vacancy:{org_id}", limit=8, window_seconds=600)
    if (
        not allowed
        or not 3 <= len(title.strip()) <= 200
        or task not in ("vacancy", "interview_kit")
    ):
        return JSONResponse(
            {"error": v.t("hire.busy" if not allowed else "hire.invalid")},
            status_code=429 if not allowed else 422,
        )
    await v.session.commit()
    try:
        async with asyncio.timeout(65):
            answer = await ai.run_prompt(
                v.rt,
                prompt_id=f"prompts/core/{task}",
                product="core",
                org_id=org_id,
                locale=v.t.locale,
                payload={
                    "title": title,
                    "skills": skills[:500],
                    "mode": mode[:16],
                    "notes": description[:3500],
                },
            )
    except TimeoutError:
        return JSONResponse({"error": v.t("hire.ai_error")}, status_code=504)
    except ProblemError as exc:
        return JSONResponse({"error": v.t("hire.ai_error")}, status_code=exc.status)
    if task == "interview_kit":
        return JSONResponse({"kit": answer["output"], "model": answer["model"]})
    return JSONResponse({"draft": answer["output"]["description"], "model": answer["model"]})


@router.post("/account/applications/{application_id}/onboard", response_model=None)
async def onboard(
    application_id: str, v: Visit, csrf: Text, mobile: Text, agree: Text = ""
) -> Response:
    from resana_core.kit.text import normalize_phone
    from resana_core.services import consent, handover

    check_csrf(v, csrf)
    phone = normalize_phone(mobile)
    if agree != "yes" or not phone or not phone.startswith("+989") or len(phone) != 13:
        return redirect(v, "/account/applications?invalid_phone=1")
    app = await v.session.scalar(
        select(MarketApplication)
        .where(
            MarketApplication.user_id == v.me.id,
            MarketApplication.id == application_id,
            MarketApplication.status == "hired",
        )
        .with_for_update()
    )
    if not app:
        raise not_found("application")
    job = await v.session.get(MarketJob, app.job_id)
    if (
        not job
        or job.product != "core"
        or not await installs.installed(v.session, app.org_id, "pazira")
    ):
        raise not_found("job")
    if app.product_ref:
        return redirect(v, "/account/applications")
    grant = await consent.create_grant(
        v.session,
        org_id=app.org_id,
        product="pazira",
        purpose="pazira.onboarding",
        resource=f"hire:core:{app.id}",
        user_id=v.me.id,
        scope=["contact", "position"],
    )
    await handover.put_hire(
        v.session,
        v.rt,
        product="core",
        org_id=app.org_id,
        ref_id=app.id,
        data={
            "name": v.me.name,
            "email": v.me.email,
            "mobile": phone,
            "position_title": job.title,
            "resana_user_id": v.me.id,
            "consent_grant_id": grant.id,
        },
    )
    app.product_ref = grant.id
    return redirect(v, "/account/applications")


@router.post("/account/applications/{application_id}/onboard/revoke", response_model=None)
async def revoke_onboarding(application_id: str, v: Visit, csrf: Text) -> Response:
    from resana_core.services import consent

    check_csrf(v, csrf)
    app = await v.session.scalar(
        select(MarketApplication)
        .where(
            MarketApplication.id == application_id,
            MarketApplication.user_id == v.me.id,
            MarketApplication.status == "hired",
        )
        .with_for_update()
    )
    if not app or not app.product_ref:
        raise not_found("application")
    grant = await v.session.scalar(
        select(Grant)
        .where(
            Grant.id == app.product_ref,
            Grant.resource == f"hire:core:{app.id}",
            Grant.org_id == app.org_id,
            Grant.user_id == v.me.id,
            Grant.product == "pazira",
            Grant.purpose == "pazira.onboarding",
        )
        .with_for_update()
    )
    if not grant:
        raise not_found("grant")
    await consent.revoke(v.session, grant)
    app.product_ref = None
    job = await v.session.get(MarketJob, app.job_id)
    if job and app.review_plan:
        steps = job.review_plan.get("steps", [])
        remaining = sorted(
            i for i in hiring_plans.done(job, app) if steps[i]["product"] != "pazira"
        )
        app.review_plan = {
            "version": job.review_plan.get("version", 0),
            "done": remaining,
            "revision": app.review_plan.get("revision", 0) + 1,
        }
    return redirect(v, "/account/applications")


RELATED = {
    "ahanroba": ("kadr", "moaref"),
    "kadr": ("vaght", "pazira"),
    "pazira": ("tik", "vaght"),
    "moaref": ("fori", "kadr"),
    "fori": ("niroo", "pazira"),
    "niroo": ("vaght", "pazira"),
    "sohbat": ("vaght", "tavan"),
    "tik": ("pazira", "kadr"),
    "tavan": ("sohbat", "kadr"),
    "vaght": ("sohbat", "niroo"),
    "shafaf": ("ahanroba", "kadr"),
    "jaryan": ("vitrin", "jooya"),
    "vitrin": ("jaryan", "tik"),
    "separ": ("shafaf", "tajrobe"),
    "jooya": ("jaryan", "vitrin"),
    "masir": ("tavan", "tajrobe"),
    "tajrobe": ("masir", "vaght"),
}


@router.get("/guide", response_model=None)
@router.get("/products/{product}", response_model=None)
async def guide(v: Visit, product: str = "") -> Response:
    catalog = {p.id: p for p in await v.session.scalars(select(Product)) if p.id in RELATED}
    if product and product not in catalog:
        raise not_found("product")
    return render(
        v,
        "guide.html",
        groups=GROUPS,
        catalog=catalog,
        product=product,
        current=catalog.get(product),
        related=RELATED.get(product, ()),
    )


@router.get("/orgs/{org_id}/workflows", response_model=None)
@router.post("/orgs/{org_id}/workflows", response_model=None)
async def workflows(org_id: str, v: Visit) -> Response:
    """Check the actual tool catalogue before delegating a task. Never run a tool here."""
    from resana_core import scopes
    from resana_core.mcp.gateway import Principal

    loaded = await _load(v, org_id)
    if isinstance(loaded, Response):
        return loaded
    org, role = loaded
    if role not in RECRUITERS:
        raise forbidden("Recruiter access required")
    ctx = await _context(v, org, role)
    registry = await v.rt.registry()
    agent = v.rt.ai.definitions.get(registry, "resana.hire_copilot")
    if agent is None:
        raise not_found("agent")
    discovered: set[str] | None = None
    if v.request.method == "POST":
        check_csrf(v, str((await v.request.form()).get("csrf") or ""))
        allowed, _ = await v.rt.limiter.hit(
            f"tool-check:{org_id}:{v.me.id}", limit=10, window_seconds=60
        )
        if not allowed:
            raise ProblemError(429, "rate_limited", "try again in a minute")
        principal = Principal(
            user_id=v.me.id,
            org_id=org_id,
            agent=agent.id,
            tools=agent.tools,
            client_id=v.rt.settings.copilot_client_id,
            scope=" ".join(sorted(scopes.AGENT)),
            locale=v.t.locale,
        )
        await v.session.commit()
        try:
            async with asyncio.timeout(12):
                discovered = {spec.name for spec in await v.rt.ai.tools.tools(principal)}
        except TimeoutError:
            discovered = set()
    cards = []
    for play in agent.playbooks:
        if not play.steps:
            continue
        if play.id == "invite_teammate" and role not in orgs.MANAGERS:
            continue
        names = [step.tool for step in play.steps]
        required = sorted({name.split(".")[0] for name in names} - {"core"})
        missing = [key for key in required if key not in ctx["installed"]]
        offline = [key for key in names if discovered is not None and key not in discovered]
        cards.append(
            {
                "id": play.id,
                "title": play.title.get(v.t.locale, play.id),
                "required": required,
                "steps": names,
                "missing": missing,
                "offline": offline,
                "model": bool(play.prompt),
            }
        )
    return render(
        v,
        "orgs/workflows.html",
        section="workflows",
        cards=cards,
        checked=discovered is not None,
        configured=v.rt.llm.configured,
        **ctx,
    )


@router.get("/orgs/{org_id}/copilot/{run_id}/invitation-status", response_model=None)
async def invitation_status(org_id: str, run_id: str, v: Visit) -> Response:
    """Read the mail queue for the signed-in manager's confirmed invitation only."""
    from resana_core.agents import service
    from resana_core.models import Message

    if v.user is None or await orgs.role_of(v.session, org_id, v.me.id) not in orgs.MANAGERS:
        raise not_found("run")
    run = await service.get_run(v.session, run_id)
    if (
        run.org_id != org_id
        or run.on_behalf_of != v.me.id
        or run.requested_by != v.me.id
        or run.agent != "resana.hire_copilot"
        or run.status != "succeeded"
        or run.input.get("playbook") != "invite_teammate"
    ):
        raise not_found("run")
    results = run.output.get("results") or []
    if (
        len(results) != 1
        or results[0].get("tool") != "core.invite_member"
        or results[0].get("status") != "ok"
    ):
        raise not_found("run")
    invitation_id = results[0].get("result", {}).get("result", {}).get("invitation_id")
    status = None
    if invitation_id:
        status = await v.session.scalar(
            select(Message.status).where(
                Message.org_id == org_id,
                Message.product == "core",
                Message.direction == "outbound",
                Message.channel == "email",
                Message.kind == "team_invitation",
                Message.ref == invitation_id,
            )
        )
    state = "unknown"
    if status in {"queued", "retrying", "failed"}:
        state = str(status)
    elif status == "delivered":
        state = "accepted"
    elif status in {"suppressed", "skipped"}:
        state = "unsent"
    return JSONResponse({"state": state}, headers={"Cache-Control": "private, no-store"})


@router.get("/orgs/{org_id}/focus/{run_id}", response_model=None)
@router.post("/orgs/{org_id}/focus/{run_id}", response_model=None)
async def focus(org_id: str, run_id: str, v: Visit) -> Response:
    """Review the actual output and explicitly choose a personal work block. No invitations."""
    from resana_core.agents import guidance, service
    from resana_core.models import CalendarEvent, User
    from resana_core.services import calendar

    loaded = await _load(v, org_id)
    if isinstance(loaded, Response):
        return loaded
    org, role = loaded
    writing = v.request.method == "POST"
    form = await v.request.form() if writing else None
    if form is not None:
        check_csrf(v, str(form.get("csrf") or ""))
        # Serialise replayed submissions, including different runs from the same person.
        await v.session.scalar(select(User.id).where(User.id == v.me.id).with_for_update())
    run = await service.get_run(v.session, run_id)
    if (
        run.org_id != org_id
        or run.on_behalf_of != v.me.id
        or run.requested_by != v.me.id
        or run.agent != "resana.hire_copilot"
        or run.status != "succeeded"
        or not run.output.get("answer")
        or not (
            run.input.get("guidance") in guidance.MODES
            or run.input.get("playbook") == "pipeline_insights"
        )
    ):
        raise not_found("run")
    ref = "brief:" + run_id
    query = select(CalendarEvent).where(
        CalendarEvent.product == "core",
        CalendarEvent.org_id == org_id,
        CalendarEvent.source_ref == ref,
        CalendarEvent.organizer_user_id == v.me.id,
        CalendarEvent.status == "confirmed",
    )
    event = await v.session.scalar(query.with_for_update() if writing else query)
    if event and v.request.query_params.get("download") == "1" and not writing:
        body = calendar.ics_document(
            event,
            method="PUBLISH",
            organizer=None,
            attendees=[],
            domain=v.rt.settings.inbound_domain,
        )
        return Response(
            body,
            media_type="text/calendar",
            headers={
                "Content-Disposition": 'attachment; filename="resana-focus.ics"',
                "Cache-Control": "private, no-store",
            },
        )
    tz, choices = await calendar.focus_options(v.session, v.me, now=datetime.now(UTC))
    note = str(event.description if event else run.output["answer"])[:3000]
    issue = ""
    if form is not None:
        action = str(form.get("action"))
        if action == "cancel":
            if (
                event
                and event.id == form.get("event")
                and not (event.attendee_user_ids or event.external_attendees)
            ):
                await calendar.cancel_event(
                    v.session, v.rt, org_id=org_id, event_id=event.id, product="core"
                )
            return redirect(v, v.request.url.path)
        if action != "reserve":
            raise invalid("invalid calendar action")
        if event:
            return redirect(v, v.request.url.path)
        slot = next((s for s in choices if s.isoformat() == form.get("slot")), None)
        note = str(form.get("note") or "").replace("\r", "").strip()
        if not slot:
            issue = v.t("focus.changed")
        elif not 1 <= len(note) <= 3000 or "\0" in note:
            issue = v.t("focus.invalid")
        else:
            created = await calendar.create_event(
                v.session,
                v.rt,
                org_id=org_id,
                product="core",
                body={
                    "organizer_user_id": v.me.id,
                    "title": v.t("focus.title"),
                    "description": note,
                    "start": slot.isoformat(),
                    "end": (slot + timedelta(minutes=30)).isoformat(),
                    "timezone": tz,
                    "send_invites": False,
                },
            )
            created.source_ref = ref
            return redirect(v, v.request.url.path)
    return render(
        v,
        "orgs/focus.html",
        section="workflows",
        error=issue,
        status=409 if issue else 200,
        run=run,
        note=note,
        event=event,
        tz=tz,
        slots=choices,
        **await _context(v, org, role),
    )


QUEUE_TABS = ("all", "due", "help", "free", "mine", "reviewed")


@router.get("/orgs/{org_id}/follow-ups", response_model=None)
async def followups(
    org_id: str, v: Visit, view: str = "all", page: int = 1, stale: str = ""
) -> Response:
    loaded = await _load(v, org_id)
    if isinstance(loaded, Response):
        return loaded
    org, role = loaded
    if role not in RECRUITERS:
        raise forbidden()
    if view not in QUEUE_TABS or not 1 <= page <= 100000:
        raise invalid("Invalid follow-up filter")
    people = await orgs.members(v.session, org_id, include_invited=False)
    labels = {
        p["user_id"]: p["name"]
        for p in people
        if p["role"] in RECRUITERS and p["status"] == "active"
    }
    chosen = candidate_steps.review_filters(dict(v.request.query_params))
    return render(
        v,
        "orgs/followups.html",
        filters=chosen,
        facets=candidate_steps.QUEUE_FACETS,
        extra_query=("&" + urlencode(chosen)) if chosen else "",
        section="followups",
        view=view,
        tabs=QUEUE_TABS,
        page=page,
        team=labels,
        covered_count=v.request.query_params.get("covered") in {str(n) for n in range(1, 26)},
        stale=stale,
        **await candidate_steps.queue(v.session, org_id, v.me.id, view, page, chosen),
        **await _context(v, org, role),
    )


@router.post("/orgs/{org_id}/follow-ups/cover", response_model=None)
async def cover_followups(
    org_id: str,
    v: Visit,
    csrf: Text,
    substitute: Text,
    days: Annotated[int, Form()],
    selection: Annotated[list[str] | None, Form()] = None,
) -> Response:
    check_csrf(v, csrf)
    selected: dict[str, int] = {}
    for item in selection or []:
        key, _, revision = item.rpartition(":")
        if (
            not key
            or key in selected
            or len(key) > 40
            or not revision.isdecimal()
            or len(revision) > 9
        ):
            raise invalid("Check the selected follow-ups")
        selected[key] = int(revision)
    try:
        await candidate_steps.cover(v.session, org_id, v.me.id, substitute, days, selected)
    except ProblemError as exc:
        if exc.status not in (409, 422):
            raise
        return render(
            v,
            "error.html",
            status=exc.status,
            title=v.t("queue.stale" if exc.status == 409 else "queue.cover_invalid"),
            message=v.t("queue.cover_unchanged"),
            followups_return=org_id,
        )
    return redirect(v, f"/orgs/{org_id}/follow-ups?covered={len(selected)}#requests")


@router.post("/orgs/{org_id}/follow-ups/{step_id}", response_model=None)
async def followup_action(
    org_id: str,
    step_id: str,
    v: Visit,
    csrf: Text,
    action: Text,
    revision: Annotated[int, Form()],
    view: Text = "all",
    page: Annotated[int, Form()] = 1,
) -> Response:
    check_csrf(v, csrf)
    role = await orgs.require_role(v.session, org_id, v.me.id, RECRUITERS)
    if view not in QUEUE_TABS or not 1 <= page <= 100000:
        raise invalid("Invalid follow-up filter")
    target = f"/orgs/{org_id}/follow-ups?view={view}&page={page}"
    chosen = candidate_steps.review_filters(dict(v.request.query_params))
    if chosen:
        target += "&" + urlencode(chosen)
    try:
        await candidate_steps.review(
            v.session, org_id, v.me.id, step_id, revision, action, role in orgs.MANAGERS
        )
    except ProblemError as exc:
        if exc.status != 409:
            raise
        target += "&stale=1"
    return redirect(v, target)


async def _owned_role(v: Visitor, org_id: str, job_id: str, lock: bool) -> MarketJob:
    row = select(MarketJob).where(
        MarketJob.org_id == org_id, MarketJob.id == job_id, MarketJob.product == "core"
    )
    job = await v.session.scalar(row.with_for_update() if lock else row)
    if not job:
        raise not_found("job")
    return job


@router.get("/orgs/{org_id}/jobs/{job_id}/pipeline", response_model=None)
async def pipeline_builder(
    org_id: str, job_id: str, v: Visit, source: str = "", issue: str = ""
) -> Response:
    loaded = await _load(v, org_id)
    if isinstance(loaded, Response):
        return loaded
    org, role = loaded
    if role not in RECRUITERS:
        raise forbidden()
    job = await _owned_role(v, org_id, job_id, False)
    template = await _owned_role(v, org_id, source, False) if source else job
    others = (
        await v.session.execute(
            select(MarketJob.id, MarketJob.title)
            .where(
                MarketJob.org_id == org_id,
                MarketJob.product == "core",
                MarketJob.id != job.id,
                MarketJob.review_plan["version"].astext.is_not(None),
            )
            .order_by(MarketJob.title)
        )
    ).all()
    ctx = await _context(v, org, role)
    return render(
        v,
        "orgs/pipeline.html",
        job=job,
        section="jobs",
        others=others,
        source=source,
        issue=issue,
        ai_ready=v.rt.llm.configured,
        initial=template.review_plan.get("steps", []),
        phases=hiring_plans.PHASES,
        tools=hiring_plans.targets(ctx["products"], org_id, v.t.locale),
        **ctx,
    )


@router.post("/orgs/{org_id}/jobs/{job_id}/pipeline/proposal", response_model=None)
async def pipeline_proposal(org_id: str, job_id: str, v: Visit, csrf: Text, goal: Text) -> Response:
    """The assistant has no write tools. Publishing is a separate versioned operation."""
    from fastapi.responses import JSONResponse

    from resana_core.services import ai

    check_csrf(v, csrf)
    await orgs.require_role(v.session, org_id, v.me.id, orgs.MANAGERS)
    job = await _owned_role(v, org_id, job_id, False)
    if job.status == "closed" or not 3 <= len(goal.strip()) <= 500:
        return JSONResponse({"error": v.t("hire.invalid")}, status_code=422)
    if not v.rt.llm.configured:
        return JSONResponse({"error": v.t("hire.ai_error")}, status_code=503)
    allowed, _ = await v.rt.limiter.hit(f"plan:{org_id}", limit=8, window_seconds=600)
    if not allowed:
        return JSONResponse({"error": v.t("hire.busy")}, status_code=429)
    installed = await installs.products_of(v.session, org_id)
    payload = {
        "goal": goal.strip(),
        "role": job.title,
        "skills": job.skills[:15],
        "available_tools": hiring_plans.placements(installed),
    }
    await v.session.commit()
    try:
        async with asyncio.timeout(65):
            answer = await ai.run_prompt(
                v.rt,
                prompt_id="prompts/core/hiring_plan",
                product="core",
                org_id=org_id,
                locale=v.t.locale,
                payload=payload,
            )
        proposal = answer["output"]
        steps = hiring_plans.proposed_steps(proposal, installed)
    except TimeoutError:
        return JSONResponse({"error": v.t("hire.ai_error")}, status_code=504)
    except ProblemError as exc:
        return JSONResponse(
            {"error": v.t("hire.ai_error")}, status_code=429 if exc.status == 429 else 502
        )
    return JSONResponse(
        {"steps": steps, "rationale": proposal["rationale"], "model": answer["model"]},
        headers={"Cache-Control": "no-store"},
    )


@router.post("/orgs/{org_id}/jobs/{job_id}/pipeline", response_model=None)
async def publish_pipeline(
    org_id: str, job_id: str, v: Visit, csrf: Text, version: Annotated[int, Form()], intent: Text
) -> Response:
    check_csrf(v, csrf)
    await orgs.require_role(v.session, org_id, v.me.id, orgs.MANAGERS)
    job = await _owned_role(v, org_id, job_id, True)
    if job.status == "closed":
        raise invalid("Closed role")
    route = f"/orgs/{org_id}/jobs/{job_id}/pipeline"
    if version != job.review_plan.get("version", 0):
        return redirect(v, route + "?issue=changed")
    data = await v.request.form()
    fields = ("product", "phase", "title", "rule")
    arrays = [data.getlist(k) for k in fields]
    sizes = {len(values) for values in arrays}
    if len(sizes) != 1 or (intent == "save" and not arrays[0]) or intent not in ("save", "clear"):
        return redirect(v, route + "?issue=invalid")
    raw = [dict(zip(fields, values, strict=True)) for values in zip(*arrays, strict=True)]
    try:
        steps = hiring_plans.normalize(
            raw if intent == "save" else [], await installs.products_of(v.session, org_id)
        )
    except ProblemError:
        return redirect(v, route + "?issue=invalid")
    if steps != job.review_plan.get("steps", []):
        job.review_plan = {"version": version + 1, "steps": steps}
        await audit.record(
            v.session,
            org_id=org_id,
            product="core",
            actor={"type": "user", "id": v.me.id},
            action="hiring.pipeline.updated",
            subject=job.id,
            meta={"version": version + 1, "count": len(steps)},
        )
    return redirect(v, f"/orgs/{org_id}/jobs?job={job.id}&published=1")


@router.post("/orgs/{org_id}/jobs/{job_id}/checks", response_model=None)
async def pipeline_check(
    org_id: str,
    job_id: str,
    v: Visit,
    csrf: Text,
    application: Text,
    version: Annotated[int, Form()],
    position: Annotated[int, Form()],
    action: Text,
    revision: Annotated[int, Form()],
) -> Response:
    check_csrf(v, csrf)
    await orgs.require_role(v.session, org_id, v.me.id, RECRUITERS)
    job = await _owned_role(v, org_id, job_id, True)
    app = await v.session.scalar(
        select(MarketApplication)
        .join(Grant, Grant.id == MarketApplication.grant_id)
        .where(
            MarketApplication.org_id == org_id,
            MarketApplication.id == application,
            MarketApplication.job_id == job.id,
            Grant.product == "core",
            Grant.org_id == org_id,
            Grant.user_id == MarketApplication.user_id,
            Grant.revoked_at.is_(None),
            MarketApplication.status.not_in(("withdrawn", "rejected")),
        )
        .with_for_update()
    )
    if not app:
        raise not_found("application")
    target = f"/orgs/{org_id}/jobs?job={job_id}&review={app.id}"
    if version != job.review_plan.get("version", 0) or revision != app.review_plan.get(
        "revision", 0
    ):
        return redirect(v, target + "&issue=changed#record-" + app.id)
    steps = job.review_plan.get("steps", [])
    if position < 0 or position >= len(steps) or action not in ("verify", "reopen"):
        raise invalid("Unknown review step")
    item = steps[position]
    if not hiring_plans.actionable(item["phase"], app.status):
        raise invalid("Advance to this stage before reviewing it")
    checked = hiring_plans.done(job, app)
    if action == "verify":
        if item["product"] == "pazira":
            grant = await v.session.get(Grant, app.product_ref) if app.product_ref else None
            if (
                not grant
                or grant.product != "pazira"
                or grant.resource != f"hire:core:{app.id}"
                or grant.purpose != "pazira.onboarding"
                or grant.revoked_at
                or grant.org_id != org_id
                or grant.user_id != app.user_id
            ):
                raise forbidden("Pazira requires a separate active consent")
        if item["product"] != "core" and not await installs.installed(
            v.session, org_id, item["product"]
        ):
            raise forbidden("Install this product first")
        if any(
            i not in checked
            and steps[i]["rule"] == "required"
            and (app.status != "hired" or steps[i]["phase"] == "hired")
            for i in range(position)
        ):
            return redirect(v, target + "&issue=blocked#record-" + app.id)
        checked.add(position)
    else:
        checked.discard(position)
    app.review_plan = {"version": version, "revision": revision + 1, "done": sorted(checked)}
    await audit.record(
        v.session,
        org_id=org_id,
        product="core",
        actor={"type": "user", "id": v.me.id},
        action="hiring.pipeline." + action,
        subject=app.id,
        meta={"version": version, "position": position, "product": item["product"]},
    )
    return redirect(v, target + "#record-" + app.id)


def _broadcastable(org: Org, job: MarketJob) -> bool:
    return bool(
        org.verified_at
        and not org.deleted_at
        and job.product == "core"
        and job.status == "published"
        and (not job.expires_at or job.expires_at > datetime.now(UTC))
    )


def _post_text(v: Visitor, org: Org, job: MarketJob) -> str:
    title = " · ".join(x for x in [job.title, org.name, job.city] if x)
    return title + "\n" + marketplace.job_url(v.rt.settings.public_url, job.id)


async def _channel_panel(v: Visitor, org: Org, job: MarketJob) -> dict[str, Any]:
    text = _post_text(v, org, job)
    channels = [
        c
        for c in await connectors.list_connections(v.session, org.id, connectors.CHANNEL_KIND)
        if c.provider in connectors.MESSENGERS and c.status == "active"
    ]
    posts = await v.session.scalars(
        select(ExternalPost).where(
            ExternalPost.org_id == org.id,
            ExternalPost.product == "core",
            ExternalPost.status == "published",
            ExternalPost.text == text,
        )
    )
    return {
        "text": text,
        "channels": channels,
        "receipts": {post.connection_id: post.id for post in posts},
    }


@router.post("/orgs/{org_id}/jobs/{job_id}/broadcast", response_model=None)
async def broadcast(
    org_id: str, job_id: str, v: Visit, csrf: Text, channel: Text, preview: Text
) -> Response:
    """Publish exactly the reviewed text, serializing repeat clicks on one vacancy."""
    check_csrf(v, csrf)
    await orgs.require_role(v.session, org_id, v.me.id, orgs.MANAGERS)
    org = await orgs.get_org(v.session, org_id)
    job = await _owned_role(v, org_id, job_id, True)
    destination = f"/orgs/{org_id}/jobs?job={job_id}"
    text = _post_text(v, org, job)
    if not _broadcastable(org, job) or preview.replace("\r\n", "\n") != text:
        return redirect(v, destination + "&broadcast=changed#broadcast")
    target = await v.session.get(Connection, channel)
    if (
        not target
        or target.org_id != org_id
        or target.kind != connectors.CHANNEL_KIND
        or target.user_id is not None
        or target.revoked_at
        or target.status != "active"
        or target.provider not in connectors.MESSENGERS
    ):
        raise not_found("connection")
    existing = await v.session.scalar(
        select(ExternalPost.id).where(
            ExternalPost.org_id == org_id,
            ExternalPost.connection_id == channel,
            ExternalPost.status == "published",
            ExternalPost.product == "core",
            ExternalPost.text == text,
        )
    )
    if not existing:
        allowed, _ = await v.rt.limiter.hit(f"broadcast:{org_id}", limit=10, window_seconds=60)
        if not allowed:
            raise ProblemError(429, "rate_limited", "Too many channel posts")
        try:
            receipt = await connectors.post_message(
                v.session,
                v.rt,
                org_id=org_id,
                connection_id=channel,
                text=text,
                product="core",
                locale=v.t.locale,
            )
        except ProblemError:
            return redirect(v, destination + "&broadcast=failed#broadcast")
        await audit.record(
            v.session,
            org_id=org_id,
            product="core",
            actor={"type": "user", "id": v.me.id},
            action="hiring.channel.published",
            subject=job.id,
            meta={"provider": target.provider, "receipt": receipt["id"]},
        )
    return redirect(v, destination + "&broadcast=receipt#broadcast")
