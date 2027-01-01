import hashlib
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import Response
from sqlalchemy import func, select

from resana_core.errors import ProblemError, invalid, not_found
from resana_core.kit.ids import is_id
from resana_core.kit.text import to_ascii_digits
from resana_core.models import (
    BrowserSession,
    DsrRequest,
    Handoff,
    MarketApplication,
    MarketJob,
    Notification,
    NotificationPreference,
    OAuthClient,
    OAuthConsent,
    Org,
    OrgProduct,
    StoredFile,
    User,
)
from resana_core.services import (
    accounts,
    calendar,
    candidate_steps,
    comms,
    consent,
    federation,
    files,
    marketplace,
    notices,
    notification_threads,
    oauth,
    orgs,
    person_chats,
    schedule,
)
from resana_core.services.comms import DEFAULT_EMAIL_KINDS
from resana_core.web.core import Visit, Visitor, check_csrf, redirect, render
from resana_core.web.problems import FA, explain

router = APIRouter(include_in_schema=False)
Text = Annotated[str, Form()]
OptText = Annotated[str, Form()]

EMAIL_KINDS = notices.KINDS
NOTICE_PROBLEMS = {
    "digest": "choose when the summary is sent",
    "quiet_hours": "quiet hours need a start and a different end",
    "chats": "unknown notice kind or chat",
}
CHAT_NOTICES = {
    False: {"unlinked": "The chat was unlinked.", "sent": "The test message was accepted."},
    True: {"unlinked": "گفت‌وگو جدا شد.", "sent": "پیام آزمایشی پذیرفته شد."},
}
WEEKDAY_ORDER = ("sat", "sun", "mon", "tue", "wed", "thu", "fri")


def _gate(v: Visitor) -> Response | None:
    if v.user is None:
        query = v.request.url.path + (f"?{v.request.url.query}" if v.request.url.query else "")
        return redirect(v, f"/signin?{urlencode({'next': query})}")
    return None


def _error_text(v: Visitor, exc: ProblemError) -> str:
    key = f"errors.{exc.code}"
    reason = exc.extra.get("reason")
    if reason and v.t.has(f"auth.password_{reason}"):
        return v.t(f"auth.password_{reason}")
    return v.t(key) if v.t.has(key) else exc.detail


@router.get("/account", response_model=None)
async def profile(v: Visit, saved: str = "", reset: str = "", closed: str = "") -> Response:
    if gate := _gate(v):
        return gate
    memberships = await orgs.my_orgs(v.session, v.me.id)
    notice = None
    if saved:
        notice = v.t("account.saved")
    elif reset:
        notice = v.t("account.password_reset_done")
    elif closed:
        notice = v.t("org.closed_notice")
    return render(
        v,
        "account/profile.html",
        section="profile",
        memberships=memberships,
        notice=notice,
    )


@router.post("/account", response_model=None)
async def save_profile(
    v: Visit,
    name: Text,
    csrf: Text,
    locale: OptText = "en",
    timezone: OptText = "Asia/Tehran",
    phone: OptText = "",
) -> Response:
    check_csrf(v, csrf)
    if gate := _gate(v):
        return gate
    try:
        await accounts.update_profile(
            v.session, v.me, name=name, locale=locale, timezone=timezone, phone=phone
        )
    except ProblemError as exc:
        memberships = await orgs.my_orgs(v.session, v.me.id)
        return render(
            v,
            "account/profile.html",
            status=exc.status,
            section="profile",
            memberships=memberships,
            error=_error_text(v, exc),
        )
    response = redirect(v, f"/account?saved=1&lang={v.me.locale}")
    return response


async def _security_page(
    v: Visitor, *, notice: str | None = None, error: str | None = None, status: int = 200
) -> Response:
    now = datetime.now(UTC)
    sessions = (
        await v.session.scalars(
            select(BrowserSession)
            .where(
                BrowserSession.user_id == v.me.id,
                BrowserSession.revoked_at.is_(None),
                BrowserSession.expires_at > now,
            )
            .order_by(BrowserSession.last_seen_at.desc())
        )
    ).all()
    return render(
        v,
        "account/security.html",
        status=status,
        section="security",
        sessions=sessions,
        current=v.current.id if v.browser else None,
        phone_pending=(v.me.profile or {}).get("pending_phone"),
        linked=await federation.linked(v.session, v.me.id),
        providers={key: p.label for key, p in federation.enabled(v.rt.settings).items()},
        notice=notice,
        error=error,
    )


@router.get("/account/security", response_model=None)
async def security(v: Visit, done: str = "", phone: str = "") -> Response:
    if gate := _gate(v):
        return gate
    notice = None
    if done:
        notice = v.t("account.password_changed")
    elif phone:
        notice = v.t("account.phone_saved")
    return await _security_page(v, notice=notice)


@router.post("/account/phone", response_model=None)
async def add_phone(v: Visit, phone: Text, csrf: Text) -> Response:
    check_csrf(v, csrf)
    if gate := _gate(v):
        return gate
    try:
        await accounts.phone_start(v.session, v.rt, v.me, phone=phone, locale=v.t.locale)
    except ProblemError as exc:
        await v.rollback()
        return await _security_page(v, error=_error_text(v, exc), status=exc.status)
    return redirect(v, "/account/security")


@router.post("/account/phone/verify", response_model=None)
async def verify_phone(v: Visit, code: Text, csrf: Text) -> Response:
    check_csrf(v, csrf)
    if gate := _gate(v):
        return gate
    try:
        await accounts.phone_finish(v.session, v.me, code=code)
    except ProblemError as exc:
        if exc.code == "code_invalid":
            await v.session.commit()
        else:
            await v.rollback()
        return await _security_page(v, error=_error_text(v, exc), status=exc.status)
    return redirect(v, "/account/security?phone=1")


@router.post("/account/password", response_model=None)
async def password(
    v: Visit, new_password: Text, csrf: Text, current_password: OptText = ""
) -> Response:
    check_csrf(v, csrf)
    if gate := _gate(v):
        return gate
    try:
        await accounts.change_password(
            v.session, v.me, current=current_password, new=new_password, keep_session=v.current.id
        )
    except ProblemError as exc:
        await v.rollback()
        return await _security_page(v, error=_error_text(v, exc), status=exc.status)
    return redirect(v, "/account/security?done=1")


@router.post("/account/linked/{identity_id}/unlink", response_model=None)
async def unlink(identity_id: str, v: Visit, csrf: Text) -> Response:
    check_csrf(v, csrf)
    if gate := _gate(v):
        return gate
    await federation.unlink(v.session, v.me, identity_id)
    return redirect(v, "/account/security")


@router.post("/account/sessions/{session_id}/revoke", response_model=None)
async def revoke_session(session_id: str, v: Visit, csrf: Text) -> Response:
    check_csrf(v, csrf)
    if gate := _gate(v):
        return gate
    await accounts.revoke_session(v.session, session_id, user_id=v.me.id)
    return redirect(v, "/account/security")


@router.post("/account/sessions/revoke-others", response_model=None)
async def revoke_others(v: Visit, csrf: Text) -> Response:
    check_csrf(v, csrf)
    if gate := _gate(v):
        return gate
    await accounts.revoke_all_sessions(v.session, v.me.id, except_id=v.current.id)
    return redirect(v, "/account/security")


def inbox_filters(params: dict[str, str]) -> dict[str, str]:
    choices = {"period": ("1", "7", "30", "90"), "kind": EMAIL_KINDS, "copy": ("inbox", "queued")}
    filters = {name: params[name] for name in choices if params.get(name)}
    if any(value not in choices[key] for key, value in filters.items()):
        raise invalid("Invalid inbox filter")
    return filters


@router.get("/account/notifications", response_model=None)
async def notifications(
    v: Visit, saved: str = "", unread: bool = False, page: int = 1, problem: str = ""
) -> Response:
    if gate := _gate(v):
        return gate
    return await _notices_page(v, saved=saved, unread=unread, page=page, problem=problem)


async def _notices_page(
    v: Visitor,
    *,
    saved: str = "",
    unread: bool = False,
    page: int = 1,
    problem: str = "",
    error: str | None = None,
    status: int = 200,
    link: dict[str, str] | None = None,
    draft: dict[str, Any] | None = None,
) -> Response:
    pref = await v.session.get(NotificationPreference, v.me.id)
    prefs = notices.view(pref)
    if draft is not None:
        prefs = {**draft, "chats": {**prefs["chats"], **draft["chats"]}}
    # Native time inputs need ASCII digits, including on records saved before normalization.
    prefs["digest_at"] = to_ascii_digits(prefs["digest_at"])
    for side in ("from", "to"):
        prefs["quiet_hours"][side] = to_ascii_digits(prefs["quiet_hours"][side])
    if not error and problem in NOTICE_PROBLEMS:
        message = NOTICE_PROBLEMS[problem]
        error = message if v.t.locale == "en" else FA[message]
    enabled = set(pref.email_kinds) if pref else set(DEFAULT_EMAIL_KINDS)
    page = min(max(page, 1), 10000)
    limit = 10
    mine = (Notification.user_id == v.me.id) & Notification.superseded_at.is_(None)
    unseen = Notification.read_at.is_(None)
    unread_count = await v.session.scalar(select(func.count(Notification.id)).where(mine, unseen))
    query = select(Notification).where(mine)
    if unread:
        query = query.where(unseen)
    applied = inbox_filters(dict(v.request.query_params))
    if kind := applied.get("kind"):
        query = query.where(Notification.kind == kind)
    if period := applied.get("period"):
        query = query.where(
            Notification.created_at >= datetime.now(UTC) - timedelta(days=int(period))
        )
    if copy := applied.get("copy"):
        query = query.where(
            Notification.emailed_at.is_not(None)
            if copy == "queued"
            else Notification.emailed_at.is_(None)
        )
    matches = await v.session.scalar(query.with_only_columns(func.count(Notification.id)))
    inbox = await v.session.scalars(
        query.order_by(Notification.created_at.desc(), Notification.id.desc())
        .offset((page - 1) * limit)
        .limit(limit + 1)
    )
    items = inbox.all()
    said = {"1": v.t("account.saved")} | CHAT_NOTICES[v.t.locale == "fa"]
    return render(
        v,
        "account/notifications.html",
        status=status,
        chats=await person_chats.states(v.session, v.rt, v.me.id),
        link=link,
        texts=v.rt.settings.notice_sms_per_day
        if v.me.phone_verified_at and v.rt.sms is not None
        else 0,
        opens={n.id for n in items[:limit] if await person_chats.notice_target(v.rt, n)},
        section="notifications",
        kinds=EMAIL_KINDS,
        enabled=enabled,
        prefs=prefs,
        channels=notices.CHANNELS,
        inbox=items[:limit],
        thread_history=await notification_threads.prior(v.session, items[:limit]),
        applied=applied,
        applied_q=urlencode(applied),
        matches=matches or 0,
        unread_page=[row.id for row in items[:limit] if row.read_at is None],
        more=len(items) > limit,
        inbox_page=page,
        unread_only=unread,
        unread_count=unread_count or 0,
        notice=said.get(saved),
        error=error,
        settings_issue=problem if draft is not None else "",
    )


@router.get("/account/notifications/{note_id}/open", response_model=None)
async def open_notification(note_id: str, v: Visit) -> Response:
    """Where a message in a chat leads: after sign-in, on to what the notice is about."""
    if gate := _gate(v):
        return gate
    note = await v.session.get(Notification, note_id)
    if note is None or note.user_id != v.me.id:
        raise not_found("notification")
    if note.superseded_at:
        return redirect(v, "/account/notifications")
    await comms.mark_read(v.session, user_id=v.me.id, ids=[note.id])
    response = redirect(v, await person_chats.notice_target(v.rt, note) or "/account/notifications")
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@router.post("/account/chats/{provider}/{what}", response_model=None)
async def change_chat(provider: str, what: str, v: Visit, csrf: Text) -> Response:
    check_csrf(v, csrf)
    if gate := _gate(v):
        return gate
    if provider not in person_chats.CHATS or what not in ("link", "unlink", "test"):
        raise not_found("chat")
    if what == "unlink":
        await person_chats.unlink(v.session, user_id=v.me.id, provider=provider)
        return redirect(v, "/account/notifications?saved=unlinked#chats")
    link = None
    allowed, _ = await v.rt.limiter.hit(f"chat:{v.me.id}", limit=6, window_seconds=60)
    if not allowed:
        slow = ProblemError(429, "rate_limited", "too many tries; wait a moment")
        return await _notices_page(v, error=explain(v.t, slow), status=429)
    try:
        if what == "link":
            link = await person_chats.start_link(
                v.session, v.rt, user_id=v.me.id, provider=provider
            )
        else:
            await person_chats.test(v.session, v.rt, user=v.me, provider=provider)
    except ProblemError as exc:
        return await _notices_page(v, error=explain(v.t, exc), status=exc.status)
    if link:
        return await _notices_page(v, link=link)
    return redirect(v, "/account/notifications?saved=sent#chats")


@router.post("/account/notifications/read", response_model=None)
async def read_notifications(
    v: Visit, csrf: Text, target: Text, unread: OptText = "", page: Annotated[int, Form()] = 1
) -> Response:
    check_csrf(v, csrf)
    if gate := _gate(v):
        return gate
    applied = inbox_filters(dict(v.request.query_params))
    if target == "page":
        selected = (await v.request.form()).getlist("selected")
        marked = [value for value in selected if isinstance(value, str) and is_id(value, "ntf")]
        if not marked or len(marked) > 10 or len(marked) != len(selected):
            raise invalid("Choose one page of notifications")
        await comms.mark_read(v.session, user_id=v.me.id, ids=marked)
    if target == "all":
        await comms.mark_read(v.session, user_id=v.me.id, ids=None)
        return redirect(v, "/account/notifications")
    if is_id(target, "ntf"):
        await comms.mark_read(v.session, user_id=v.me.id, ids=[target])
    if applied:
        applied.update(
            unread="1" if unread == "1" else "0",
            page=str(1 if unread == "1" else min(max(page, 1), 10000)),
        )
        return redirect(v, "/account/notifications?" + urlencode(applied))
    if unread == "1":
        return redirect(v, "/account/notifications?unread=1")
    return redirect(v, f"/account/notifications?page={min(max(page, 1), 10000)}")


@router.post("/account/notifications", response_model=None)
async def save_notifications(v: Visit) -> Response:
    form = await v.request.form()
    check_csrf(v, str(form.get("csrf") or ""))
    if gate := _gate(v):
        return gate
    if any(key.startswith("mode_") for key in form):
        raw: dict[str, Any] = {
            "modes": {k: str(form.get(f"mode_{k}") or "inbox") for k in EMAIL_KINDS},
            "chats": {
                str(c): [str(k) for k in form.getlist(f"chat_{c}")] for c in form.getlist("chats")
            },
            "digest": str(form.get("digest") or "off"),
            "digest_at": str(form.get("digest_at") or ""),
            "quiet_hours": {
                "from": str(form.get("quiet_from") or ""),
                "to": str(form.get("quiet_to") or ""),
                "channels": [str(c) for c in form.getlist("quiet_channel")],
                "always": [str(k) for k in form.getlist("quiet_always")],
            },
        }
    else:
        before = notices.view(await v.session.get(NotificationPreference, v.me.id))
        raw = {
            **before,
            "modes": {
                k: ("digest" if before["modes"][k] == "digest" else "now")
                if form.get(f"kind_{k}") == "on"
                else "inbox"
                for k in EMAIL_KINDS
            },
        }
    # An empty clock in the editor is a request for correction, not the API's
    # default 08:00. With summaries off there is no scheduled time to require.
    if raw["digest"] != "off" and not schedule.CLOCK.fullmatch(to_ascii_digits(raw["digest_at"])):
        return await _notices_page(
            v,
            draft=raw,
            problem="digest_at",
            error="برای خلاصهٔ ایمیلی یک ساعت انتخاب کنید."
            if v.t.locale == "fa"
            else "Choose a time for the email summary.",
            status=422,
        )
    try:
        await notices.save(v.session, v.me, raw)
    except ProblemError as exc:
        await v.rollback()
        field = str(exc.extra.get("field") or "modes")
        return await _notices_page(
            v, draft=raw, problem=field, error=explain(v.t, exc), status=exc.status
        )
    return redirect(v, "/account/notifications?saved=1#email-settings")


@router.get("/account/calendar", response_model=None)
async def calendar_page(v: Visit, feed: str = "", saved: str = "") -> Response:
    if gate := _gate(v):
        return gate
    row = await calendar.availability_of(v.session, v.me)
    feed_url = f"{v.rt.settings.public_url.rstrip('/')}/calendar/feeds/{feed}.ics" if feed else None
    return render(
        v,
        "account/calendar.html",
        section="calendar",
        availability=row,
        weekdays=WEEKDAY_ORDER,
        feed_url=feed_url,
        has_feed=row.feed_token_hash is not None,
        notice=v.t("account.saved") if saved else None,
    )


@router.post("/account/calendar", response_model=None)
async def save_calendar(v: Visit) -> Response:
    form = await v.request.form()
    check_csrf(v, str(form.get("csrf") or ""))
    if gate := _gate(v):
        return gate
    weekly: dict[str, list[list[str]]] = {}
    for day in WEEKDAY_ORDER:
        if form.get(f"{day}_on") == "on":
            weekly[day] = [
                [str(form.get(f"{day}_from") or "09:00"), str(form.get(f"{day}_to") or "17:00")]
            ]
        else:
            weekly[day] = []
    row = await calendar.availability_of(v.session, v.me)
    try:
        await calendar.set_availability(
            v.session,
            v.me,
            weekly=weekly,
            time_off=row.time_off,
            timezone=str(form.get("timezone") or v.me.timezone),
        )
    except ProblemError as exc:
        return render(
            v,
            "account/calendar.html",
            status=exc.status,
            section="calendar",
            availability=row,
            weekdays=WEEKDAY_ORDER,
            feed_url=None,
            has_feed=row.feed_token_hash is not None,
            error=_error_text(v, exc),
        )
    return redirect(v, "/account/calendar?saved=1")


@router.post("/account/calendar/time-off", response_model=None)
async def add_time_off(
    v: Visit, start: Text, end: Text, csrf: Text, note: OptText = ""
) -> Response:
    check_csrf(v, csrf)
    if gate := _gate(v):
        return gate
    row = await calendar.availability_of(v.session, v.me)
    tz = v.me.timezone
    try:
        await calendar.set_availability(
            v.session,
            v.me,
            weekly=row.weekly,
            timezone=row.timezone,
            time_off=[
                *row.time_off,
                {
                    "start": f"{start}:00{_offset(tz)}",
                    "end": f"{end}:00{_offset(tz)}",
                    "note": note,
                },
            ],
        )
    except ProblemError as exc:
        return render(
            v,
            "account/calendar.html",
            status=exc.status,
            section="calendar",
            availability=row,
            weekdays=WEEKDAY_ORDER,
            feed_url=None,
            has_feed=row.feed_token_hash is not None,
            error=_error_text(v, exc),
        )
    return redirect(v, "/account/calendar?saved=1")


def _offset(tz: str) -> str:
    offset = datetime.now(ZoneInfo(tz)).strftime("%z")
    return f"{offset[:3]}:{offset[3:]}"


@router.post("/account/calendar/time-off/{index}/delete", response_model=None)
async def delete_time_off(index: int, v: Visit, csrf: Text) -> Response:
    check_csrf(v, csrf)
    if gate := _gate(v):
        return gate
    row = await calendar.availability_of(v.session, v.me)
    row.time_off = [b for i, b in enumerate(row.time_off) if i != index]
    return redirect(v, "/account/calendar")


@router.post("/account/calendar/feed", response_model=None)
async def rotate_feed(v: Visit, csrf: Text) -> Response:
    check_csrf(v, csrf)
    if gate := _gate(v):
        return gate
    token = await calendar.rotate_feed(v.session, v.me)
    return redirect(v, f"/account/calendar?feed={token}")


@router.get("/account/apps", response_model=None)
async def apps(v: Visit) -> Response:
    if gate := _gate(v):
        return gate
    rows = (
        await v.session.execute(
            select(OAuthConsent, OAuthClient)
            .join(OAuthClient, OAuthClient.id == OAuthConsent.client_id)
            .where(OAuthConsent.user_id == v.me.id)
            .order_by(OAuthConsent.granted_at.desc())
        )
    ).all()
    catalog = await oauth.known_scopes(v.session)
    return render(v, "account/apps.html", section="apps", grants=rows, catalog=catalog)


@router.post("/account/apps/{client_id}/revoke", response_model=None)
async def revoke_app(client_id: str, v: Visit, csrf: Text) -> Response:
    check_csrf(v, csrf)
    if gate := _gate(v):
        return gate
    await oauth.revoke_consent(v.session, v.me, client_id)
    return redirect(v, "/account/apps")


async def _privacy(
    v: Visitor, *, status: int = 200, error: str | None = None, notice: str | None = None
) -> Response:
    rows = (
        await v.session.scalars(
            select(DsrRequest)
            .where(DsrRequest.user_id == v.me.id)
            .order_by(DsrRequest.created_at.desc())
        )
    ).all()
    exports = {
        r.id: files.signed_url(v.rt, r.export_file_id, 600, download=True)
        for r in rows
        if r.export_file_id
    }
    return render(
        v,
        "account/privacy.html",
        status=status,
        section="privacy",
        requests=rows,
        exports=exports,
        scheduled=next((r for r in rows if r.status == "scheduled"), None),
        error=error,
        notice=notice,
    )


@router.get("/account/privacy", response_model=None)
async def privacy(v: Visit, requested: str = "", cancelled: str = "") -> Response:
    if gate := _gate(v):
        return gate
    notice = None
    if requested:
        notice = v.t("privacy.delete_scheduled" if requested == "delete" else "privacy.requested")
    elif cancelled:
        notice = v.t("privacy.cancelled")
    return await _privacy(v, notice=notice)


@router.post("/account/privacy", response_model=None)
async def request_privacy(v: Visit, kind: Text, csrf: Text, confirm: OptText = "") -> Response:
    check_csrf(v, csrf)
    if gate := _gate(v):
        return gate
    if kind == "delete" and confirm != v.me.email:
        return await _privacy(v, status=422, error=v.t("privacy.confirm_mismatch"))
    try:
        await consent.request_dsr(v.session, v.rt, kind=kind, user=v.me)
    except ProblemError as exc:
        if exc.code != "sole_owner":
            raise
        names = ", ".join(str(o["name"]) for o in exc.extra.get("orgs", []))
        return await _privacy(v, status=409, error=v.t("privacy.sole_owner", orgs=names))
    return redirect(v, f"/account/privacy?requested={'delete' if kind == 'delete' else '1'}")


@router.post("/account/privacy/{dsr_id}/cancel", response_model=None)
async def cancel_privacy(dsr_id: str, v: Visit, csrf: Text) -> Response:
    check_csrf(v, csrf)
    if gate := _gate(v):
        return gate
    await consent.cancel_dsr(v.session, user=v.me, dsr_id=dsr_id)
    return redirect(v, "/account/privacy?cancelled=1")


@router.get("/account/applications", response_model=None)
async def my_applications(v: Visit, withdrawn: str = "", invalid_phone: str = "") -> Response:
    if gate := _gate(v):
        return gate
    rows = (
        await v.session.execute(
            select(MarketApplication, MarketJob, Org)
            .join(MarketJob, MarketJob.id == MarketApplication.job_id)
            .join(Org, Org.id == MarketApplication.org_id)
            .where(MarketApplication.user_id == v.me.id)
            .order_by(MarketApplication.created_at.desc())
        )
    ).all()
    invitations = await candidate_steps.grouped(v.session, [app.id for app, _, _ in rows])
    available = await candidate_steps.origins(v.session, v.rt.settings)
    for entries in invitations.values():
        for entry in entries:
            if entry.product in available:
                v.allow_form_target(available[entry.product])
    return render(
        v,
        "account/applications.html",
        invitations=invitations,
        invite_origins=available,
        section="applications",
        invalid_phone=invalid_phone,
        onboarding=set(
            await v.session.scalars(
                select(OrgProduct.org_id).where(
                    OrgProduct.product == "pazira",
                    OrgProduct.org_id.in_([org.id for _, _, org in rows]),
                )
            )
        ),
        rows=rows,
        steps=marketplace.STATUS_ORDER[:6],
        notice=v.t("market.withdrawn") if withdrawn else None,
    )


@router.post("/account/applications/{application_id}/invitations/{step}", response_model=None)
async def answer_invitation(
    application_id: str, step: str, v: Visit, csrf: Text, action: Text
) -> Response:
    check_csrf(v, csrf)
    destination = await candidate_steps.respond(
        v.session,
        v.rt.settings,
        actor=v.me.id,
        application=application_id,
        step=step,
        action=action,
    )
    response = redirect(v, destination or f"/account/applications#next-{step}")
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    return response


@router.post("/account/applications/{application_id}/withdraw", response_model=None)
async def withdraw(application_id: str, v: Visit, csrf: Text) -> Response:
    check_csrf(v, csrf)
    if gate := _gate(v):
        return gate
    application = await v.session.get(MarketApplication, application_id)
    if application is None:
        return redirect(v, "/account/applications")
    await marketplace.withdraw(v.session, application=application, user=v.me)
    return redirect(v, "/account/applications?withdrawn=1")


@router.get("/account/resume", response_model=None)
async def resume_page(v: Visit, saved: str = "") -> Response:
    if gate := _gate(v):
        return gate
    current = (
        await v.session.get(StoredFile, v.me.default_resume_file_id)
        if v.me.default_resume_file_id
        else None
    )
    return render(
        v,
        "account/resume.html",
        section="resume",
        current=current,
        notice=v.t("account.saved") if saved else None,
    )


@router.post("/account/resume", response_model=None)
async def upload_resume(v: Visit, csrf: Text, resume: Annotated[UploadFile, File()]) -> Response:
    check_csrf(v, csrf)
    if gate := _gate(v):
        return gate
    data = await resume.read(v.rt.settings.max_upload_bytes + 1)
    try:
        stored = await save_upload(
            v, data, resume.filename or "resume", resume.content_type or "application/octet-stream"
        )
    except ProblemError as exc:
        current = (
            await v.session.get(StoredFile, v.me.default_resume_file_id)
            if v.me.default_resume_file_id
            else None
        )
        return render(
            v,
            "account/resume.html",
            status=exc.status,
            section="resume",
            current=current,
            error=_error_text(v, exc),
        )
    v.me.default_resume_file_id = stored.id
    return redirect(v, "/account/resume?saved=1")


async def _offered_resume(v: Visitor, handoff_id: str) -> StoredFile:
    """A single Vitrin export already claimed by Jooya on this person's behalf.

    Vitrin's service owns exported files. Its handoff names the owner of the export.
    Never transfer ownership or expose the product's signed file address.
    """
    if not is_id(handoff_id, "hof"):
        raise not_found("hand-off")
    item = await v.session.get(Handoff, handoff_id, with_for_update=True)
    now = datetime.now(UTC)
    if (
        item is None
        or item.user_id != v.me.id
        or item.from_product != "vitrin"
        or item.to_product != "jooya"
        or item.purpose != "resume"
        or item.status != "claimed"
        or item.claimed_at is None
        or item.expires_at <= now
    ):
        raise not_found("hand-off")
    for client, scope, action in (
        ("vitrin-web", "vitrin.exports:write", item.created_at),
        ("jooya-web", "jooya.settings:read", item.claimed_at),
    ):
        access = await v.session.get(OAuthConsent, (v.me.id, client), with_for_update=True)
        if access is None or scope not in access.scopes or access.granted_at > action:
            raise not_found("hand-off")
    source = await v.session.get(StoredFile, item.file_id, with_for_update=True)
    if (
        source is None
        or source.product != "vitrin"
        or source.org_id is not None
        or source.owner_user_id not in (None, v.me.id)
        or source.uploaded_at is None
        or source.uploaded_at > item.created_at
        or source.deleted_at is not None
        or (source.retain_until is not None and source.retain_until <= now)
        or source.content_type not in ("application/pdf", files.DOCX)
        or source.purpose != ("resume_export" if source.content_type == files.DOCX else None)
        or not source.sha256
        or not 0 < source.size <= min(v.rt.settings.max_upload_bytes, 10 * 1024 * 1024)
        or files.scan_verdict(v.rt, source) != "clean"
    ):
        raise not_found("hand-off")
    other = await v.session.scalar(
        select(Handoff.id).where(Handoff.file_id == source.id, Handoff.user_id != v.me.id).limit(1)
    )
    if other:
        raise not_found("hand-off")
    return source


async def _review_bytes(v: Visitor, source: StoredFile) -> bytes:
    data = await files.read(v.rt, source)
    if (
        len(data) != source.size
        or hashlib.sha256(data).hexdigest() != source.sha256
        or files.sniff(data, source.content_type) != source.content_type
    ):
        raise not_found("file")
    return data


@router.get("/account/resume/import/{handoff_id}", response_model=None)
async def review_import(v: Visit, handoff_id: str, download: str = "") -> Response:
    if gate := _gate(v):
        return gate
    source = await _offered_resume(v, handoff_id)
    if download == "1":
        return Response(
            await _review_bytes(v, source),
            media_type=source.content_type,
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{quote(source.name, safe='')}",
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )
    current = v.me.default_resume_file_id
    response = render(
        v,
        "account/resume.html",
        section="resume",
        incoming=source,
        handoff_id=handoff_id,
        current=await v.session.get(StoredFile, current) if current else None,
    )
    response.headers["Cache-Control"] = "private, no-store"
    return response


@router.post("/account/resume/import/{handoff_id}", response_model=None)
async def adopt_import(
    v: Visit, handoff_id: str, csrf: Text, version: Text, previous: Text, confirm: OptText = ""
) -> Response:
    check_csrf(v, csrf)
    if gate := _gate(v):
        return gate
    if confirm != "yes":
        raise invalid("confirm the new default résumé")
    owner = await v.session.get_one(User, v.me.id, with_for_update=True, populate_existing=True)
    source = await _offered_resume(v, handoff_id)
    if version != source.sha256 or previous != (owner.default_resume_file_id or "none"):
        raise ProblemError(409, "resume_changed", "review the résumé again")
    data = await _review_bytes(v, source)
    stored = await save_upload(v, data, source.name, source.content_type)
    if stored.sha256 != source.sha256 or files.scan_verdict(v.rt, stored) != "clean":
        raise ProblemError(409, "resume_changed", "the new copy is not ready")
    owner.default_resume_file_id = stored.id
    return redirect(v, "/account/resume?saved=1")


async def save_upload(v: Visitor, data: bytes, name: str, content_type: str) -> StoredFile:
    if len(data) > v.rt.settings.max_upload_bytes:
        raise ProblemError(413, "too_large", "the file is too large")
    sniffed = files.sniff(data, content_type) or content_type
    stored, _ = await files.create_upload(
        v.session,
        v.rt,
        org_id=None,
        product="core",
        name=name,
        content_type=sniffed,
        size=max(len(data), 1),
        owner_user_id=v.me.id,
    )
    return await files.receive_content(v.session, v.rt, stored, data)
