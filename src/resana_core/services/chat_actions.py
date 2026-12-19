"""Buttons that do something for one person: under a notice in their chat, or in Core's own chat.

``offer`` makes the buttons and ``press`` does what one says. A button's id is random, works once,
only for the person it was made for and only where it was shown, and ends after a while. What a
button may do is decided when it is pressed, by the same function a page calls: an approval goes
through :func:`approvals.decide`, with its membership, role and expiry checks. Approving something
that leaves the organization asks a second time.
"""

import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core.agents import approvals
from resana_core.errors import ProblemError, invalid
from resana_core.models import Approval, ChatAction, User

if TYPE_CHECKING:
    from resana_core.runtime import Runtime

PREFIX: Final = "r:"  # what Core's buttons carry before the id
KEEP = timedelta(days=3)
SURE = timedelta(minutes=5)
CORE: Final = "core"  # the place of a button on Core's own pages
GONE = "this button no longer works"

Buttons = list[list[dict[str, str]]]

LABELS: Final = {
    ("approval", "approve"): ("تأیید", "Approve"),
    ("approval", "reject"): ("رد", "Reject"),
    ("approval", "approve_sure"): ("بله، تأیید می‌کنم", "Yes, approve"),
    ("approval", "leave"): ("فعلاً نه", "Not now"),
    ("job_alert", "pause"): ("دیگر خبر نده", "Pause"),
    ("job_alert", "resume"): ("دوباره خبر بده", "Resume"),
    ("ask", "start"): ("شروع", "Start"),
    ("application", "approve"): ("تأیید", "Approve"),
    ("application", "reject"): ("رد", "Reject"),
    ("application", "approve_sure"): ("بله، فرستاده شود", "Yes, send it"),
    ("application", "leave"): ("فعلاً نه", "Not now"),
}


@dataclass(slots=True)
class Answer:
    text: str
    buttons: Buttons = field(default_factory=list)
    # a call to a product: made after the press is saved, with no database connection held
    later: Callable[[Runtime], Awaitable[Answer]] | None = None


def place(provider: str, chat_id: str) -> str:
    return f"{provider}:{chat_id}"


async def offer(
    session: AsyncSession,
    user_id: str,
    kind: str,
    target: str,
    choices: list[str],
    *,
    where: str = CORE,
    data: dict[str, Any] | None = None,
    names: dict[str, str] | None = None,
    keep: timedelta = KEEP,
) -> Buttons:
    """One row of buttons for ``user_id``. ``names`` replaces a choice's usual label."""
    if not choices or any((kind, c) not in LABELS for c in choices):
        raise invalid("unknown choice", field="choices")
    user = await session.get(User, user_id)
    if user is None:
        return []
    now, group = datetime.now(UTC), secrets.token_urlsafe(12)
    await session.execute(
        delete(ChatAction).where(ChatAction.user_id == user_id, ChatAction.expires_at < now)
    )
    row: list[dict[str, str]] = []
    for choice in choices:
        action = ChatAction(
            id=secrets.token_urlsafe(24),
            group_id=group,
            user_id=user_id,
            place=where,
            kind=kind,
            target=target,
            choice=choice,
            data=data or {},
            created_at=now,
            expires_at=now + keep,
        )
        session.add(action)
        label = (names or {}).get(choice) or LABELS[kind, choice][0 if user.locale == "fa" else 1]
        row.append({"text": label[:64], "data": PREFIX + action.id})
    await session.flush()
    return [row]


async def for_approval(
    session: AsyncSession, user_id: str, approval_id: str, *, where: str, whole: bool
) -> Buttons:
    """Approve and Reject, when this person may decide. A private or critical one is only opened,
    and one whose line had something taken out (not ``whole``) can only be rejected unread."""
    row = await session.get(Approval, approval_id)
    if row is None or row.status != "pending" or row.subject_only:
        return []
    if row.action_class not in ("read", "write", "outward"):
        return []
    if user_id not in await approvals.deciders(session, row):
        return []
    choices = ["approve", "reject"] if whole else ["reject"]
    return await offer(session, user_id, "approval", approval_id, choices, where=where)


async def press(
    session: AsyncSession, rt: Runtime, action_id: str, user_id: str, chat: str = CORE
) -> Answer:
    """Do what a button says. ``button_gone`` (409) for any button that is not this person's, was
    made for another place, was used, or ended."""
    now = datetime.now(UTC)
    row = await session.scalar(
        select(ChatAction).where(ChatAction.id == action_id.removeprefix(PREFIX)).with_for_update()
    )
    user = await session.get(User, user_id)
    if (
        row is None
        or user is None
        or user.disabled_at is not None
        or row.user_id != user_id
        or row.place != chat
        or row.used_at is not None
        or row.expires_at <= now
    ):
        raise ProblemError(409, "button_gone", GONE)
    await session.execute(
        update(ChatAction)
        .where(ChatAction.group_id == row.group_id, ChatAction.used_at.is_(None))
        .values(used_at=now)
    )
    return await DO[row.kind](session, rt, row, user)


async def _approval(session: AsyncSession, rt: Runtime, row: ChatAction, user: User) -> Answer:
    fa = user.locale == "fa"
    if row.choice == "leave":
        return Answer("تصمیمی ثبت نشد." if fa else "Nothing was decided.")
    if row.choice == "approve":
        approval = await approvals.get(session, row.target)
        if approval.action_class not in ("read", "write"):
            sure = await offer(
                session,
                user.id,
                "approval",
                row.target,
                ["approve_sure", "leave"],
                where=row.place,
                keep=SURE,
            )
            return Answer(
                "این به بیرون از سازمان می‌رود. متن کاملش در لینک اعلان است. مطمئن هستید؟"
                if fa
                else "This leaves your organization. The notice's link shows all of it. Are you sure?",
                sure,
            )
    done = await approvals.decide(
        session,
        rt.settings,
        approval_id=row.target,
        user_id=user.id,
        decision="reject" if row.choice == "reject" else "approve",
        edits=None,
        note=None,
        via=f"chat:{row.place.partition(':')[0]}",
    )
    if done.status == "approved":
        return Answer("تأیید شد." if fa else "Approved.")
    return Answer("رد شد." if fa else "Rejected.")


async def _job_alert(session: AsyncSession, rt: Runtime, row: ChatAction, user: User) -> Answer:
    from resana_core.services import job_alerts

    on = row.choice == "resume"
    found = await job_alerts.switch(session, user=user, search_id=row.target, on=on)
    if user.locale == "fa":
        return Answer(f"خبرهای «{found.name}» {'دوباره روشن' if on else 'متوقف'} شد.")
    return Answer(f"News for “{found.name}” is {'on again' if on else 'paused'}.")


async def _ask(session: AsyncSession, rt: Runtime, row: ChatAction, user: User) -> Answer:
    from resana_core.services import chat_commands

    provider = row.place.partition(":")[0]
    return await chat_commands.start_run(
        session,
        rt,
        user,
        org_id=row.target,
        words=str(row.data.get("text") or ""),
        provider=provider,
        key=row.id,
    )


async def _application(session: AsyncSession, rt: Runtime, row: ChatAction, user: User) -> Answer:
    from resana_core.services import chat_approvals

    return await chat_approvals.press(session, rt, row, user)


DO: Final = {
    "approval": _approval,
    "job_alert": _job_alert,
    "ask": _ask,
    "application": _application,
}
