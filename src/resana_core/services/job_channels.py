"""Telegram and Bale channels whose owner lets Resana show their job posts in the job search.

The owner makes Core's bot an administrator and posts a one-time code in the channel; only who may
post there can do that. From then on the bot receives the channel's posts. A post that offers a job
is shown with its own link; an edit changes or ends it. Nothing is ever written to the channel,
older posts are not read, forwarded posts stay out because they belong to others, and no text goes
to a model. Phone numbers, e-mails and account names are not kept: a reader opens the post for them.

The Bot API does not tell a bot that a post was deleted, so a posting also ends after ``LASTS``, and
the owner can end one or stop the whole channel at any time.
"""

import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core.errors import ProblemError, invalid, not_found
from resana_core.kit.ids import new_id
from resana_core.models import ChannelJob, JobChannel
from resana_core.providers import job_sources, job_text
from resana_core.providers.messengers import MessengerError
from resana_core.services import person_chats

if TYPE_CHECKING:
    from resana_core.runtime import Runtime

SOURCE: Final = "channels"
MOST = 10  # channels one person connects
CODE_FOR = timedelta(minutes=30)
LASTS = timedelta(days=30)
HOSTS: Final = {"telegram": "https://t.me", "bale": "https://ble.ir"}
_CODE = re.compile(r"\bRSN-[A-Z2-9]{12}\b")
_LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
# \d also matches Persian digits; a name after @ and a link to a chat are ways to reach a person
_PERSONAL = re.compile(
    r"[\w.+-]+@[\w-]+\.[\w.-]+|(?:https?://)?(?:t\.me|telegram\.me|ble\.ir|wa\.me)/\S+|@\w{3,}"
    r"|(?:\+|\b[0۰٠])\d[\d ()\u200c-]{7,}\d"
)
_OVER = re.compile(
    r"(?:موقعیت|آگهی|استخدام|ظرفیت|جذب)[^\n]{0,30}(?:پر شد|بسته شد|تکمیل شد|به پایان رسید)"
    r"|(?:position|role|job|hiring)[^\n]{0,20}\b(?:filled|closed)\b",
    re.IGNORECASE,
)


# ---- the owner's side ----------------------------------------------------------------------------------


async def mine(session: AsyncSession, user_id: str) -> list[JobChannel]:
    rows = await session.scalars(
        select(JobChannel).where(JobChannel.user_id == user_id).order_by(JobChannel.created_at)
    )
    return list(rows)


async def one(session: AsyncSession, user_id: str, channel_id: str) -> JobChannel:
    row = await session.get(JobChannel, channel_id)
    if row is None or row.user_id != user_id:
        raise not_found("channel")
    return row


async def start(
    session: AsyncSession, rt: Runtime, *, user_id: str, provider: str
) -> dict[str, Any]:
    """A code to post in the channel. Nothing is connected before the bot sees it there."""
    api = person_chats.bot(rt, provider) if provider in HOSTS else None
    if api is None:
        raise ProblemError(409, "not_connected", "this messenger is not connected to Resana yet")
    try:
        name = (await api.me()).username
    except MessengerError as exc:
        raise ProblemError(502, "unavailable", "the messenger did not answer; try again") from exc
    rows = await mine(session, user_id)
    row = next((r for r in rows if r.provider == provider and r.state == "waiting"), None)
    if row is None:
        if sum(r.state == "active" for r in rows) >= MOST:
            raise invalid(f"at most {MOST} channels", field="provider")
        row = JobChannel(id=new_id("jch"), user_id=user_id, provider=provider, state="waiting")
        session.add(row)
    code = "RSN-" + "".join(secrets.choice(_LETTERS) for _ in range(12))
    row.code_hash = person_chats.hash_code(code)
    row.code_expires_at = datetime.now(UTC) + CODE_FOR
    await session.flush()
    return {"id": row.id, "provider": provider, "bot": name, "code": code,
            "expires_at": row.code_expires_at.isoformat()}  # fmt: skip


async def stop(session: AsyncSession, *, user_id: str, channel_id: str) -> None:
    """The channel and every posting read from it leave Resana."""
    await session.delete(await one(session, user_id, channel_id))  # its postings go with it


async def end_job(session: AsyncSession, *, user_id: str, channel_id: str, message_id: str) -> None:
    channel = await one(session, user_id, channel_id)
    row = await session.get(ChannelJob, (channel.id, message_id))
    if row is None:
        raise not_found("posting")
    row.ended_at = row.ended_at or datetime.now(UTC)
    row.stopped = True  # a later edit of the post does not bring it back


async def jobs(session: AsyncSession, channel: JobChannel, limit: int = 50) -> list[ChannelJob]:
    rows = await session.scalars(
        select(ChannelJob)
        .where(ChannelJob.channel_id == channel.id)
        .order_by(ChannelJob.posted_at.desc())
        .limit(limit)
    )
    return list(rows)


def view(row: JobChannel, shown: int = 0) -> dict[str, Any]:
    return {
        "id": row.id,
        "provider": row.provider,
        "state": row.state,
        "title": row.title,
        "url": f"{HOSTS[row.provider]}/{row.username}" if row.username else None,
        "connected_at": row.connected_at.isoformat() if row.connected_at else None,
        "jobs": shown,
    }


async def views(session: AsyncSession, user_id: str) -> list[dict[str, Any]]:
    counts = await session.execute(
        select(ChannelJob.channel_id, func.count())
        .where(ChannelJob.ended_at.is_(None), ChannelJob.posted_at > datetime.now(UTC) - LASTS)
        .group_by(ChannelJob.channel_id)
    )
    shown = {channel: number for channel, number in counts}
    return [view(r, shown.get(r.id, 0)) for r in await mine(session, user_id)]


# ---- what the bot sees -----------------------------------------------------------------------------------


async def take(session: AsyncSession, provider: str, update_: dict[str, Any]) -> bool:
    """One update of Core's bot; True when it was about a channel. Twice the same changes nothing."""
    member = update_.get("my_chat_member")
    if isinstance(member, dict):
        return await _member(session, provider, member)
    post = update_.get("channel_post")
    edited = update_.get("edited_channel_post")
    message = post if isinstance(post, dict) else edited
    chat = message.get("chat") if isinstance(message, dict) else None
    if not isinstance(message, dict) or not isinstance(chat, dict) or not chat.get("id"):
        return False
    text = str(message.get("text") or message.get("caption") or "")[: job_text.MOST]
    if found := _CODE.search(text):
        await _connect(session, provider, chat, found.group())
        return True  # a post with a code is never a job
    channel = await _active(session, provider, str(chat["id"]))
    if channel is not None and message.get("message_id"):
        _name(channel, chat)
        await _post(session, channel, message, text)
    return True


async def _active(session: AsyncSession, provider: str, chat_id: str) -> JobChannel | None:
    return await session.scalar(
        select(JobChannel).where(
            JobChannel.provider == provider,
            JobChannel.chat_id == chat_id,
            JobChannel.state == "active",
        )
    )


def _name(row: JobChannel, chat: dict[str, Any]) -> None:
    row.title = job_sources.line(chat.get("title"), 140) or row.title
    name = str(chat.get("username") or "")
    row.username = name if re.fullmatch(r"\w{3,40}", name) else None


async def _connect(session: AsyncSession, provider: str, chat: dict[str, Any], code: str) -> None:
    row = await session.scalar(
        select(JobChannel)
        .where(
            JobChannel.provider == provider,
            JobChannel.code_hash == person_chats.hash_code(code),
            JobChannel.code_expires_at > datetime.now(UTC),
        )
        .with_for_update()
    )
    if row is None:
        return
    row.code_hash = row.code_expires_at = None
    _name(row, chat)
    if not row.username:  # a posting must link to its post, which a private channel has not
        row.state = "private"
    elif await _active(session, provider, str(chat["id"])) is not None:
        row.state = "taken"
    else:
        row.state, row.chat_id = "active", str(chat["id"])
        row.connected_at = datetime.now(UTC)


async def _member(session: AsyncSession, provider: str, member: dict[str, Any]) -> bool:
    chat, now = member.get("chat"), member.get("new_chat_member")
    if not isinstance(chat, dict) or chat.get("type") != "channel":
        return False
    status = now.get("status") if isinstance(now, dict) else None
    if status not in ("administrator", "creator"):
        row = await _active(session, provider, str(chat.get("id")))
        if row is not None:  # the bot was taken out of the channel: nothing of it is shown
            row.state, row.chat_id = "ended", None
            await session.execute(
                update(ChannelJob)
                .where(ChannelJob.channel_id == row.id, ChannelJob.ended_at.is_(None))
                .values(ended_at=datetime.now(UTC))
            )
    return True


def _time(raw: Any) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(raw), UTC)
    except TypeError, ValueError, OverflowError, OSError:
        return None


def hidden(text: str) -> str:
    """A post's words without the ways to reach a person."""
    lines = (" ".join(_PERSONAL.sub(" ", line).split()) for line in text.splitlines())
    return "\n".join(line for line in lines if line)


def item(channel: JobChannel, number: str, text: str, posted: datetime) -> dict[str, Any] | None:
    """The posting of one post in the shape every source has, or None when it offers no job."""
    draft, likely = job_text.read(text)
    title = job_sources.line(hidden(draft["title"]), 220)
    if not likely or not title or _OVER.search(text):
        return None
    return {
        "source": SOURCE,
        "id": f"{channel.provider}:{channel.username}/{number}",
        "url": f"{HOSTS[channel.provider]}/{channel.username}/{number}",
        "title": title,
        "company": job_sources.line(hidden(draft["company"]), 140),
        "place": draft["place"],
        "remote": draft["remote"],
        "type": draft["type"],
        "posted_at": posted.isoformat(),
        "expires_at": job_sources.moment(draft["expires_at"]),
        "pay": draft["pay"],
        "pay_text": draft["pay_text"],
        "tags": draft["tags"],
        "text": hidden(text)[: job_sources.TEXT],
        "channel": channel.title or f"@{channel.username}",
    }


async def _post(
    session: AsyncSession, channel: JobChannel, message: dict[str, Any], text: str
) -> None:
    if any(message.get(k) for k in ("forward_origin", "forward_date", "forward_from_chat")):
        return
    number = str(message["message_id"])[:40]
    posted = _time(message.get("date")) or datetime.now(UTC)
    said = _time(message.get("edit_date")) or posted
    row = await session.get(ChannelJob, (channel.id, number), with_for_update=True)
    if row is not None and (row.said_at >= said or row.stopped):
        return  # the same update again, or an older one after a newer
    found = item(channel, number, text, posted) if channel.username else None
    if row is None:
        if found is not None:
            session.add(
                ChannelJob(channel_id=channel.id, message_id=number, item=found,
                           posted_at=posted, said_at=said)
            )  # fmt: skip
        return
    row.said_at = said
    if found is None:
        row.ended_at = row.ended_at or datetime.now(UTC)
    else:
        row.item, row.ended_at = found, None


# ---- for the search ----------------------------------------------------------------------------------------


async def open_items(session: AsyncSession, limit: int = 1000) -> list[dict[str, Any]]:
    rows = await session.scalars(
        select(ChannelJob)
        .join(JobChannel, JobChannel.id == ChannelJob.channel_id)
        .where(
            JobChannel.state == "active",
            ChannelJob.ended_at.is_(None),
            ChannelJob.posted_at > datetime.now(UTC) - LASTS,
        )
        .order_by(ChannelJob.posted_at.desc())
        .limit(limit)
    )
    return [r.item for r in rows]
