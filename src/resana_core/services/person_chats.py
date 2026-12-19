"""A person's own Telegram and Bale chat with Core's bot, and what Core may write there.

A chat is linked with a one-time code its person sends from it, and ``/stop`` ends it. A chat
gets one short line and an address that asks for sign-in; phone numbers, e-mail addresses and
amounts are taken out, because a messenger keeps what it carries. The kinds a person ticked
decide what is sent (:mod:`.notices`), and quiet hours apply. When the person blocks the bot, the
chat is marked, nothing more is sent there and the app says so.
"""

import asyncio
import hashlib
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final, Protocol
from urllib.parse import urlsplit

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core.errors import ProblemError
from resana_core.i18n import Translator
from resana_core.kit.csp import form_source
from resana_core.kit.ids import new_id
from resana_core.models import Message, Notification, NotificationPreference, PersonChat, User
from resana_core.providers.messengers import BotApi, MessengerError
from resana_core.services import notices

if TYPE_CHECKING:
    from resana_core.runtime import Runtime

log = structlog.get_logger(__name__)

CHATS: Final = notices.CHATS
NAMES: Final = {"telegram": ("تلگرام", "Telegram"), "bale": ("بله", "Bale")}
CODE_FOR = timedelta(minutes=10)
LINE = 180  # characters of a notice's title in a chat
CORE_BOT = "x-core-bot"  # a message header: this goes out through Core's own bot


def bot(rt: Runtime, provider: str) -> BotApi | None:
    token = rt.settings.bot_tokens.get(f"core:{provider}")
    if token is None or not token.get_secret_value():
        return None
    base = rt.settings.telegram_api_url if provider == "telegram" else rt.settings.bale_api_url
    return BotApi(rt.http, provider, base, token.get_secret_value())


async def _rows(session: AsyncSession, user_id: str) -> dict[str, PersonChat]:
    rows = await session.scalars(select(PersonChat).where(PersonChat.user_id == user_id))
    return {r.provider: r for r in rows if r.chat_id}


async def chats(session: AsyncSession, user_id: str) -> dict[str, str]:
    """The chats a message can reach now, by provider."""
    rows = await _rows(session, user_id)
    return {p: str(r.chat_id) for p, r in rows.items() if r.blocked_at is None}


async def states(session: AsyncSession, rt: Runtime, user_id: str) -> list[dict[str, Any]]:
    """Both messengers with their true state: ``not_connected`` (Resana has no bot there),
    ``not_linked``, ``linked`` or ``blocked``."""
    rows, out = await _rows(session, user_id), []
    for provider in CHATS:
        row = rows.get(provider)
        state = "not_linked" if bot(rt, provider) else "not_connected"
        if row and state != "not_connected":
            state = "blocked" if row.blocked_at else "linked"
        out.append(
            {
                "provider": provider,
                "state": state,
                "linked_at": row.linked_at.isoformat() if row and row.linked_at else None,
                "last_sent_at": row.last_sent_at.isoformat() if row and row.last_sent_at else None,
            }
        )
    return out


class ChatPart(Protocol):
    """What a notice adds in a chat only: lines of plain names, and buttons for that person."""

    def lines(self, locale: str) -> str: ...

    async def offer(
        self, session: AsyncSession, user_id: str, where: str
    ) -> list[list[dict[str, str]]]: ...


# ---- what may be written there ----------------------------------------------------------------------

_DIGIT = "0-9۰-۹٠-٩"
_MAIL = re.compile(r"[^\s@<>()،,؛;]+@[^\s@<>()،,؛;]+\.[^\s@<>()،,؛;]+")
_UNIT = (
    r"(?:هزار|میلیون|میلیارد|تومان|تومن|ریال|دلار|یورو|درهم"
    r"|(?:thousand|million|billion|tomans?|rials?|irr|irt|usd|eur|gbp|aed)\b)"
)
_SUM = re.compile(
    rf"[$€£]\s*[{_DIGIT}][{_DIGIT},٬.٫]*\s*(?:[km]\b)?"
    rf"|[{_DIGIT}][{_DIGIT},٬.٫]*\s*(?:{_UNIT}\s*)+"
    rf"|(?:usd|eur|irr|gbp|aed)\s*[{_DIGIT}][{_DIGIT},٬.٫]*"
    rf"|[{_DIGIT}]{{1,3}}(?:[,٬][{_DIGIT}]{{3}})+",
    re.IGNORECASE,
)
_PHONE = re.compile(rf"\+?[{_DIGIT}](?:[ \-()]*[{_DIGIT}]){{8,}}")


def safe(text: str) -> str:
    """``text`` without phone numbers, e-mail addresses and amounts, on one short line."""
    for pattern in (_MAIL, _SUM, _PHONE):
        text = pattern.sub("… ", text)
    line = re.sub(r"(?:…\s*)+", "… ", " ".join(text.split())).strip()
    return line if len(line) <= LINE else line[: LINE - 1].rstrip() + "…"


def words(t: Translator, kind: str, title: str, *, private: bool = False) -> str:
    """The one line of a notice. A private notice, or a kind Core does not know, names only
    what it is, never what it says."""
    if kind not in notices.KINDS:
        return t("notify.chat_generic")
    label = t(f"notify.{kind}")
    line = "" if private else safe(title)
    return f"{label}: {line}" if line else label


def address(rt: Runtime, note_id: str) -> str:
    """Opens the notice after sign-in, then what it is about."""
    return f"{rt.settings.public_url.rstrip('/')}/account/notifications/{note_id}/open"


_APPLICANT_ROUTES = {
    "applicant_interview": r"(?:/schedule)?",  # old confirmations included /schedule
    "applicant_interview_moved": r"(?:/schedule)?",
    "applicant_interview_pending": "/schedule",
    "applicant_offer": "/offer",
}


def _candidate_action(rt: Runtime, note: Notification) -> bool:
    """Only Kadr can direct its private applicant receipts to the separate careers app."""
    if note.product != "kadr" or not note.link or note.kind not in _APPLICANT_ROUTES:
        return False
    origin = rt.settings.kadr_careers_url.rstrip("/")
    if not origin:
        return False
    try:
        if form_source(origin) != origin:
            return False
        parts = urlsplit(origin)
    except ValueError:
        return False
    if parts.scheme != "https" and not (
        parts.scheme == "http"
        and parts.hostname in {"localhost", "127.0.0.1"}
        and rt.settings.env in {"test", "dev", "e2e"}
    ):
        return False
    return (
        re.fullmatch(
            re.escape(origin) + r"/(?:fa/)?p/[a-zA-Z0-9_-]{32}" + _APPLICANT_ROUTES[note.kind],
            note.link,
        )
        is not None
    )


async def notice_target(rt: Runtime, note: Notification) -> str | None:
    if note.superseded_at or (
        note.product == "kadr" and note.kind == "applicant_interview_cancelled"
    ):
        return None
    if _candidate_action(rt, note):
        return note.link
    return await onward(rt, note.link)


async def onward(rt: Runtime, link: str | None) -> str | None:
    """A notice's own link, if it leads to Core or to a registered product."""
    if not link:
        return None
    if link.startswith("/") and not link.startswith(("//", "/\\")):
        return link
    try:
        parts = urlsplit(link)
        found = (parts.scheme, parts.hostname, parts.port)
    except ValueError:
        return None
    registry = await rt.registry()
    known = [rt.settings.public_url, *(p.public_url for p in registry.products.values())]
    for base in known:
        own = urlsplit(base or "")
        if own.hostname and found == (own.scheme, own.hostname, own.port):
            return link if parts.username is None else None
    return None


async def copy(
    session: AsyncSession,
    rt: Runtime,
    *,
    user: User,
    pref: NotificationPreference | None,
    note: Notification,
    topic: str | None = None,
    private: bool = False,
    only: list[str] | None = None,
    approval_id: str | None = None,
    part: ChatPart | None = None,
    now: datetime,
) -> list[str]:
    """Send a notice on to the chats (and phone) the person chose for its kind."""
    from resana_core.services import chat_actions, comms

    about = topic or note.kind
    wanted = [c for c in notices.chosen(pref, about) if only is None or c in only]
    if not wanted:
        return []
    linked = await chats(session, user.id)
    places = {c: linked[c] for c in wanted if c in linked}
    if "sms" in wanted and user.phone and user.phone_verified_at and await _text_left(
        session, rt, user, now
    ):  # fmt: skip
        places["sms"] = user.phone
    t = Translator(user.locale)
    text = words(t, about, note.title, private=private)
    if part is not None and not private and (more := part.lines(t.locale)):
        text = f"{text}\n{more}"
    text = f"{text}\n{address(rt, note.id)}"
    whole = not private and safe(note.title) == " ".join(note.title.split())
    for channel, to in places.items():
        buttons = None
        if approval_id and channel in CHATS:
            buttons = await chat_actions.for_approval(
                session, user.id, approval_id, where=chat_actions.place(channel, to), whole=whole
            )
        elif part is not None and channel in CHATS:
            buttons = await part.offer(session, user.id, chat_actions.place(channel, to))
        await comms.enqueue(
            session,
            product="core",
            channel=channel,
            to=to,
            body=text,
            locale=user.locale,
            kind=note.kind[:40],
            buttons=buttons,
            retain_recipient=False,
            headers={CORE_BOT: "core"} if channel in CHATS else None,
            not_before=notices.hold_until(
                rt.settings, pref, user, "sms" if channel == "sms" else "messenger", about, now
            ),
            notification_id=note.id,
            recipient_ref=f"user:{user.id}",
        )
    return list(places)


async def _text_left(session: AsyncSession, rt: Runtime, user: User, now: datetime) -> bool:
    """Text messages cost money: they are off until the operator allows some a day."""
    most = rt.settings.notice_sms_per_day
    if most <= 0 or rt.sms is None:
        return False
    used = await session.scalar(
        select(func.count())
        .select_from(Message)
        .where(
            Message.recipient_ref == f"user:{user.id}",
            Message.product == "core",
            Message.channel == "sms",
            Message.created_at > now - timedelta(days=1),
        )
    )
    return (used or 0) < most


async def delivered(session: AsyncSession, provider: str, chat_id: str) -> None:
    for row in await _of_chat(session, provider, chat_id):
        row.last_sent_at = datetime.now(UTC)


async def refused(session: AsyncSession, provider: str, chat_id: str, exc: MessengerError) -> bool:
    """The messenger will not take messages for this chat: the person blocked the bot or deleted
    the chat. Marked once, and told in the app, which is the place that still works."""
    if exc.code != "bot_not_allowed" and "chat not found" not in str(exc).lower():
        return False
    for row in await _of_chat(session, provider, chat_id):
        if row.blocked_at is not None:
            continue
        row.blocked_at = datetime.now(UTC)
        user = await session.get(User, row.user_id)
        if user is None:
            continue
        t = Translator(user.locale)
        name = NAMES[provider][0 if t.locale == "fa" else 1]
        session.add(
            Notification(
                id=new_id("ntf"),
                org_id=None,
                user_id=user.id,
                product="core",
                kind="chat_blocked",
                title=t("notify.chat_blocked_title", name=name),
                body=t("notify.chat_blocked_body", name=name),
                link="/account/notifications#chats",
                created_at=row.blocked_at,
            )
        )
    return True


async def _of_chat(session: AsyncSession, provider: str, chat_id: str) -> list[PersonChat]:
    rows = await session.scalars(
        select(PersonChat).where(PersonChat.provider == provider, PersonChat.chat_id == chat_id)
    )
    return list(rows)


async def say(
    session: AsyncSession,
    provider: str,
    chat_id: str,
    text: str,
    buttons: list[list[dict[str, str]]] | None = None,
) -> None:
    """Queue Core's own words for a chat."""
    from resana_core.services import comms

    await comms.enqueue(
        session,
        product="core",
        channel=provider,
        to=chat_id,
        body=text,
        buttons=buttons,
        headers={CORE_BOT: "core"},
        retain_recipient=False,
    )


async def test(session: AsyncSession, rt: Runtime, *, user: User, provider: str) -> None:
    """One message now, so the answer on the page is what the messenger really said."""
    api = bot(rt, provider) if provider in CHATS else None
    if api is None:
        raise ProblemError(409, "not_connected", "this messenger is not connected to Resana yet")
    row = (await _rows(session, user.id)).get(provider)
    if row is None or row.chat_id is None:
        raise ProblemError(409, "not_linked", "link this chat first")
    try:
        await api.send(row.chat_id, Translator(user.locale)("notify.chat_test"))
    except MessengerError as exc:
        if exc.code == "bot_not_allowed" or "chat not found" in str(exc).lower():
            row.blocked_at = row.blocked_at or datetime.now(UTC)
            raise ProblemError(
                409,
                "chat_blocked",
                "the messenger refused: open the bot, press Start and link it again",
            ) from exc
        raise ProblemError(502, "unavailable", "the messenger did not answer; try again") from exc
    row.blocked_at, row.last_sent_at = None, datetime.now(UTC)


# ---- linking -----------------------------------------------------------------------------------------


def hash_code(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


async def start_link(
    session: AsyncSession, rt: Runtime, *, user_id: str, provider: str
) -> dict[str, str]:
    """A one-time code, and the address that opens the bot with it."""
    api = bot(rt, provider) if provider in CHATS else None
    if api is None:
        raise ProblemError(409, "not_connected", "this messenger is not connected to Resana yet")
    try:
        name = (await api.me()).username
    except MessengerError as exc:
        raise ProblemError(502, "unavailable", "the messenger did not answer; try again") from exc
    code = secrets.token_urlsafe(18)
    row = await session.get(PersonChat, (user_id, provider))
    if row is None:
        row = PersonChat(user_id=user_id, provider=provider)
        session.add(row)
    row.code_hash, row.code_expires_at = hash_code(code), datetime.now(UTC) + CODE_FOR
    host = "t.me" if provider == "telegram" else "ble.ir"
    return {
        "code": code,
        "url": f"https://{host}/{name}?start={code}",
        "bot": name,
        "provider": provider,
    }


async def unlink(session: AsyncSession, *, user_id: str, provider: str) -> None:
    from resana_core.services import job_alerts

    row = await session.get(PersonChat, (user_id, provider))
    if row is not None:
        await session.delete(row)
    await job_alerts.leave(session, user_id=user_id, channel=provider)


async def take(session: AsyncSession, provider: str, update: dict[str, Any]) -> str | None:
    """One message to Core's bot: ``/start <code>`` links the chat, ``/stop`` unlinks it. Returns
    the answer to send, or None. Only private chats: a group would show notices to others."""
    message = update.get("message")
    chat = message.get("chat") if isinstance(message, dict) else None
    if not isinstance(chat, dict) or chat.get("type") != "private" or not chat.get("id"):
        return None
    said = str(message.get("text") or "").split() if isinstance(message, dict) else []
    chat_id = str(chat["id"])
    if said[:1] == ["/stop"]:
        people = [r.user_id for r in await _of_chat(session, provider, chat_id)]
        for user_id in people:
            await unlink(session, user_id=user_id, provider=provider)
        return "پیام‌های رسانا خاموش شد.\nResana messages are off." if people else None
    code = said[1] if len(said) == 2 and said[0] == "/start" else ""
    row = (
        await session.scalar(
            select(PersonChat)
            .where(
                PersonChat.provider == provider,
                PersonChat.code_hash == hash_code(code),
                PersonChat.code_expires_at > datetime.now(UTC),
            )
            .with_for_update()
        )
        if code
        else None
    )
    if row is None:
        return (
            "برای وصل کردن این گفت‌وگو، در رسانا از «اعلان‌ها» لینک جدید بگیرید.\n"
            "To link this chat, open a new link from Notifications in Resana."
        )
    row.chat_id, row.linked_at, row.blocked_at = chat_id, datetime.now(UTC), None
    row.code_hash = row.code_expires_at = None
    user = await session.get(User, row.user_id)
    if user is not None:
        await notices.begin_chat(session, user, provider)
    return (
        "این گفت‌وگو به حساب رسانای شما وصل شد. در «اعلان‌ها» انتخاب کنید چه چیزی اینجا بیاید. برای قطع: /stop\n"
        "Linked to your Resana account. Choose what arrives here in Notifications. Send /stop to end it."
    )


_OFFSETS: dict[str, int] = {}  # the provider keeps confirmed updates; a restart repeats none


async def poll(rt: Runtime) -> int:
    """Read Core's own bots. One leader runs this, so one reader per bot."""
    from resana_core.services import chat_commands, job_channels

    taken = 0
    for provider in CHATS:
        api = bot(rt, provider)
        if api is None:
            continue
        try:
            batch = await api.get_updates(_OFFSETS.get(provider, 0), hold=0)
        except MessengerError as exc:
            log.warning("person_chats.poll_failed", provider=provider, error=str(exc))
            continue
        for update in batch:
            async with rt.sessionmaker() as session, session.begin():
                about_channel = await job_channels.take(session, provider, update)
                answer = (
                    None
                    if about_channel
                    else await chat_commands.handle(session, rt, provider, update)
                )
                if answer and answer[1].text:
                    await say(session, provider, answer[0], answer[1].text, answer[1].buttons)
            if answer and answer[1].later is not None:
                done = await answer[1].later(rt)
                async with rt.sessionmaker() as session, session.begin():
                    await say(session, provider, answer[0], done.text, done.buttons)
            if isinstance(update.get("update_id"), int):
                _OFFSETS[provider] = update["update_id"] + 1
            taken += 1
            await asyncio.sleep(0)
    return taken
