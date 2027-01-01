"""How a person wants to be reached: right away, in one summary or only in the inbox, and the
hours in which nothing may disturb them. ``comms.notify_users`` and ``notify.send`` ask here."""

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core.errors import invalid
from resana_core.i18n import Translator
from resana_core.kit.text import to_ascii_digits
from resana_core.models import Notification, NotificationPreference, User
from resana_core.services.schedule import CLOCK, next_after

if TYPE_CHECKING:
    from resana_core.runtime import Runtime
    from resana_core.settings import Settings

KINDS = (
    "approval_requested",
    "mention",
    "offer_decision",
    "interview_assigned",
    "candidate_step",
    "application_received",
    "automation",
    "agent_run",
    "message",
    "job_match",
    "deadline",
    "learning",
)
MODES = ("inbox", "now", "digest")
CHANNELS = ("email", "sms", "messenger")
CHATS = ("telegram", "bale")
# ticked when a chat is linked: what waits for the person themselves
CHAT_START = (
    "approval_requested",
    "interview_assigned",
    "offer_decision",
    "candidate_step",
    "message",
    "job_match",
    "deadline",
)
DIGESTS = {"daily": ["sat", "sun", "mon", "tue", "wed", "thu", "fri"], "weekly": ["sat"]}
IN_DIGEST = 40


def quiet_end(
    pref: NotificationPreference | None, user: User, channel: str, kind: str, now: datetime
) -> datetime | None:
    """When the person's quiet hours let this through; None when nothing holds it back."""
    from resana_core.services.notify import quiet_until

    rules = (pref.quiet_hours if pref else None) or {}
    if not rules.get("from") or not rules.get("to"):
        return None
    if channel not in rules.get("channels", CHANNELS) or kind in rules.get("always", ()):
        return None
    return quiet_until(now, f"{rules['from']}-{rules['to']}", user.timezone)


def mode(pref: NotificationPreference | None, kind: str) -> str:
    from resana_core.services.comms import DEFAULT_EMAIL_KINDS

    if pref is None:
        return "now" if kind in DEFAULT_EMAIL_KINDS else "inbox"
    if kind not in pref.email_kinds:
        return "inbox"
    return "digest" if pref.digest != "off" and kind in pref.digest_kinds else "now"


def hold_until(
    settings: Settings,
    pref: NotificationPreference | None,
    user: User,
    channel: str,
    kind: str,
    now: datetime,
) -> datetime | None:
    """For a copy to the person's own chat or phone: their quiet hours, or the platform's when
    they set none."""
    from resana_core.services.notify import quiet_until

    if pref is not None and pref.quiet_hours:
        return quiet_end(pref, user, channel, kind, now)
    return quiet_until(now, settings.quiet_hours, user.timezone) if settings.quiet_hours else None


def topic(named: str | None, kind: str) -> str:
    """The kind in a person's settings a notice falls under: the one the product named, else its
    own ``kind``."""
    if named is not None and named not in KINDS:
        raise invalid("topic is one of the notice kinds", field="topic", allowed=list(KINDS))
    return named or kind


def chosen(pref: NotificationPreference | None, kind: str) -> list[str]:
    """The person's own chats and phone that get notices of ``kind``."""
    ticked = (pref.chat_kinds if pref else None) or {}
    return [c for c in (*CHATS, "sms") if kind in ticked.get(c, ())]


async def _row(session: AsyncSession, user_id: str) -> NotificationPreference:
    """The person's settings, made with today's defaults when they never saved any."""
    from resana_core.services.comms import DEFAULT_EMAIL_KINDS

    pref = await session.get(NotificationPreference, user_id, with_for_update=True)
    if pref is None:
        pref = NotificationPreference(
            user_id=user_id,
            email_kinds=list(DEFAULT_EMAIL_KINDS),
            digest="off",
            digest_at="08:00",
            digest_kinds=[],
            quiet_hours={},
            chat_kinds={},
            updated_at=datetime.now(UTC),
        )
        session.add(pref)
    return pref


async def begin_chat(session: AsyncSession, user: User, provider: str) -> None:
    """A chat linked for the first time starts with the kinds in ``CHAT_START``; a choice the
    person made before stays."""
    pref = await _row(session, user.id)
    if provider not in pref.chat_kinds:
        pref.chat_kinds = {**pref.chat_kinds, provider: list(CHAT_START)}


def view(pref: NotificationPreference | None) -> dict[str, Any]:
    quiet = (pref.quiet_hours if pref else None) or {}
    return {
        "modes": {kind: mode(pref, kind) for kind in KINDS},
        "chats": {
            c: list(((pref.chat_kinds if pref else None) or {}).get(c, ())) for c in (*CHATS, "sms")
        },
        "digest": pref.digest if pref else "off",
        "digest_at": pref.digest_at if pref else "08:00",
        "quiet_hours": {
            "from": quiet.get("from") or "",
            "to": quiet.get("to") or "",
            "channels": quiet.get("channels", list(CHANNELS)),
            "always": quiet.get("always", []),
        },
    }


async def save(session: AsyncSession, user: User, raw: dict[str, Any]) -> NotificationPreference:
    modes = {k: str(v) for k, v in (raw.get("modes") or {}).items()}
    if set(modes) - set(KINDS) or set(modes.values()) - set(MODES):
        raise invalid("unknown notice kind or mode", field="modes")
    digest = str(raw.get("digest") or "off")
    at = to_ascii_digits(str(raw.get("digest_at") or "08:00"))
    if digest not in ("off", *DIGESTS) or not CLOCK.fullmatch(at):
        raise invalid("choose off, daily or weekly and a time", field="digest")
    waiting = [k for k in KINDS if modes.get(k) == "digest"]
    if waiting and digest == "off":
        raise invalid("choose when the summary is sent", field="digest")
    quiet_raw = raw.get("quiet_hours") or {}
    quiet: dict[str, Any] = {}
    if not isinstance(quiet_raw, dict):
        raise invalid("quiet hours need a start and an end", field="quiet_hours")
    if quiet_raw.get("from") or quiet_raw.get("to"):
        start = to_ascii_digits(str(quiet_raw.get("from") or ""))
        end = to_ascii_digits(str(quiet_raw.get("to") or ""))
        if not CLOCK.fullmatch(start) or not CLOCK.fullmatch(end) or start == end:
            raise invalid("quiet hours need a start and a different end", field="quiet_hours")
        selected = quiet_raw.get("channels", list(CHANNELS))
        excepted = quiet_raw.get("always", [])
        if not isinstance(selected, list) or not isinstance(excepted, list):
            raise invalid(
                "choose quiet channels and exceptions from the lists", field="quiet_hours"
            )
        channels = [c for c in CHANNELS if c in selected]
        always = [k for k in KINDS if k in excepted]
        quiet = {"from": start, "to": end, "channels": channels, "always": always}
    now = datetime.now(UTC)
    pref = await _row(session, user.id)
    if raw.get("chats") is not None:
        ticked = {str(c): [str(k) for k in kinds] for c, kinds in raw["chats"].items()}
        if set(ticked) - {*CHATS, "sms"} or {k for ks in ticked.values() for k in ks} - set(KINDS):
            raise invalid("unknown notice kind or chat", field="chats")
        pref.chat_kinds = {
            **pref.chat_kinds,
            **{c: [k for k in KINDS if k in kinds] for c, kinds in ticked.items()},
        }
    pref.email_kinds = [k for k in KINDS if modes.get(k) in ("now", "digest")]
    pref.digest_kinds = waiting
    pref.digest, pref.digest_at, pref.quiet_hours, pref.updated_at = digest, at, quiet, now
    pref.next_digest_at = (
        next_after({"days": DIGESTS[digest], "at": at}, now, user.timezone)
        if digest != "off"
        else None
    )
    return pref


async def tick(rt: Runtime, *, limit: int = 50) -> int:
    """Send the summaries that are due: every held notice once, in one e-mail."""
    from resana_core.services import comms
    from resana_core.templating import EmailContent

    now = datetime.now(UTC)
    async with rt.sessionmaker() as session, session.begin():
        due = (
            await session.scalars(
                select(NotificationPreference)
                .where(NotificationPreference.next_digest_at <= now)
                .order_by(NotificationPreference.next_digest_at)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
        ).all()
        for pref in due:
            user = await session.get(User, pref.user_id)
            if user is None or user.disabled_at is not None or pref.digest not in DIGESTS:
                pref.next_digest_at = None
                continue
            pref.next_digest_at = next_after(
                {"days": DIGESTS[pref.digest], "at": pref.digest_at}, now, user.timezone
            )
            held = (
                await session.scalars(
                    select(Notification)
                    .where(
                        Notification.user_id == user.id,
                        Notification.in_digest.is_(True),
                        Notification.superseded_at.is_(None),
                        Notification.emailed_at.is_(None),
                        Notification.created_at >= now - timedelta(days=14),
                    )
                    .order_by(Notification.created_at.desc())
                )
            ).all()
            unread = [n for n in held if n.read_at is None]
            for note in held:
                note.in_digest = False
                note.emailed_at = now if note.read_at is None else None
            if not unread or user.email_verified_at is None:
                continue
            t = Translator(user.locale)
            heading = t("notify.digest_title", count=t.num(len(unread)))
            lines = [n.title for n in unread[:IN_DIGEST]]
            if len(unread) > IN_DIGEST:
                lines.append(t("notify.digest_more", count=t.num(len(unread) - IN_DIGEST)))
            await comms.send_platform_email(
                session,
                rt,
                to=user.email,
                name=user.name,
                locale=user.locale,
                content=EmailContent(
                    subject=heading,
                    heading=heading,
                    paragraphs=lines,
                    button=(
                        t("email.notification.open"),
                        f"{rt.settings.public_url.rstrip('/')}/account/notifications?unread=1",
                    ),
                    footnote=t("email.notification.footnote"),
                ),
                kind="digest",
            )
        return len(due)
