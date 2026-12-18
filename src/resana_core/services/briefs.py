"""A person's brief: what waits for them, at the hours they chose, in the app and by e-mail.

The facts are the cards of the home page (:mod:`services.work`), read under the person's own
access. A model may put them into a few sentences from counts and card names only: no person's
name or notice text leaves Core for it. A summary that contains a number the facts do not have is
thrown away, and without a model the brief is the facts alone.
"""

import re
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core.errors import ProblemError, invalid, not_found
from resana_core.i18n import Translator
from resana_core.kit.ids import new_id
from resana_core.models import Brief, BriefPlan, Notification, Org, User
from resana_core.services import orgs, schedule, work

if TYPE_CHECKING:
    from resana_core.runtime import Runtime

log = structlog.get_logger(__name__)
DEFAULT = {"days": ["sat", "sun", "mon", "tue", "wed"], "at": "08:00"}
_NUMBER = re.compile(r"\d+")
_LATIN = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


async def plan(session: AsyncSession, user_id: str, org_id: str) -> BriefPlan | None:
    return await session.get(BriefPlan, (user_id, org_id))


async def save_plan(
    session: AsyncSession, *, user: User, org: Org, role: str, raw: dict[str, Any]
) -> BriefPlan:
    can = work.available(org, role)
    sections = [s for s in can if s in {str(x) for x in raw.get("sections") or []}]
    if not sections:
        raise invalid("choose at least one section", field="sections")
    timing = schedule.clean(raw.get("schedule"))
    now = datetime.now(UTC)
    row = await plan(session, user.id, org.id)
    if row is None:
        row = BriefPlan(user_id=user.id, org_id=org.id)
        session.add(row)
    row.enabled = raw.get("enabled") is True
    row.schedule, row.sections, row.updated_at = timing, sections, now
    row.email, row.use_ai = raw.get("email") is True, raw.get("use_ai") is True
    row.next_at = schedule.next_after(timing, now, user.timezone) if row.enabled else None
    return row


def plan_view(row: BriefPlan | None) -> dict[str, Any]:
    if row is None:
        return {"enabled": False, "schedule": DEFAULT, "sections": None, "email": True,
                "use_ai": True, "next_at": None}  # fmt: skip
    return {
        "enabled": row.enabled,
        "schedule": row.schedule,
        "sections": list(row.sections),
        "email": row.email,
        "use_ai": row.use_ai,
        "next_at": row.next_at.isoformat() if row.next_at else None,
    }


def view(row: Brief) -> dict[str, Any]:
    return {
        "id": row.id,
        "org_id": row.org_id,
        "since": row.since.isoformat(),
        "created_at": row.created_at.isoformat(),
        "sections": row.facts,
        "summary": row.summary,
        "model": row.model,
    }


async def recent(session: AsyncSession, user_id: str, org_id: str, limit: int = 10) -> list[Brief]:
    query = select(Brief).where(Brief.user_id == user_id, Brief.org_id == org_id)
    return list((await session.scalars(query.order_by(Brief.created_at.desc()).limit(limit))).all())


async def get(session: AsyncSession, user_id: str, brief_id: str) -> Brief:
    row = await session.get(Brief, brief_id)
    if row is None or row.user_id != user_id:
        raise not_found("brief")
    return row


def grounded(text: str, facts: list[dict[str, Any]]) -> bool:
    """Every number in the text is a count the facts state."""
    known = {str(f["count"]) for f in facts} | {str(f["urgent"]) for f in facts}
    return all(str(int(n)) in known for n in _NUMBER.findall(text.translate(_LATIN)))


async def _summary(
    rt: Runtime, org_id: str, locale: str, facts: list[dict[str, Any]]
) -> tuple[str | None, str | None]:
    from resana_core.services import ai

    counted = [f for f in facts if f["count"]]
    if not counted or not rt.llm.configured:
        return None, None
    try:
        answer = await ai.run_prompt(
            rt,
            prompt_id="prompts/core/work_brief",
            product="core",
            org_id=org_id,
            locale=locale,
            payload={
                "sections": [
                    {"name": f["title"], "count": f["count"], "urgent": f["urgent"]}
                    for f in counted
                ]
            },
        )
    except ProblemError as exc:
        log.info("briefs.no_summary", reason=exc.code)
        return None, None
    text = str(answer["output"].get("summary") or "").strip()
    if not text or not grounded(text, counted):
        log.info("briefs.summary_refused", org=org_id)
        return None, None
    return text, answer["model"]


async def prepare(
    rt: Runtime, *, user_id: str, org_id: str, slot: str, notify: bool
) -> Brief | None:
    """The brief of ``slot``; a second call for the same slot returns the first one's."""
    async with rt.sessionmaker() as session:
        user, org = await session.get(User, user_id), await session.get(Org, org_id)
        role = await orgs.role_of(session, org_id, user_id)
        if user is None or user.disabled_at or org is None or org.deleted_at or role is None:
            return None
        have = await session.scalar(
            select(Brief).where(
                Brief.user_id == user_id, Brief.org_id == org_id, Brief.slot == slot
            )
        )
        if have is not None:
            return have
        settings = await plan(session, user_id, org_id)
        last = next(iter(await recent(session, user_id, org_id, 1)), None)
        now = datetime.now(UTC)
        since = last.created_at if last else now - timedelta(days=1)
        chosen = list(settings.sections) if settings else work.available(org, role)
        seen = await work.read(
            session, user=user, org=org, role=role, locale=user.locale, only=chosen
        )
        facts = [
            {**c.view(), "urgent": sum(1 for i in c.items if i["urgent"])} for c in seen["cards"]
        ]
        locale = user.locale
        wants_ai = settings.use_ai if settings else True
    text, model = await _summary(rt, org_id, locale, facts) if wants_ai else (None, None)
    async with rt.sessionmaker() as session, session.begin():
        made = await session.scalar(
            insert(Brief)
            .values(
                id=new_id("brf"),
                user_id=user_id,
                org_id=org_id,
                slot=slot,
                since=since,
                facts=facts,
                summary=text,
                model=model,
                created_at=now,
            )
            .on_conflict_do_nothing()
            .returning(Brief.id)
        )
        if made and notify:
            await _deliver(session, rt, user_id, org_id, made, facts, text)
        return await session.scalar(
            select(Brief).where(
                Brief.user_id == user_id, Brief.org_id == org_id, Brief.slot == slot
            )
        )


async def _deliver(
    session: AsyncSession,
    rt: Runtime,
    user_id: str,
    org_id: str,
    brief_id: str,
    facts: list[dict[str, Any]],
    summary: str | None,
) -> None:
    from resana_core.services import comms
    from resana_core.templating import EmailContent

    user = await session.get_one(User, user_id)
    t = Translator(user.locale)
    waiting = [f for f in facts if f["count"]]
    title = t("notify.brief_title")
    lines = [f"{f['title']}: {t.num(f['count'])}" for f in waiting] or [t("notify.brief_clear")]
    link = f"{rt.settings.public_url.rstrip('/')}/home/brief?id={brief_id}"
    note = Notification(
        id=new_id("ntf"),
        org_id=org_id,
        user_id=user_id,
        product="core",
        kind="brief",
        title=title,
        body=summary or " · ".join(lines),
        link=link,
        created_at=datetime.now(UTC),
    )
    session.add(note)
    settings = await plan(session, user_id, org_id)
    if (settings is None or settings.email) and user.email_verified_at is not None:
        await comms.send_platform_email(
            session,
            rt,
            to=user.email,
            name=user.name,
            locale=user.locale,
            org_id=org_id,
            content=EmailContent(
                subject=title,
                heading=title,
                paragraphs=[*([summary] if summary else []), *lines],
                button=(t("email.notification.open"), link),
                footnote=t("email.notification.footnote"),
                org_name=await comms.org_name(session, org_id, user.locale),
            ),
            kind="brief",
        )
        note.emailed_at = note.created_at


async def tick(rt: Runtime, *, limit: int = 20) -> int:
    now = datetime.now(UTC)
    todo: list[tuple[str, str, str]] = []
    async with rt.sessionmaker() as session, session.begin():
        due = (
            await session.scalars(
                select(BriefPlan)
                .where(BriefPlan.enabled.is_(True), BriefPlan.next_at <= now)
                .order_by(BriefPlan.next_at)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
        ).all()
        for row in due:
            slot = row.next_at or now
            user = await session.get(User, row.user_id)
            if user is None or await orgs.role_of(session, row.org_id, row.user_id) is None:
                row.enabled, row.next_at = False, None
                continue
            row.next_at = schedule.next_after(row.schedule, now, user.timezone)
            if now - slot <= timedelta(hours=6):
                todo.append((row.user_id, row.org_id, slot.isoformat()))
    for user_id, org_id, slot_id in todo:
        await prepare(rt, user_id=user_id, org_id=org_id, slot=slot_id[:40], notify=True)
    return len(todo)
