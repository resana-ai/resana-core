from typing import Annotated, Any
from urllib.parse import urlencode

from fastapi import APIRouter, File, Form, Query, UploadFile
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import func, select

from resana_core.errors import ProblemError, not_found
from resana_core.kit.csp import form_source
from resana_core.models import (
    AgentRun,
    Connection,
    MessengerUpdate,
    Org,
    Payment,
    Product,
    VerificationRequest,
    WebhookSubscription,
)
from resana_core.services import (
    billing,
    bot_updates,
    connectors,
    installs,
    marketplace,
    mission_charges,
    orgs,
    platform_links,
    zoom_meetings,
)
from resana_core.services.orgs import MANAGERS
from resana_core.web.core import Visit, Visitor, check_csrf, redirect, render
from resana_core.web.routes_account import save_upload

router = APIRouter(include_in_schema=False)
Text = Annotated[str, Form()]
OptText = Annotated[str, Form()]


def _error_text(v: Visitor, exc: ProblemError) -> str:
    keys = (f"errors.field_{exc.extra.get('field')}", f"errors.{exc.code}")
    return next((v.t(key) for key in keys if v.t.has(key)), exc.detail)


async def _load(v: Visitor, org_id: str) -> tuple[Org, str] | Response:
    if v.user is None:
        query = v.request.url.path
        return redirect(v, f"/signin?{urlencode({'next': query})}")
    role = await orgs.role_of(v.session, org_id, v.me.id)
    if role is None:
        return render(
            v,
            "error.html",
            status=404,
            title=v.t("errors.access_changed"),
            message=v.t("errors.access_help"),
            workspace_return=True,
        )
    return await orgs.get_org(v.session, org_id), role


async def _context(v: Visitor, org: Org, role: str) -> dict[str, Any]:
    product_rows = (await v.session.scalars(select(Product))).all()
    return {
        "org": org,
        "installed": await installs.products_of(v.session, org.id),
        "role": role,
        "manager": role in MANAGERS,
        "products": product_rows,
    }


@router.get("/workspace/access-changed", response_model=None)
async def workspace_changed(v: Visit) -> Response:
    return render(
        v,
        "error.html",
        workspace_return=True,
        title=v.t("errors.access_changed"),
        message=v.t("errors.access_help"),
    )


@router.head("/orgs/{org_id}/access", response_model=None)
async def workspace_access(org_id: str, v: Visit) -> Response:
    """Revalidate the exact identity and role that rendered an open workspace tab."""
    headers = {"Cache-Control": "private, no-store"}
    if v.user and v.request.headers.get("x-page-user") == v.me.id:
        role = await orgs.role_of(v.session, org_id, v.me.id)
        if role and role == v.request.headers.get("x-page-role"):
            active = await v.session.scalar(
                select(Org.id).where(Org.id == org_id, Org.deleted_at.is_(None))
            )
            if active:
                return Response(status_code=204, headers=headers)
    return Response(status_code=404, headers=headers)


@router.get("/orgs/{org_id}", response_model=None)
async def overview(
    org_id: str, v: Visit, created: str = "", joined: str = "", saved: str = "", days: int = 30
) -> Response:
    loaded = await _load(v, org_id)
    if isinstance(loaded, Response):
        return loaded
    org, role = loaded
    ctx = await _context(v, org, role)
    members = await orgs.members(v.session, org.id, include_invited=False)
    if role in (*MANAGERS, "recruiter"):
        ctx.update(
            await marketplace.hiring_overview(
                v.session, org_id=org_id, installed=ctx["installed"], days=days
            )
        )
        # Only the signed-in author's own guided brief, scoped to this submission window.
        # The latest active counts are independent of what an earlier brief reported.
        ctx["latest_brief"] = await v.session.scalar(
            select(AgentRun)
            .where(
                AgentRun.org_id == org_id,
                AgentRun.requested_by == v.me.id,
                AgentRun.on_behalf_of == v.me.id,
                AgentRun.agent == "resana.hire_copilot",
                AgentRun.executor == "core",
                AgentRun.parent_run_id.is_(None),
                AgentRun.status == "succeeded",
                AgentRun.input["playbook"].astext == "pipeline_snapshot",
                AgentRun.input["inputs"]["days"].astext == str(ctx["days"]),
                AgentRun.input["guidance"].astext.in_(("actions", "risks", "handover")),
                AgentRun.output["answer"].astext != "",
            )
            .order_by(AgentRun.created_at.desc())
            .limit(1)
        )
    subscriptions = []
    for product in ctx["products"]:
        sub, plan = await billing.subscription(v.session, org.id, product.id)
        if sub and plan:
            subscriptions.append(
                (product, plan, sub, await billing.usage(v.session, org.id, product.id))
            )
    notice = None
    if created:
        notice = v.t("org.created_notice")
    elif joined:
        notice = v.t("org.joined_notice")
    elif saved:
        notice = v.t("account.saved")
    return render(
        v,
        "orgs/overview.html",
        section="overview",
        has_model=v.rt.ai.router.configured,
        members_count=len(members),
        subscriptions=subscriptions,
        notice=notice,
        **ctx,
    )


@router.post("/orgs/{org_id}", response_model=None)
async def save(org_id: str, v: Visit) -> Response:
    form = await v.request.form()
    check_csrf(v, str(form.get("csrf") or ""))
    loaded = await _load(v, org_id)
    if isinstance(loaded, Response):
        return loaded
    org, role = loaded
    if role not in MANAGERS:
        return redirect(v, f"/orgs/{org_id}")
    changes = {
        k: str(form.get(k) or "")
        for k in (
            "name",
            "name_en",
            "website",
            "industry",
            "size",
            "city",
            "about_fa",
            "about_en",
            "brand_color",
        )
    }
    logo = form.get("logo")
    try:
        if isinstance(logo, UploadFile) and logo.filename:
            changes["logo_file_id"] = await _store_logo(v, org, logo)
        await orgs.update_org(v.session, org, v.me, changes)
    except ProblemError as exc:
        ctx = await _context(v, org, role)
        return render(
            v,
            "orgs/overview.html",
            status=exc.status,
            section="overview",
            members_count=0,
            subscriptions=[],
            error=_error_text(v, exc),
            **ctx,
        )
    return redirect(v, f"/orgs/{org_id}?saved=1")


@router.post("/orgs/{org_id}/close", response_model=None)
async def close(org_id: str, v: Visit, csrf: Text, confirm: OptText = "") -> Response:
    check_csrf(v, csrf)
    loaded = await _load(v, org_id)
    if isinstance(loaded, Response):
        return loaded
    org, role = loaded
    if role != "owner" or confirm.strip() != org.name:
        ctx = await _context(v, org, role)
        return render(
            v,
            "orgs/overview.html",
            status=403 if role != "owner" else 422,
            section="overview",
            members_count=0,
            subscriptions=[],
            error=v.t("org.close_mismatch" if role == "owner" else "errors.forbidden"),
            **ctx,
        )
    await orgs.close_org(v.session, org_id=org_id, actor=v.me)
    return redirect(v, "/account?closed=1")


async def _store_logo(v: Visitor, org: Org, logo: UploadFile) -> str:
    data = await logo.read(v.rt.settings.max_upload_bytes + 1)
    stored = await save_upload(v, data, logo.filename or "logo", logo.content_type or "image/png")
    if not stored.content_type.startswith("image/"):
        raise ProblemError(415, "unsupported_media_type", "the logo must be an image")
    stored.org_id = org.id
    return stored.id


@router.get("/orgs/{org_id}/billing/operations", response_model=None)
@router.get("/orgs/{org_id}/billing/operations/{entry_id}", response_model=None)
async def agent_operations(
    org_id: str, v: Visit, entry_id: str | None = None, page: int = 1
) -> Response:
    loaded = await _load(v, org_id)
    if isinstance(loaded, Response):
        return loaded
    org, role = loaded
    page = min(max(1, page), 1_000_000)
    records = (
        await mission_charges.rows(v.session, org.id, entry_id, page) if role in MANAGERS else []
    )
    if role not in MANAGERS or (entry_id is not None and not records):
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
        "orgs/charges.html",
        section="billing",
        records=records[: mission_charges.SIZE],
        current=records[0] if entry_id else None,
        page=page,
        more=len(records) > mission_charges.SIZE,
        **await _context(v, org, role),
    )


@router.get("/orgs/{org_id}/billing", response_model=None)
async def billing_page(
    org_id: str,
    v: Visit,
    product: str = "",
    receipt: str = "",
    failed: str = "",
    state: str = "",
    page: int = 1,
) -> Response:
    loaded = await _load(v, org_id)
    if isinstance(loaded, Response):
        return loaded
    org, role = loaded
    ctx = await _context(v, org, role)
    product = await billing.resolve_product(v.session, product or None)
    catalog = (await v.session.scalars(select(Product).order_by(Product.created_at))).all()
    sub, plan = await billing.subscription(v.session, org.id, product)
    payments: list[Payment] = []
    notice = error = None
    total, pages = 0, 1
    states = ("pending", "paid", "failed", "cancelled")
    if state not in states:
        state = ""
    if role in MANAGERS:
        history = select(Payment).where(Payment.org_id == org.id, Payment.product == product)
        # A query parameter alone never establishes payment or entitlement.
        if receipt:
            result = await v.session.scalar(history.where(Payment.id == receipt))
            if result and result.status == "paid" and result.verified_at:
                notice = v.t("billing.paid_notice")
            elif result and result.status in ("failed", "cancelled"):
                error = v.t("billing.failed_notice")
        elif failed == "payments_unavailable":
            error = v.t("errors.payments_unavailable")
        elif failed:
            error = v.t("billing.failed_notice")
        if state:
            history = history.where(Payment.status == state)
        total = await v.session.scalar(history.with_only_columns(func.count())) or 0
        pages = max(1, (total + 19) // 20)
        page = min(max(1, page), pages)
        payments = list(
            await v.session.scalars(
                history.order_by(Payment.created_at.desc(), Payment.id.desc())
                .offset((page - 1) * 20)
                .limit(20)
            )
        )
    if v.rt.payments is not None:
        # the checkout form's answer redirects to the gateway's payment page
        v.allow_form_target(v.rt.payments.origin)
    plans = await billing.plans(v.session, product)
    return render(
        v,
        "orgs/billing.html",
        section="billing",
        product=product,
        limit_info=next((p.limits for p in catalog if p.id == product), {}),
        plans=plans,
        payment_labels={p.id: p.name_fa if v.t.locale == "fa" else p.name_en for p in plans},
        current_plan=plan,
        checkout_home=next((p.app_url for p in catalog if p.id == product), None),
        subscription=sub,
        usage=await billing.usage(v.session, org.id, product),
        payments=payments,
        payment_total=total,
        payment_pages=pages,
        payment_page=page,
        payment_states=states,
        payment_state=state,
        payments_enabled=v.rt.payments is not None,
        notice=notice,
        error=error,
        **{**ctx, "products": catalog},
    )


@router.post("/orgs/{org_id}/billing/checkout", response_model=None)
async def checkout(
    org_id: str,
    v: Visit,
    plan_id: Text,
    period: Text,
    csrf: Text,
    product: OptText = "",
    seats: OptText = "",
) -> Response:
    check_csrf(v, csrf)
    loaded = await _load(v, org_id)
    if isinstance(loaded, Response):
        return loaded
    org, role = loaded
    if role not in ("owner", "admin"):
        return redirect(v, f"/orgs/{org_id}/billing")
    try:
        product = await billing.resolve_product(v.session, product or None)
        url = await billing.start_checkout(
            v.session,
            v.rt,
            org_id=org.id,
            product=product,
            plan_id=plan_id,
            period=period,
            user=v.me,
            seats=(int(seats) if seats.isdecimal() and len(seats) <= 10 else 0) if seats else None,
        )
    except ProblemError as exc:
        await v.session.commit()
        query = {"failed": exc.code}
        if exc.code != "not_found" and product:
            query["product"] = product
        return redirect(v, f"/orgs/{org_id}/billing?{urlencode(query)}")
    return redirect(v, url)


@router.get("/billing/callback/{payment_id}", response_model=None)
async def callback(
    payment_id: str,
    v: Visit,
    authority: Annotated[str, Query(alias="Authority")] = "",
    status: Annotated[str, Query(alias="Status")] = "",
) -> Response:
    try:
        payment = await billing.finish_checkout(
            v.session, v.rt, payment_id=payment_id, authority=authority, status=status
        )
    except ProblemError as exc:
        uncertain = exc.code in ("gateway_error", "payments_unavailable")
        return render(
            v,
            "error.html",
            status=exc.status if uncertain else 400,
            title=v.t("billing.unverified_title" if uncertain else "billing.failed_title"),
            message=v.t("billing.unverified_notice" if uncertain else "billing.failed_notice"),
        )
    flag = "paid=1" if payment.status == "paid" else "failed=1"
    if payment.return_url:
        joiner = "&" if "?" in payment.return_url else "?"
        return RedirectResponse(
            f"{payment.return_url}{joiner}payment_id={payment.id}&{flag}", status_code=303
        )
    query = urlencode({"product": payment.product, "receipt": payment.id})
    return redirect(v, f"/orgs/{payment.org_id}/billing?{query}#payments")


@router.get("/orgs/{org_id}/integrations", response_model=None)
async def integrations(org_id: str, v: Visit, connected: str = "") -> Response:
    loaded = await _load(v, org_id)
    if isinstance(loaded, Response):
        return loaded
    org, role = loaded
    ctx = await _context(v, org, role)
    bot_product = await v.session.get(Product, "moaref") if "moaref" in ctx["installed"] else None
    base = (bot_product.app_url or "").rstrip("/") if bot_product else ""
    settings_link = (
        base + f"/{v.t.locale}/settings/bots"
        if base.startswith("https://") and form_source(base) == base
        else ""
    )
    checks = (
        await v.session.scalars(
            select(MessengerUpdate)
            .where(
                MessengerUpdate.org_id == org_id,
                MessengerUpdate.product == "moaref",
                MessengerUpdate.kind == bot_updates.PING,
            )
            .order_by(MessengerUpdate.created_at.desc())
            .limit(4)
        )
        if role in MANAGERS
        else None
    )
    hooks = []
    if role in MANAGERS:
        subscriptions = await v.session.scalars(
            select(WebhookSubscription).where(
                WebhookSubscription.org_id == org.id, WebhookSubscription.status != "deleted"
            )
        )
        # Webhook credentials frequently travel in paths and query strings.
        hooks = [
            {"url": form_source(row.url) or "—", "events": row.events, "status": row.status}
            for row in subscriptions
        ]
    return render(
        v,
        "orgs/integrations.html",
        section="integrations",
        connections=await connectors.list_connections(v.session, org.id),
        providers=connectors.MESSENGERS,
        check_state=platform_links.check_state,
        agreements=await platform_links.missing_agreements(v.session, v.rt),
        zoom_mapped=await zoom_meetings.configured(v.rt, v.session, org_id, v.me.id) is not None,
        hooks=hooks,
        bot_settings=settings_link if role in MANAGERS else "",
        bot_testable=bool(bot_updates.hook_url(bot_product)),
        delivery_checks=checks.all() if checks is not None else [],
        notice=v.t("integrations.connected") if connected else None,
        **ctx,
    )


@router.post("/orgs/{org_id}/integrations", response_model=None)
async def connect(
    org_id: str, v: Visit, provider: Text, bot_token: Text, channel: Text, csrf: Text
) -> Response:
    check_csrf(v, csrf)
    loaded = await _load(v, org_id)
    if isinstance(loaded, Response):
        return loaded
    org, role = loaded
    if role not in MANAGERS:
        await orgs.require_role(v.session, org_id, v.me.id, MANAGERS)
    try:
        await connectors.connect_messenger(
            v.session,
            v.rt,
            org_id=org.id,
            actor=v.me,
            provider=provider,
            token=bot_token,
            channel=channel,
        )
    except ProblemError as exc:
        await v.rollback(org)
        ctx = await _context(v, org, role)
        return render(
            v,
            "orgs/integrations.html",
            status=exc.status,
            section="integrations",
            connections=await connectors.list_connections(v.session, org.id),
            providers=connectors.MESSENGERS,
            check_state=platform_links.check_state,
            agreements=await platform_links.missing_agreements(v.session, v.rt),
            zoom_mapped=await zoom_meetings.configured(v.rt, v.session, org_id, v.me.id)
            is not None,
            hooks=[],
            error=_error_text(v, exc),
            **ctx,
        )
    return redirect(v, f"/orgs/{org_id}/integrations?connected=1")


@router.post("/orgs/{org_id}/integrations/check-bot", response_model=None)
async def check_bot(org_id: str, v: Visit, csrf: Text) -> Response:
    check_csrf(v, csrf)
    await orgs.require_role(v.session, org_id, v.me.id, MANAGERS)
    if not await installs.installed(v.session, org_id, "moaref"):
        raise not_found("product")
    await bot_updates.ping(
        v.session, v.rt, org_id=org_id, product="moaref", actor={"type": "user", "id": v.me.id}
    )
    return redirect(v, f"/orgs/{org_id}/integrations#bot-delivery")


@router.post("/orgs/{org_id}/integrations/{connection_id}/remove", response_model=None)
async def disconnect(org_id: str, connection_id: str, v: Visit, csrf: Text) -> Response:
    check_csrf(v, csrf)
    loaded = await _load(v, org_id)
    if isinstance(loaded, Response):
        return loaded
    await orgs.require_role(v.session, org_id, v.me.id, MANAGERS)
    connection = await v.session.get(Connection, connection_id)
    if not connection or connection.org_id != org_id or connection.user_id or connection.revoked_at:
        raise not_found("connection")
    await bot_updates.unregister(v.rt, connection)
    await connectors.revoke(v.session, org_id=org_id, actor=v.me, connection_id=connection_id)
    return redirect(v, f"/orgs/{org_id}/integrations")


@router.get("/orgs/{org_id}/verification", response_model=None)
async def verification(org_id: str, v: Visit, submitted: str = "") -> Response:
    loaded = await _load(v, org_id)
    if isinstance(loaded, Response):
        return loaded
    org, role = loaded
    ctx = await _context(v, org, role)
    requests = (
        await v.session.scalars(
            select(VerificationRequest)
            .where(VerificationRequest.org_id == org.id)
            .order_by(VerificationRequest.submitted_at.desc())
        )
    ).all()
    return render(
        v,
        "orgs/verification.html",
        section="verification",
        requests=requests,
        form={},
        notice=v.t("verification.submitted") if submitted else None,
        **ctx,
    )


@router.post("/orgs/{org_id}/verification", response_model=None)
async def submit_verification(
    org_id: str,
    v: Visit,
    legal_name: Text,
    national_id: Text,
    csrf: Text,
    registration_number: OptText = "",
    website: OptText = "",
    domain_email: OptText = "",
    document: Annotated[UploadFile | None, File()] = None,
) -> Response:
    check_csrf(v, csrf)
    loaded = await _load(v, org_id)
    if isinstance(loaded, Response):
        return loaded
    org, role = loaded
    try:
        file_ids: list[str] = []
        if document is not None and document.filename:
            stored = await save_upload(
                v,
                await document.read(v.rt.settings.max_upload_bytes + 1),
                document.filename,
                document.content_type or "application/pdf",
            )
            stored.org_id = org.id
            file_ids.append(stored.id)
        await orgs.request_verification(
            v.session,
            org_id=org.id,
            actor=v.me,
            legal_name=legal_name,
            national_id=national_id,
            registration_number=registration_number,
            website=website,
            domain_email=domain_email,
            document_file_ids=file_ids,
        )
    except ProblemError as exc:
        await v.rollback(org)
        ctx = await _context(v, org, role)
        return render(
            v,
            "orgs/verification.html",
            status=exc.status,
            section="verification",
            requests=[],
            form={
                "legal_name": legal_name,
                "national_id": national_id,
                "registration_number": registration_number,
                "website": website,
                "domain_email": domain_email,
            },
            error=_error_text(v, exc),
            **ctx,
        )
    return redirect(v, f"/orgs/{org_id}/verification?submitted=1")
