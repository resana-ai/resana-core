"""What is waiting for one person: the cards of their home page and the facts of their brief.

Each card reads only what the person may already open elsewhere, by the same rules, and links to
the page where the work is done. Nothing here is estimated.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core.agents import approvals
from resana_core.errors import invalid
from resana_core.kit.text import to_fa_digits
from resana_core.models import (
    AgentRun,
    Approval,
    Automation,
    AutomationRun,
    CalendarEvent,
    CandidateStep,
    HomeLayout,
    MarketApplication,
    MarketJob,
    Notification,
    Org,
    User,
)
from resana_core.services import access, candidate_steps, orgs, schedule

RECRUITERS = (*orgs.MANAGERS, "recruiter")
SHOWN = 5
TITLES = {
    "approvals": ("منتظر تصمیم شما", "Waiting for your decision"),
    "meetings": ("جلسه‌های هفت روز آینده", "Meetings in the next 7 days"),
    "followups": ("پیگیری متقاضی‌ها", "Applicant follow-ups"),
    "applicants": ("درخواست‌های بررسی‌نشده", "Applications not reviewed yet"),
    "agents": ("کارهای دستیارها", "Assistant work"),
    "automations": ("خودکارسازی‌هایی که مشکل دارند", "Automations to check"),
    "notices": ("اعلان‌های خوانده‌نشده", "Unread notifications"),
    "applications": ("درخواست‌های شغلی من", "My job applications"),
}


@dataclass(slots=True)
class Desk:
    session: AsyncSession
    user: User
    org: Org | None
    role: str | None
    locale: str
    now: datetime

    def say(self, fa: str, en: str) -> str:
        return fa if self.locale == "fa" else en


@dataclass(slots=True)
class Card:
    id: str
    title: str
    link: str
    count: int = 0
    items: list[dict[str, Any]] = field(default_factory=list)

    def view(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "link": self.link,
            "count": self.count,
            "items": [
                {**i, "at": i["at"].isoformat() if i.get("at") else None} for i in self.items
            ],
        }


def _item(
    title: str, link: str, note: str = "", at: datetime | None = None, urgent: bool = False
) -> dict[str, Any]:
    return {"title": title, "link": link, "note": note, "at": at, "urgent": urgent}


async def _approvals(d: Desk) -> Card:
    card = Card("approvals", d.say(*TITLES["approvals"]), "/copilot")
    if d.org is None:
        return card
    card.link = f"/copilot?org={d.org.id}"
    rows = (
        await d.session.execute(
            select(Approval, func.count().over())
            .where(
                Approval.org_id == d.org.id,
                approvals.waiting_for(d.user.id, d.role, d.now),
            )
            .order_by(Approval.expires_at, Approval.id)
            .limit(SHOWN)
        )
    ).all()
    card.count = int(rows[0][1]) if rows else 0
    card.items = [
        _item(
            (a.summary_i18n or {}).get(d.locale) or a.title or a.summary or a.action or a.id,
            a.review_url or f"/copilot?org={d.org.id}&approval={a.id}",
            d.say("مهلت", "Until"),
            a.expires_at,
            a.expires_at is not None and a.expires_at < d.now + timedelta(hours=24),
        )
        for a, _ in rows
    ]
    return card


async def _meetings(d: Desk) -> Card:
    card = Card("meetings", d.say(*TITLES["meetings"]), "")
    card.link = "/account/calendar"
    where = [
        or_(
            CalendarEvent.organizer_user_id == d.user.id,
            CalendarEvent.attendee_user_ids.contains([d.user.id]),
        ),
        CalendarEvent.status != "cancelled",
        CalendarEvent.ends_at > d.now,
        CalendarEvent.starts_at < d.now + timedelta(days=7),
    ]
    if d.org is not None:
        where.append(CalendarEvent.org_id == d.org.id)
    card.count = int(await d.session.scalar(select(func.count()).where(*where)) or 0)
    rows = await d.session.scalars(
        select(CalendarEvent)
        .where(*where)
        .order_by(CalendarEvent.starts_at, CalendarEvent.id)
        .limit(SHOWN)
    )
    # The account's clock is independent of the booking's source and the machine
    # displaying the card. Convert each endpoint separately across clock changes.
    zone = schedule.zone(d.user.timezone)
    for event in rows:
        item = _item(
            event.title,
            "/account/calendar",
            event.location or "",
            event.starts_at,
            event.starts_at < d.now + timedelta(hours=3),
        )
        item["timezone"] = zone.key
        item["local_start"] = event.starts_at.astimezone(zone).isoformat()
        item["local_end"] = event.ends_at.astimezone(zone).isoformat()
        card.items.append(item)
    return card


async def _followups(d: Desk) -> Card:
    card = Card("followups", d.say(*TITLES["followups"]), "")
    if d.org is None or d.role not in RECRUITERS:
        return card
    card.link = f"/orgs/{d.org.id}/follow-ups"
    query = candidate_steps.open_queue(d.org.id).where(
        CandidateStep.reviewed_at.is_(None),
        candidate_steps.due_now(d.now),
        or_(
            candidate_steps.responsible(d.now) == d.user.id,
            candidate_steps.responsible(d.now).is_(None),
        ),
    )
    count = query.with_only_columns(func.count(CandidateStep.id))
    card.count = int(await d.session.scalar(count) or 0)
    rows = await d.session.execute(
        select(CandidateStep, MarketJob.title)
        .join(MarketApplication, MarketApplication.id == CandidateStep.application_id)
        .join(MarketJob, MarketJob.id == MarketApplication.job_id)
        .where(CandidateStep.id.in_(query.with_only_columns(CandidateStep.id)))
        .order_by(CandidateStep.expires_at)
        .limit(SHOWN)
    )
    card.items = [
        _item(
            title,
            f"{card.link}?view=due",
            d.say("متقاضی کمک خواسته", "The applicant asked for help")
            if step.reply == "help"
            else d.say("مهلت", "Until"),
            step.due_at or step.expires_at,
            step.reply == "help" or step.expires_at <= d.now + timedelta(hours=24),
        )
        for step, title in rows
    ]
    return card


async def _applicants(d: Desk) -> Card:
    card = Card("applicants", d.say(*TITLES["applicants"]), "")
    if d.org is None or d.role not in RECRUITERS:
        return card
    card.link = f"/orgs/{d.org.id}/jobs"
    rows = (
        await d.session.execute(
            candidate_steps.authorized()
            .where(
                MarketApplication.org_id == d.org.id,
                MarketApplication.status.in_(("submitted", "viewed")),
            )
            .with_only_columns(
                MarketJob.id,
                MarketJob.title,
                func.count(MarketApplication.id),
                func.min(MarketApplication.created_at),
            )
            .group_by(MarketJob.id, MarketJob.title)
            .order_by(func.min(MarketApplication.created_at))
        )
    ).all()
    card.count = sum(int(r[2]) for r in rows)
    card.items = [
        _item(
            title,
            f"{card.link}?job={job_id}",
            d.say(to_fa_digits(f"{count} درخواست، قدیمی‌ترین از"), f"{count} waiting, oldest from"),
            oldest,
            oldest < d.now - timedelta(days=5),
        )
        for job_id, title, count, oldest in rows[:SHOWN]
    ]
    return card


async def _agents(d: Desk) -> Card:
    card = Card("agents", d.say(*TITLES["agents"]), "/copilot")
    if d.org is None:
        return card
    card.link = f"/copilot?org={d.org.id}"
    where = (
        AgentRun.org_id == d.org.id,
        AgentRun.on_behalf_of == d.user.id,
        AgentRun.parent_run_id.is_(None),
        AgentRun.created_at >= d.now - timedelta(days=7),
    )
    card.count = int(await d.session.scalar(select(func.count()).where(*where)) or 0)
    names = {
        "queued": ("در صف", "Queued"),
        "running": ("در حال انجام", "Working"),
        "awaiting_approval": ("منتظر تأیید", "Waits for approval"),
        "succeeded": ("انجام شد", "Finished"),
        "failed": ("ناموفق", "Failed"),
        "cancelled": ("لغو شد", "Cancelled"),
        "budget_exhausted": ("به سقف رسید", "Reached its limit"),
    }
    rows = await d.session.scalars(
        select(AgentRun).where(*where).order_by(AgentRun.updated_at.desc()).limit(SHOWN)
    )
    card.items = [
        _item(
            r.title or str((r.input or {}).get("message") or r.agent)[:120],
            f"/copilot?org={d.org.id}&run={r.id}",
            d.say(*names.get(r.status, (r.status, r.status))),
            r.updated_at,
            r.status == "awaiting_approval",
        )
        for r in rows
    ]
    return card


async def _automations(d: Desk) -> Card:
    card = Card("automations", d.say(*TITLES["automations"]), "")
    if d.org is None or not access.allowed(d.org, d.role, "automations"):
        return card
    card.link = f"/orgs/{d.org.id}/automations"
    failing = (
        select(AutomationRun.automation_id)
        .where(
            AutomationRun.org_id == d.org.id,
            AutomationRun.status == "failed",
            AutomationRun.at >= d.now - timedelta(days=1),
        )
        .distinct()
    )
    rows = (
        await d.session.scalars(
            select(Automation).where(
                Automation.org_id == d.org.id,
                or_(Automation.paused_reason.is_not(None), Automation.id.in_(failing)),
            )
        )
    ).all()
    card.count = len(rows)
    card.items = [
        _item(
            r.name,
            f"{card.link}/{r.id}",
            d.say("متوقف شده", "Paused")
            if r.paused_reason
            else d.say("امروز ناموفق بوده", "Failed today"),
            r.updated_at,
        )
        for r in rows[:SHOWN]
    ]
    return card


async def _notices(d: Desk) -> Card:
    card = Card("notices", d.say(*TITLES["notices"]), "")
    card.link = "/account/notifications?unread=1"
    where = [
        Notification.user_id == d.user.id,
        Notification.read_at.is_(None),
        Notification.superseded_at.is_(None),
    ]
    if d.org is not None:
        where.append(or_(Notification.org_id == d.org.id, Notification.org_id.is_(None)))
    card.count = int(await d.session.scalar(select(func.count()).where(*where)) or 0)
    rows = await d.session.scalars(
        select(Notification).where(*where).order_by(Notification.created_at.desc()).limit(SHOWN)
    )
    card.items = [_item(n.title, card.link, "", n.created_at) for n in rows]
    return card


async def _applications(d: Desk) -> Card:
    card = Card("applications", d.say(*TITLES["applications"]), "")
    card.link = "/account/applications"
    names = {
        "submitted": ("ارسال شد", "Sent"),
        "viewed": ("دیده شد", "Viewed"),
        "in_review": ("در حال بررسی", "In review"),
        "interview": ("مصاحبه", "Interview"),
        "offer": ("پیشنهاد", "Offer"),
    }
    where = (MarketApplication.user_id == d.user.id, MarketApplication.status.in_(list(names)))
    card.count = int(await d.session.scalar(select(func.count()).where(*where)) or 0)
    rows = await d.session.execute(
        select(MarketApplication, MarketJob.title)
        .join(MarketJob, MarketJob.id == MarketApplication.job_id)
        .where(*where)
        .order_by(MarketApplication.updated_at.desc())
        .limit(SHOWN)
    )
    card.items = [
        _item(title, card.link, d.say(*names[a.status]), a.updated_at, a.status == "offer")
        for a, title in rows
    ]
    return card


CARDS: dict[str, Callable[[Desk], Awaitable[Card]]] = {
    "approvals": _approvals,
    "meetings": _meetings,
    "followups": _followups,
    "applicants": _applicants,
    "agents": _agents,
    "automations": _automations,
    "notices": _notices,
    "applications": _applications,
}
PERSONAL = ("meetings", "notices", "applications")


def available(org: Org | None, role: str | None) -> list[str]:
    """The cards that can ever have something for this person here."""
    if org is None:
        return list(PERSONAL)
    out = ["approvals", "meetings"]
    if role in RECRUITERS:
        out += ["followups", "applicants"]
    out.append("agents")
    if access.allowed(org, role, "automations"):
        out.append("automations")
    return [*out, "notices", "applications"]


async def layout(
    session: AsyncSession, user_id: str, org: Org | None, role: str | None
) -> list[str]:
    can = available(org, role)
    row = await session.get(HomeLayout, (user_id, org.id)) if org is not None else None
    return can if row is None else [c for c in row.cards if c in can]


async def save_layout(
    session: AsyncSession, *, user_id: str, org: Org, role: str, cards: list[str] | None
) -> list[str]:
    """The person's order; a card left out is hidden. None goes back to the usual one."""
    row = await session.get(HomeLayout, (user_id, org.id))
    if cards is None:
        if row is not None:
            await session.delete(row)
        return available(org, role)
    chosen = list(dict.fromkeys(cards))
    unknown = sorted(set(chosen) - set(CARDS))
    if unknown:
        raise invalid("unknown cards", field="cards", unknown=unknown)
    if row is None:
        row = HomeLayout(user_id=user_id, org_id=org.id)
        session.add(row)
    row.cards = chosen
    row.updated_at = datetime.now(UTC)
    return [c for c in chosen if c in available(org, role)]


async def read(
    session: AsyncSession,
    *,
    user: User,
    org: Org | None,
    role: str | None,
    locale: str,
    only: list[str] | None = None,
) -> dict[str, Any]:
    """The cards in the person's order and, across them, what cannot wait."""
    desk = Desk(session, user, org, role, locale, datetime.now(UTC))
    names = only if only is not None else await layout(session, user.id, org, role)
    can = set(available(org, role))
    cards = [await CARDS[name](desk) for name in names if name in can]
    first = sorted(
        (
            {**item, "card": c.id, "card_title": c.title}
            for c in cards
            for item in c.items
            if item["urgent"]
        ),
        key=lambda i: i["at"] or desk.now,
    )[:SHOWN]
    return {"cards": cards, "first": first}
