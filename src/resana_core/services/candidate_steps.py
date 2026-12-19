"""Recruiter-to-applicant delivery of existing product invitations."""

import re
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, Select, and_, case, delete, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from resana_core import audit, crypto
from resana_core.errors import conflict, forbidden, invalid, not_found
from resana_core.i18n import Translator
from resana_core.kit.csp import form_source
from resana_core.kit.ids import new_id
from resana_core.kit.text import normalize_email
from resana_core.models import (
    Grant,
    MarketApplication,
    MarketJob,
    Message,
    Notification,
    NotificationPreference,
    Org,
    OrgProduct,
    Product,
    User,
)
from resana_core.models.marketplace import CandidateStep
from resana_core.services import comms, notify, orgs
from resana_core.settings import Settings
from resana_core.templating import EmailContent, render_email

ACTIVE = ("in_review", "interview", "offer")
LINKS = {
    "vaght": r"l/[a-zA-Z0-9]{32}",
    "sohbat": r"r/iv_[a-zA-Z0-9_-]{16}",
    "tavan": r"t/[a-zA-Z0-9]{32}",
    "tik": r"c/[a-zA-Z0-9_-]{43}",
}


async def origins(session: AsyncSession, settings: Settings) -> dict[str, str]:
    configured = {
        "vaght": await session.scalar(select(Product.app_url).where(Product.id == "vaght")) or "",
        "sohbat": settings.sohbat_room_url,
        "tavan": settings.tavan_player_url,
        "tik": settings.tik_portal_url,
    }
    result = {}
    for key, base in configured.items():
        origin = base.rstrip("/")
        if origin.startswith("https://") and form_source(origin) == origin:
            result[key] = origin
    return result


def matches(product: str, target: str, enabled: dict[str, str]) -> bool:
    base = enabled.get(product)
    return bool(
        base
        and product in LINKS
        and re.fullmatch(re.escape(base) + r"/(?:(?:fa|en)/)?" + LINKS[product], target)
    )


def authorized() -> Select[MarketApplication]:
    return (
        select(MarketApplication)
        .join(Grant, Grant.id == MarketApplication.grant_id)
        .join(MarketJob, MarketJob.id == MarketApplication.job_id)
        .join(Org, Org.id == MarketApplication.org_id)
        .where(
            MarketApplication.status.in_(ACTIVE),
            Grant.user_id == MarketApplication.user_id,
            Grant.org_id == MarketApplication.org_id,
            Grant.product == "core",
            Grant.purpose == "application",
            Grant.resource == MarketApplication.job_id,
            Grant.revoked_at.is_(None),
            MarketJob.product == "core",
            MarketJob.org_id == Org.id,
            Org.deleted_at.is_(None),
            Org.verified_at.is_not(None),
        )
    )


async def grouped(session: AsyncSession, ids: list[str]) -> dict[str, list[CandidateStep]]:
    if not ids:
        return {}
    allowed = (
        authorized().where(MarketApplication.id.in_(ids)).with_only_columns(MarketApplication.id)
    )
    steps = await session.scalars(
        select(CandidateStep)
        .where(
            CandidateStep.application_id.in_(allowed),
            CandidateStep.expires_at > datetime.now(UTC),
        )
        .order_by(CandidateStep.expires_at)
    )
    result: dict[str, list[CandidateStep]] = {}
    for item in steps:
        result.setdefault(item.application_id, []).append(item)
    return result


async def record(session: AsyncSession, item: CandidateStep, actor: str, action: str) -> None:
    await audit.record(
        session,
        org_id=item.org_id,
        product="core",
        actor={"type": "user", "id": actor},
        subject=item.id,
        action=f"application.invitation.{action}",
        meta={"product": item.product},
    )


NOTICE_KIND = "candidate_step"
APPLICATIONS = "/account/applications"


def _notice_id(step_id: str) -> str:
    # Keep the step's unique suffix in the notification namespace for replay and withdrawal.
    return "ntf_" + step_id.removeprefix("step_")


async def _notify_step(
    session: AsyncSession, settings: Settings, step: CandidateStep, user_id: str
) -> None:
    """A private account notice. Never put the invitation, employer or job in a message."""
    user = await session.get(User, user_id)
    if not user or user.disabled_at is not None or user.erased_at is not None:
        return
    now = datetime.now(UTC)
    if step.expires_at <= now:
        return
    t = Translator(user.locale)
    if t.locale == "fa":
        title = "قدم بعدی درخواستتان آماده است"
        body = "وارد رسانا شوید و «درخواست‌های من» را باز کنید."
        brand = settings.brand_name_fa
    else:
        title = "A new step is ready for your application"
        body = "Sign in to Resana and open your applications to review the next step."
        brand = settings.brand_name_en
    notice_id = await session.scalar(
        insert(Notification)
        .values(
            id=_notice_id(step.id),
            user_id=user.id,
            product="core",
            kind=NOTICE_KIND,
            title=title,
            body=body,
            link=APPLICATIONS,
            created_at=now,
        )
        .on_conflict_do_nothing(index_elements=[Notification.id])
        .returning(Notification.id)
    )
    if not notice_id:
        return
    await session.execute(
        text("SELECT pg_notify('platform_notifications', :ids)"), {"ids": user.id}
    )
    pref = await session.get(NotificationPreference, user.id)
    kinds = pref.email_kinds if pref else comms.DEFAULT_EMAIL_KINDS
    address = normalize_email(user.email)
    if NOTICE_KIND not in kinds or not address or user.email_verified_at is None:
        return
    window = settings.quiet_hours
    if pref and pref.quiet_hours.get("start") and pref.quiet_hours.get("end"):
        window = f"{pref.quiet_hours['start']}-{pref.quiet_hours['end']}"
    later = notify.quiet_until(now, window, user.timezone or settings.time_zone) if window else None
    if later and later >= step.expires_at:
        return
    plain, html = render_email(
        EmailContent(
            subject=title,
            heading=title,
            paragraphs=[body],
            button=(t("email.notification.open"), settings.public_url.rstrip("/") + APPLICATIONS),
            footnote=t("email.notification.footnote"),
        ),
        t,
        brand=brand,
    )
    await comms.enqueue(
        session,
        product="core",
        channel="email",
        to=address,
        subject=title,
        body=plain,
        html=html,
        locale=t.locale,
        kind=NOTICE_KIND,
        idempotency_key=f"core:candidate-step:{step.id}",
        notification_id=notice_id,
        recipient_ref=f"user:{user.id}",
        retain_recipient=False,
        not_before=later,
    )
    await session.execute(
        update(Notification).where(Notification.id == notice_id).values(emailed_at=now)
    )


async def _withdraw_step(session: AsyncSession, step: CandidateStep) -> None:
    notice_id = _notice_id(step.id)
    await session.execute(
        update(Message)
        .where(
            Message.notification_id == notice_id,
            Message.product == "core",
            Message.kind == NOTICE_KIND,
            Message.status.in_(("queued", "retrying")),
        )
        .values(status="suppressed", next_attempt_at=None, recipient=None, error="step withdrawn")
    )
    await session.execute(
        delete(Notification).where(Notification.id == notice_id, Notification.kind == NOTICE_KIND)
    )
    await session.delete(step)


async def share(
    session: AsyncSession,
    settings: Settings,
    *,
    org: str,
    application: str,
    actor: str,
    product: str,
    link: str,
    days: int,
    remove: str,
) -> str:
    app = await session.scalar(
        authorized()
        .where(MarketApplication.org_id == org, MarketApplication.id == application)
        .with_for_update(of=[MarketApplication, Grant])
    )
    if app is None:
        raise not_found("application")
    if product not in LINKS or not await session.get(
        OrgProduct, (org, product), with_for_update=True
    ):
        raise not_found("product")
    old = await session.scalar(
        select(CandidateStep)
        .where(CandidateStep.application_id == app.id, CandidateStep.product == product)
        .with_for_update()
    )
    if remove:
        if old is None or old.id != remove:
            raise not_found("invitation")
        await record(session, old, actor, "removed")
        await _withdraw_step(session, old)
        return app.job_id
    if not matches(product, link, await origins(session, settings)) or days not in {1, 3, 7, 14}:
        raise invalid("Use the candidate invitation from the selected product")
    now = datetime.now(UTC)
    if old:
        if old.expires_at > now:
            raise conflict("Remove the previous invitation before replacing it")
        await _withdraw_step(session, old)
        await session.flush()
    key = new_id("step")
    item = CandidateStep(
        id=key,
        application_id=app.id,
        org_id=org,
        product=product,
        sealed_url=crypto.seal(link, purpose="candidate-step", context=key),
        expires_at=now + timedelta(days=days),
    )
    session.add(item)
    await record(session, item, actor, "shared")
    await _notify_step(session, settings, item, app.user_id)
    return app.job_id


async def respond(
    session: AsyncSession,
    settings: Settings,
    *,
    actor: str,
    application: str,
    step: str,
    action: str,
) -> str | None:
    app = await session.scalar(
        authorized()
        .where(MarketApplication.user_id == actor, MarketApplication.id == application)
        .with_for_update(of=[MarketApplication, Grant])
    )
    if app is None:
        raise not_found("invitation")
    item = await session.scalar(
        select(CandidateStep)
        .where(
            CandidateStep.id == step,
            CandidateStep.application_id == app.id,
            CandidateStep.org_id == app.org_id,
        )
        .with_for_update()
    )
    now = datetime.now(UTC)
    if not item or item.expires_at <= now:
        raise not_found("invitation")
    if action == "open":
        link = crypto.unseal(item.sealed_url, purpose="candidate-step", context=item.id)
        if not matches(item.product, link, await origins(session, settings)):
            raise not_found("destination")
        if not item.opened_at:
            item.opened_at = now
            await record(session, item, actor, "opened")
        return link
    if action not in ("help", "done", "decline"):
        raise invalid("Unknown invitation reply")
    if action != item.reply:
        item.reply = action
        item.replied_at = now
        item.reviewed_at = None
        item.due_at = None
        item.revision += 1
        await record(session, item, actor, action)
    return None


def open_queue(org_id: str) -> Select[CandidateStep]:
    eligible = (
        authorized()
        .where(MarketApplication.org_id == org_id)
        .with_only_columns(MarketApplication.id)
    )
    return select(CandidateStep).where(
        CandidateStep.org_id == org_id, CandidateStep.application_id.in_(eligible)
    )


def responsible(now: datetime) -> ColumnElement[str | None]:
    """A substitute owns the open item only within the coverage period."""
    return case(
        (
            and_(
                CandidateStep.reviewed_at.is_(None),
                CandidateStep.cover_until > now,
                CandidateStep.cover_user_id.is_not(None),
            ),
            CandidateStep.cover_user_id,
        ),
        else_=CandidateStep.assignee,
    )


def covered(step: CandidateStep, now: datetime) -> bool:
    return bool(
        not step.reviewed_at and step.cover_user_id and step.cover_until and step.cover_until > now
    )


def _clear_cover(step: CandidateStep) -> None:
    step.cover_user_id = None
    step.cover_until = None


async def cover(
    session: AsyncSession,
    org_id: str,
    actor: str,
    substitute: str,
    days: int,
    selected: dict[str, int],
) -> None:
    """A batch either moves in full or leaves every assignment unchanged."""
    if not 1 <= len(selected) <= 25 or not 1 <= days <= 30:
        raise invalid("Select 1–25 follow-ups and a duration of 1–30 days")
    # Follow the team removal lock order. No one can leave between validation and assignment.
    await orgs.lock_team(session, org_id)
    roles = (*orgs.MANAGERS, "recruiter")
    role = await orgs.require_role(session, org_id, actor, roles)
    await orgs.require_role(session, org_id, substitute, roles)
    active = await session.scalar(
        select(User.id).where(User.id == substitute, User.disabled_at.is_(None))
    )
    if not active:
        raise not_found("recruiter")
    tasks = (
        await session.scalars(
            open_queue(org_id)
            .where(CandidateStep.id.in_(list(selected)))
            .order_by(CandidateStep.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).all()
    now = datetime.now(UTC)
    if len(tasks) != len(selected) or any(
        task.revision != selected[task.id]
        or task.reviewed_at
        or not task.assignee
        or covered(task, now)
        for task in tasks
    ):
        raise conflict("The follow-up list changed. Check the current assignments.")
    if role not in orgs.MANAGERS and any(task.assignee != actor for task in tasks):
        raise forbidden()
    if any(task.assignee == substitute for task in tasks):
        raise invalid("Choose a colleague other than the current owner")
    until = now + timedelta(days=days)
    for task in tasks:
        task.cover_user_id = substitute
        task.cover_until = until
        task.revision += 1
        await audit.record(
            session,
            org_id=org_id,
            product="core",
            actor={"type": "user", "id": actor},
            subject=task.id,
            action="application.invitation.cover",
            meta={"owner": task.assignee, "substitute": substitute, "until": until.isoformat()},
        )


def due_now(now: datetime) -> ColumnElement[bool]:
    return or_(
        CandidateStep.due_at <= now,
        CandidateStep.expires_at <= now + timedelta(hours=24),
        and_(CandidateStep.reply.is_not(None), CandidateStep.due_at.is_(None)),
    )


async def summary(session: AsyncSession, org_id: str) -> dict[str, int]:
    now = datetime.now(UTC)
    query = open_queue(org_id).where(CandidateStep.reviewed_at.is_(None))
    counts = (
        await session.execute(
            query.with_only_columns(
                func.count(CandidateStep.id),
                func.count().filter(CandidateStep.reply == "help"),
                func.count().filter(CandidateStep.expires_at <= now),
                func.count().filter(due_now(now)),
                func.count().filter(responsible(now).is_(None)),
            )
        )
    ).one()
    return dict(
        zip(
            ("followups", "help_requested", "expired_links", "due_reviews", "unassigned"),
            counts,
            strict=True,
        )
    )


QUEUE_FACETS = {
    "source": tuple(LINKS),
    "answer": ("pending", "opened", "help", "done", "decline"),
    "owner": ("mine", "free", "assigned"),
    "deadline": ("expired", "today", "later"),
    "stage": ACTIVE,
    "sort": ("expires", "recent"),
}


def review_filters(values: dict[str, str]) -> dict[str, str]:
    result = {}
    for key, choices in QUEUE_FACETS.items():
        value = values.get(key)
        if value:
            if value not in choices:
                raise invalid("Unsupported review filter", field=key)
            result[key] = value
    return result


async def queue(
    session: AsyncSession,
    org_id: str,
    actor: str,
    view: str,
    page: int,
    filters: dict[str, str] | None = None,
) -> dict[str, Any]:
    now = datetime.now(UTC)
    query = open_queue(org_id)
    urgent = due_now(now)
    if view == "reviewed":
        query = query.where(CandidateStep.reviewed_at.is_not(None))
    else:
        query = query.where(CandidateStep.reviewed_at.is_(None))
        if view == "mine":
            query = query.where(responsible(now) == actor)
        if view == "help":
            query = query.where(CandidateStep.reply == "help")
        if view == "due":
            query = query.where(urgent)
        if view == "free":
            query = query.where(responsible(now).is_(None))
    chosen = review_filters(filters or {})
    if source := chosen.get("source"):
        query = query.where(CandidateStep.product == source)
    if answer := chosen.get("answer"):
        if answer in ("pending", "opened"):
            query = query.where(
                CandidateStep.reply.is_(None),
                CandidateStep.opened_at.is_(None)
                if answer == "pending"
                else CandidateStep.opened_at.is_not(None),
            )
        else:
            query = query.where(CandidateStep.reply == answer)
    if owner := chosen.get("owner"):
        if owner == "mine":
            query = query.where(responsible(now) == actor)
        elif owner == "free":
            query = query.where(responsible(now).is_(None))
        else:
            query = query.where(responsible(now).is_not(None))
    if stage := chosen.get("stage"):
        query = query.where(
            CandidateStep.application_id.in_(
                select(MarketApplication.id).where(
                    MarketApplication.org_id == org_id, MarketApplication.status == stage
                )
            )
        )
    if deadline := chosen.get("deadline"):
        tomorrow = now + timedelta(hours=24)
        if deadline == "expired":
            query = query.where(CandidateStep.expires_at <= now)
        elif deadline == "today":
            query = query.where(
                CandidateStep.expires_at > now, CandidateStep.expires_at <= tomorrow
            )
        else:
            query = query.where(CandidateStep.expires_at > tomorrow)
    count = await session.scalar(query.with_only_columns(func.count(CandidateStep.id))) or 0
    if chosen.get("sort") == "recent":
        query = query.order_by(
            CandidateStep.replied_at.desc().nulls_last(),
            CandidateStep.opened_at.desc().nulls_last(),
        )
    elif chosen.get("sort") != "expires":
        query = query.order_by(
            urgent.desc().nulls_last(), (CandidateStep.reply == "help").desc().nulls_last()
        )
    query = query.order_by(CandidateStep.expires_at, CandidateStep.id)
    steps = (
        await session.scalars(
            query.offset((page - 1) * 25).limit(26).options(defer(CandidateStep.sealed_url))
        )
    ).all()
    apps = (
        await session.execute(
            select(
                MarketApplication.id,
                MarketApplication.job_id,
                MarketApplication.applicant["name"].astext,
                MarketJob.title,
            )
            .join(MarketJob, MarketJob.id == MarketApplication.job_id)
            .where(MarketApplication.id.in_([s.application_id for s in steps]))
        )
    ).all()
    return {
        "match_count": count,
        "items": steps[:25],
        "covering": {item.id: item.cover_user_id for item in steps[:25] if covered(item, now)},
        "more": len(steps) > 25,
        "apps": {a[0]: a for a in apps},
        "now": now,
        "urgent_at": now + timedelta(hours=24),
        "summary": await summary(session, org_id),
    }


async def review(
    session: AsyncSession,
    org_id: str,
    actor: str,
    step_id: str,
    revision: int,
    action: str,
    manager: bool,
) -> None:
    await orgs.lock_team(session, org_id)
    role = await orgs.require_role(session, org_id, actor, (*orgs.MANAGERS, "recruiter"))
    manager = manager and role in orgs.MANAGERS
    task = await session.scalar(
        open_queue(org_id)
        .where(CandidateStep.id == step_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if not task:
        raise not_found("invitation")
    if task.revision != revision:
        raise conflict("Review the latest reply before continuing")
    now = datetime.now(UTC)
    temporary = covered(task, now)
    current = task.cover_user_id if temporary else task.assignee
    if action == "return":
        if not temporary:
            raise conflict("Coverage has already ended")
        if actor not in (current, task.assignee) and not manager:
            raise forbidden()
        _clear_cover(task)
        task.revision += 1
        await record(session, task, actor, action)
        return
    if current and current != actor and not manager:
        raise forbidden("This follow-up belongs to another recruiter")
    if temporary and action in ("claim", "release"):
        raise conflict("End coverage before reassigning the follow-up")
    if action == "reopen" and task.reviewed_at:
        task.reviewed_at = None
        task.assignee = actor
        task.due_at = now
    elif task.reviewed_at:
        raise conflict("Reopen the item before making changes")
    elif action == "claim":
        task.assignee = actor
    elif action == "release":
        task.assignee = None
    elif action == "later" and task.expires_at > now + timedelta(hours=24):
        if not temporary:
            task.assignee = actor
        task.due_at = now + timedelta(hours=24)
    elif action == "review":
        task.assignee = actor
        task.reviewed_at = now
        task.due_at = None
    else:
        raise invalid("Unknown or unavailable follow-up action")
    if not temporary or action == "review":
        _clear_cover(task)
    task.revision += 1
    await record(session, task, actor, action)


async def unassign(session: AsyncSession, org_id: str, user_id: str) -> None:
    await session.execute(
        update(CandidateStep)
        .where(
            CandidateStep.org_id == org_id,
            or_(CandidateStep.assignee == user_id, CandidateStep.cover_user_id == user_id),
        )
        .values(
            assignee=case((CandidateStep.assignee == user_id, None), else_=CandidateStep.assignee),
            cover_user_id=None,
            cover_until=None,
            revision=CandidateStep.revision + 1,
        )
    )
