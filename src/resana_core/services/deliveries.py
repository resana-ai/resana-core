"""What left Resana for an organization: e-mail, text messages, chats and channel posts, with their
state and the reason when one failed. It says which product sent something and what kind it was,
never to whom or what it said; what an employer must not learn (``private``) is not listed."""

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core import audit
from resana_core.errors import conflict, invalid, not_found
from resana_core.models import ExternalPost, Message
from resana_core.services import channel_posts

if TYPE_CHECKING:
    from resana_core.models import User

PAGE = 50
WINDOW = timedelta(days=30)
CHANNELS = ("email", "sms", "telegram", "bale", "channel")
STATES = {
    "waiting": ("queued", "retrying", "sending", "standby"),
    "sent": ("delivered", "sent", "published", "removed"),
    "failed": ("failed", "bounced", "unknown"),
    "not_sent": ("suppressed", "skipped", "cancelled"),
}
STATE_OF = {status: state for state, all_ in STATES.items() for status in all_}
UNITS = {"kavenegar": "rial", "smsir": "credit"}
# sending these again cannot help: the address, the opt-out or the plan has to change first
FINAL = ("suppressed", "opted_out", "no_address", "payment_required")


def _mail_view(m: Message) -> dict[str, Any]:
    return {
        "id": m.id,
        "channel": m.channel,
        "product": m.product,
        "kind": m.kind,
        "state": STATE_OF.get(m.status, m.status),
        "status": m.status,
        "attempts": m.attempts,
        "reason": m.failure_reason,
        "error": m.error if m.channel != "email" else None,  # a mail server repeats the address
        "at": m.created_at,
        "next_at": m.next_attempt_at,
        "segments": m.segments if m.channel == "sms" else None,
        "cost": m.cost,
        "unit": UNITS.get(m.provider or "") if m.cost is not None else None,
        "retry": _may_retry(m),
    }


def _may_retry(m: Message) -> bool:
    return bool(
        m.status == "failed"
        and m.recipient
        and m.failover_rank is None
        and m.failure_reason not in FINAL
    )


def _post_view(p: ExternalPost) -> dict[str, Any]:
    return {
        "id": p.id,
        "channel": "channel",
        "product": p.product,
        "kind": p.provider,
        "state": STATE_OF.get(p.status, p.status),
        "status": p.status,
        "attempts": p.attempts,
        "reason": "no_answer" if p.status == "unknown" else None,
        "error": p.error,
        "at": p.created_at,
        "next_at": p.next_attempt_at,
        "segments": None,
        "cost": None,
        "unit": None,
        "retry": p.status == "failed",
    }


def _mine(org_id: str) -> tuple[Any, ...]:
    return (
        Message.org_id == org_id,
        Message.direction == "outbound",
        or_(Message.kind.is_(None), Message.kind != "private"),
    )


async def listing(
    session: AsyncSession,
    org_id: str,
    *,
    channel: str = "",
    state: str = "",
    before: datetime | None = None,
) -> dict[str, Any]:
    if channel and channel not in CHANNELS:
        raise invalid("unknown channel", field="channel", allowed=list(CHANNELS))
    if state and state not in STATES:
        raise invalid("unknown state", field="state", allowed=list(STATES))
    rows: list[dict[str, Any]] = []
    if channel != "channel":
        query = select(Message).where(*_mine(org_id))
        if channel:
            query = query.where(Message.channel == channel)
        if state:
            query = query.where(Message.status.in_(STATES[state]))
        if before:
            query = query.where(Message.created_at < before)
        found = await session.scalars(query.order_by(Message.created_at.desc()).limit(PAGE + 1))
        rows += [_mail_view(m) for m in found]
    if channel in ("", "channel"):
        posts = select(ExternalPost).where(ExternalPost.org_id == org_id)
        if state:
            posts = posts.where(ExternalPost.status.in_(STATES[state]))
        if before:
            posts = posts.where(ExternalPost.created_at < before)
        sent = await session.scalars(posts.order_by(ExternalPost.created_at.desc()).limit(PAGE + 1))
        rows += [_post_view(p) for p in sent]
    rows.sort(key=lambda r: r["at"], reverse=True)
    more = len(rows) > PAGE
    rows = rows[:PAGE]
    return {"items": rows, "next_before": rows[-1]["at"] if more else None}


async def totals(session: AsyncSession, org_id: str) -> list[dict[str, Any]]:
    """The last 30 days by channel. ``cost`` adds up only what the provider told, per unit."""
    since = datetime.now(UTC) - WINDOW
    bad = STATES["failed"]
    out: list[dict[str, Any]] = [
        {"channel": channel, "total": total, "failed": failed, "cost": cost,
         "unit": UNITS.get(provider or "") if cost is not None else None}
        for channel, provider, total, failed, cost in await session.execute(
            select(
                Message.channel,
                Message.provider,
                func.count(),
                func.count().filter(Message.status.in_(bad)),
                func.sum(Message.cost),
            )
            .where(*_mine(org_id), Message.created_at >= since)
            .group_by(Message.channel, Message.provider)
            .order_by(Message.channel)
        )
    ]  # fmt: skip
    total, failed = (
        await session.execute(
            select(func.count(), func.count().filter(ExternalPost.status.in_(bad))).where(
                ExternalPost.org_id == org_id, ExternalPost.created_at >= since
            )
        )
    ).one()
    merged: dict[tuple[str, str | None], dict[str, Any]] = {}
    for row in out:  # a message that was never tried has no provider yet
        same = merged.setdefault((row["channel"], None), row)
        if same is not row:
            same["total"] += row["total"]
            same["failed"] += row["failed"]
            if row["cost"] is not None:
                same["cost"], same["unit"] = (same["cost"] or 0) + row["cost"], row["unit"]
    items = list(merged.values())
    if total:
        items.append(
            {"channel": "channel", "total": total, "failed": failed, "cost": None, "unit": None}
        )
    return items


async def retry(session: AsyncSession, org_id: str, delivery_id: str, actor: User) -> None:
    """Send a failed one again, now. One that may have arrived is not offered: nobody can tell."""
    now = datetime.now(UTC)
    if delivery_id.startswith("post_"):
        post = await session.get(ExternalPost, delivery_id, with_for_update=True)
        if post is None or post.org_id != org_id:
            raise not_found("delivery")
        if post.status != "failed":
            raise conflict("only a failed message can be sent again")
        await channel_posts.channel(session, org_id, post.connection_id)
        post.status, post.next_attempt_at, post.attempts = "queued", now, 0
    else:
        message = await session.scalar(
            select(Message).where(Message.id == delivery_id, *_mine(org_id)).with_for_update()
        )
        if message is None:
            raise not_found("delivery")
        if not _may_retry(message):
            raise conflict("only a failed message can be sent again")
        message.status, message.next_attempt_at, message.attempts = "queued", now, 0
        message.failure_reason = None
        await session.execute(
            text("SELECT pg_notify('platform_messages', :id)"), {"id": message.id}
        )
    await audit.record(
        session,
        org_id=org_id,
        product="core",
        actor={"type": "user", "id": actor.id},
        action="delivery.retried",
        subject=delivery_id,
    )
