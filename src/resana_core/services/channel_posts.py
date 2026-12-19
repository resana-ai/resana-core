"""Posts a rule makes to a company channel. A row is written with the rule's run and sent after
that is committed, so an event that is read twice posts once. The row says ``sending`` before the
request leaves: if Core stops in between, nobody can tell whether the post arrived, so it becomes
``unknown`` and is never sent a second time."""

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core.errors import ProblemError, not_found
from resana_core.kit.ids import new_id
from resana_core.models import Connection, ExternalPost
from resana_core.providers.messengers import MessengerError
from resana_core.services import connectors

if TYPE_CHECKING:
    from resana_core.runtime import Runtime

TRIES = 5
WAIT = (60, 300, 1800, 7200)  # seconds, only after an answer that says nothing was posted
LOST = timedelta(minutes=5)


async def channel(session: AsyncSession, org_id: str, connection_id: str) -> Connection:
    """A channel of this organization that can take a post now."""
    row = await session.get(Connection, connection_id)
    if (
        row is None
        or row.org_id != org_id
        or row.user_id is not None
        or row.kind != connectors.CHANNEL_KIND
        or row.provider not in connectors.MESSENGERS
        or row.revoked_at is not None
    ):
        raise not_found("channel")
    if row.status != "active":
        raise ProblemError(409, "connection_inactive", f"{row.display_name} is {row.status}")
    return row


async def queue(
    session: AsyncSession, org_id: str, connection_id: str, text: str, source: str
) -> ExternalPost:
    target = await channel(session, org_id, connection_id)
    post = ExternalPost(
        id=new_id("post"),
        org_id=org_id,
        connection_id=target.id,
        provider=target.provider,
        product="core",
        remote_id="",
        chat_id=str(target.config["chat_id"]),
        text=text,
        status="queued",
        source=source,
        next_attempt_at=datetime.now(UTC),
    )
    session.add(post)
    await session.flush()
    return post


async def dispatch_due(rt: Runtime, *, limit: int = 20) -> int:
    now = datetime.now(UTC)
    async with rt.sessionmaker() as session, session.begin():
        await session.execute(
            update(ExternalPost)
            .where(ExternalPost.status == "sending", ExternalPost.next_attempt_at < now - LOST)
            .values(status="unknown", next_attempt_at=None, error="Core stopped while sending")
        )
        due = (
            await session.scalars(
                select(ExternalPost)
                .where(ExternalPost.status == "queued", ExternalPost.next_attempt_at <= now)
                .order_by(ExternalPost.next_attempt_at)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
        ).all()
        for post in due:
            post.status, post.next_attempt_at = "sending", now
            post.attempts += 1
        ids = [p.id for p in due]
    for post_id in ids:
        await _send(rt, post_id)
    return len(ids)


async def _send(rt: Runtime, post_id: str) -> None:
    async with rt.sessionmaker() as session:
        post = await session.get(ExternalPost, post_id)
        target = await session.get(Connection, post.connection_id) if post else None
    if post is None or post.status != "sending":
        return
    changes: dict[str, object] = {"next_attempt_at": None, "error": None}
    if target is None or target.revoked_at is not None or target.status != "active":
        changes |= {"status": "failed", "error": "the channel is no longer connected"}
    else:
        try:
            sent = await connectors.bot_api(rt, target).post(
                post.chat_id or "", post.text, username=target.config.get("username"), button=None
            )
            changes |= {"status": "published", "remote_id": sent.remote_id, "url": sent.url}
        except MessengerError as exc:
            await connectors.mark_broken(rt, target, exc, "core")
            changes |= {"status": "failed", "error": str(exc)[:300]}
            if exc.code == "no_answer":  # it may have been posted
                changes["status"] = "unknown"
            elif not exc.permanent and post.attempts < TRIES:
                wait = timedelta(seconds=WAIT[post.attempts - 1])
                changes |= {"status": "queued", "next_attempt_at": datetime.now(UTC) + wait}
    async with rt.sessionmaker() as session, session.begin():
        await session.execute(
            update(ExternalPost)
            .where(ExternalPost.id == post_id, ExternalPost.status == "sending")
            .values(**changes)
        )
