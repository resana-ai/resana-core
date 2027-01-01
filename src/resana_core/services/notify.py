"""``POST /notifications``: one call that reaches a person in-app and on email, SMS or a messenger.

Two request shapes meet here. Kadr sends rendered copy for signed-up users (``user_ids``,
``kind``, ``title``, ``body``, ``link``). Fori, Moaref, Pazira and Ahanroba send a ``recipient``
(a user, or a phone/email/chat of someone without an account), a ``template`` and its ``data``,
and the ``channels`` to use. Copy comes from the template the product declares in its manifest
(``notifications:``); without one Core uses ``data.title``/``data.text`` and finally a generic
Core string, so a product never has to ship copy to send a plain text.
"""

from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from jinja2 import pass_context
from jinja2.runtime import Context
from jinja2.sandbox import SandboxedEnvironment
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core.errors import ProblemError, invalid
from resana_core.i18n import Translator
from resana_core.kit.ids import new_id
from resana_core.kit.text import to_ascii_digits
from resana_core.models import Notification, NotificationPreference, Product, User
from resana_core.runtime import Runtime
from resana_core.services import bot_replies, comms, notices, person_chats
from resana_core.templating import EmailContent

IN_APP_NAMES = frozenset({"in_app", "inapp", "push"})
_text_env = SandboxedEnvironment(autoescape=False)
_WHERE = "_resana_render"  # the recipient's locale and time zone, for the date filters


def channel_name(raw: str) -> str:
    value = raw.strip().lower()
    return "in_app" if value in IN_APP_NAMES else value


def _when(value: Any, zone: ZoneInfo) -> date | datetime | None:
    """A date or a moment from what a product put in ``data``: an ISO 8601 date
    (``2026-12-08``) or date-time (``2026-12-08T10:30:00Z``; without an offset it is the
    recipient's local time)."""
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=zone)
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    try:
        if len(raw) == 10:
            return date.fromisoformat(raw)
        moment = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=zone)


def _where(context: Context) -> tuple[Translator, str]:
    where = context.get(_WHERE) or {}
    return Translator(str(where.get("locale") or "en")), str(where.get("tz") or "Asia/Tehran")


@pass_context
def _date(context: Context, value: Any) -> str:
    """``{{ starts_on | date }}``: ``۱۸ آذر ۱۴۰۵`` (Jalali) in Persian, ``December 8, 2026`` in
    English. A value that is not a date is printed as it is."""
    t, tz = _where(context)
    when = _when(value, ZoneInfo(tz))
    return "" if value is None else str(value) if when is None else t.date(when, tz)


@pass_context
def _datetime(context: Context, value: Any) -> str:
    """``{{ starts_at | datetime }}``: the date as ``date`` prints it and the recipient's local
    time (``۱۸ آذر ۱۴۰۵، ۱۴:۰۰``, ``December 8, 2026, 14:00``)."""
    t, tz = _where(context)
    when = _when(value, ZoneInfo(tz))
    if when is None:
        return "" if value is None else str(value)
    return t.datetime(when, tz) if isinstance(when, datetime) else t.date(when, tz)


_text_env.filters["date"] = _date
_text_env.filters["datetime"] = _datetime


def _zone(name: str | None, default: str) -> str:
    try:
        ZoneInfo(name or default)
    except ZoneInfoNotFoundError, ValueError:
        return default
    return name or default


def render_text(
    template: str, data: dict[str, Any], *, locale: str = "en", tz: str = "Asia/Tehran"
) -> str:
    """A product's template, sandboxed, with the recipient's ``locale`` and ``tz`` for the
    ``date`` and ``datetime`` filters."""
    where = {"locale": locale, "tz": tz}
    return _text_env.from_string(template).render(**data, **{_WHERE: where}).strip()


def quiet_until(now: datetime, window: str, tz: str) -> datetime | None:
    """The end of the quiet window (``"22:00-08:00"``) in ``tz`` when ``now`` falls inside it."""
    try:
        start_raw, end_raw = to_ascii_digits(window).split("-", 1)
        start, end = time.fromisoformat(start_raw.strip()), time.fromisoformat(end_raw.strip())
        zone = ZoneInfo(tz)
    except ValueError, KeyError:
        return None
    local = now.astimezone(zone)
    clock = local.time()
    inside = (start <= clock or clock < end) if start > end else (start <= clock < end)
    if not inside:
        return None
    day = local.date() if clock < end else local.date() + timedelta(days=1)
    # In the second occurrence of a repeated hour, the first end has already passed.
    fold = local.fold if day == local.date() else 0
    return datetime.combine(day, end, tzinfo=zone).replace(fold=fold).astimezone(UTC)


async def _template(session: AsyncSession, product: str, name: str | None) -> dict[str, Any]:
    if not name:
        return {}
    meta = await session.get(Product, product)
    declared: dict[str, Any] = (
        dict((meta.manifest or {}).get("notifications") or {}) if meta else {}
    )
    short = name.removeprefix(f"{product}.")
    return dict(declared.get(name) or declared.get(short) or {})


def _copy(
    spec: dict[str, Any],
    data: dict[str, Any],
    locale: str,
    *,
    product: str,
    template: str | None,
    org_name: str | None = None,
    tz: str = "Asia/Tehran",
) -> tuple[str, str | None, str | None]:
    t = Translator(locale)
    values = {**data, "product": product}
    if org_name is not None:
        values["org_name"] = org_name  # Core's name for the org, in the recipient's language

    def pick(field: str) -> str | None:
        raw = spec.get(field)
        if isinstance(raw, dict):
            chosen = raw.get(t.locale) or raw.get("en") or raw.get("fa")
            return render_text(str(chosen), values, locale=t.locale, tz=tz) if chosen else None
        return None

    title = pick("title") or data.get("title") or data.get("subject")
    body = pick("body") or data.get("text") or data.get("body") or data.get("message")
    link = spec.get("link") or data.get("link") or data.get("url")
    if link:
        link = render_text(str(link), values, locale=t.locale, tz=tz)
    if not title:
        title = t("notify.generic_title", product=product, template=template or "")
    return str(title), (str(body) if body else None), (str(link) if link else None)


async def send(
    session: AsyncSession,
    rt: Runtime,
    *,
    product: str,
    org_id: str | None,
    recipient: dict[str, Any],
    template: str | None,
    data: dict[str, Any],
    channels: list[str],
    respect_quiet_hours: bool = True,
    kind: str | None = None,
    failover: bool = False,
    connection_id: str | None = None,
    topic: str | None = None,
) -> dict[str, Any]:
    """One notification to one person. ``channels`` all go out at once; with ``failover`` the
    channels other than ``in_app`` are tried in their order instead, the next only when the one
    before it fails, and ``core.message.failed`` comes once every one has (with ``attempts``).
    ``topic`` is the kind in the person's settings the notice falls under (``notices.KINDS``) when
    its own ``kind`` is the product's word for it."""
    spec = await _template(session, product, template)
    user: User | None = None
    if recipient.get("user_id"):
        user = await session.get(User, str(recipient["user_id"]).removeprefix("user:"))
        if user is None or user.disabled_at is not None:
            raise ProblemError(404, "not_found", "recipient user not found")
    locale = str(recipient.get("locale") or (user.locale if user else rt.settings.default_locale))
    tz = _zone(user.timezone if user else None, rt.settings.time_zone)
    org_name = await comms.org_name(session, org_id, Translator(locale).locale)
    title, body, link = _copy(
        spec, data, locale, product=product, template=template, org_name=org_name, tz=tz
    )
    text = "\n".join(part for part in (body or title, link) if part)
    note_kind = (kind or spec.get("kind") or template or "notice")[:60]
    about = notices.topic(topic, note_kind)
    wanted = [channel_name(c) for c in channels] or ["in_app"]
    deliveries: list[dict[str, Any]] = []
    later = (
        quiet_until(datetime.now(UTC), rt.settings.quiet_hours, tz)
        if respect_quiet_hours and rt.settings.quiet_hours
        else None
    )
    first_id: str | None = None
    notification_id = new_id("ntf")
    recipient_ref = f"user:{user.id}" if user else (str(recipient.get("ref") or "")[:120] or None)
    rank = 0  # place in the failover chain of the next outward channel
    pref = await session.get(NotificationPreference, user.id) if user else None
    now = datetime.now(UTC)

    def wait_for(channel: str) -> datetime | None:
        """The later of the platform's quiet hours and the person's own."""
        if user is None or not respect_quiet_hours:
            return later if channel != "email" else None
        family = "messenger" if channel in comms.MESSENGERS else channel
        own = notices.quiet_end(pref, user, family, about, now)
        both = [m for m in (own, later if channel != "email" else None) if m]
        return max(both) if both else None

    for channel in dict.fromkeys(wanted):
        if channel == "in_app":
            if user is None:
                deliveries.append({"channel": channel, "status": "skipped", "reason": "no_user"})
                continue
            note = Notification(
                id=notification_id,
                org_id=org_id,
                user_id=user.id,
                product=product,
                kind=note_kind,
                title=title,
                body=body,
                link=link,
                created_at=datetime.now(UTC),
            )
            session.add(note)
            if not failover:
                asked = {channel_name(c) for c in channels}  # those go out below
                also = [c for c in notices.chosen(pref, about) if c not in asked]
                if also:
                    await person_chats.copy(
                        session,
                        rt,
                        user=user,
                        pref=pref,
                        note=note,
                        topic=about,
                        only=also,
                        now=now,
                    )
            first_id = first_id or note.id
            deliveries.append({"channel": channel, "status": "accepted", "id": note.id})
            continue
        if channel not in comms.CHANNELS:
            raise invalid(f"unsupported channel {channel}", field="channels")
        address = _address(channel, recipient, user)
        own_chat = False
        if not address and user is not None and channel in comms.MESSENGERS:
            # the person's own chat with Core's bot, if they linked it and chose this kind
            if channel in notices.chosen(pref, about):
                address = (await person_chats.chats(session, user.id)).get(channel)
            own_chat = address is not None
            if not own_chat:
                deliveries.append({"channel": channel, "status": "skipped", "reason": "not_linked"})
                continue
        if not address:
            deliveries.append({"channel": channel, "status": "skipped", "reason": "no_address"})
            continue
        chain: dict[str, Any] = {"notification_id": notification_id, "recipient_ref": recipient_ref}
        if failover:
            chain |= {"failover_rank": rank, "standby": rank > 0}
            rank += 1
        if channel == "email":
            t = Translator(locale)
            message = await comms.send_platform_email(
                session,
                rt,
                to=address,
                name=user.name if user else None,
                locale=locale,
                org_id=org_id,
                content=EmailContent(
                    subject=title,
                    heading=title,
                    paragraphs=[body] if body else [],
                    button=(t("email.notification.open"), link) if link else None,
                    footnote=t("email.notification.footnote"),
                    org_name=org_name,
                ),
                product=product,  # the product's notice, not Core's: its events go to it
                kind=note_kind[:40],
                not_before=wait_for(channel),
                **chain,
            )
        else:
            words = text
            if own_chat:
                t = Translator(locale)
                inbox = f"{rt.settings.public_url.rstrip('/')}/account/notifications"
                where = person_chats.address(rt, notification_id) if "in_app" in wanted else inbox
                words = f"{person_chats.words(t, about, title)}\n{where}"
                chain |= {"headers": {person_chats.CORE_BOT: "core"}, "retain_recipient": False}
            elif channel in comms.MESSENGERS and product == "core":
                chain["headers"] = {person_chats.CORE_BOT: "core"}
            elif channel in comms.MESSENGERS and connection_id:
                # the same rule as POST /messages: the org's bot, to a chat it may write to
                await bot_replies.sending_connection(
                    session,
                    connection_id,
                    org_id=org_id,
                    product=product,
                    channel=channel,
                    chat=address,
                    field="connection_id",
                )
                chain["connection_id"] = connection_id
            message = await comms.enqueue(
                session,
                product=product,
                channel=channel,
                to=address,
                body=words,
                org_id=org_id,
                locale=locale,
                kind=note_kind[:40],
                not_before=wait_for(channel),
                **chain,
            )
        first_id = first_id or message.id
        status = "standby" if message.status == "standby" else "accepted"
        deliveries.append({"channel": channel, "status": status, "id": message.id})
    accepted = sum(1 for d in deliveries if d["status"] in ("accepted", "standby"))
    if not accepted:
        raise ProblemError(
            422,
            "undeliverable",
            "none of the channels has an address for this recipient",
            deliveries=deliveries,
        )
    await session.flush()
    return {
        "id": first_id,
        "notification_id": notification_id,
        "accepted": accepted,
        "deliveries": deliveries,
    }


def _address(channel: str, recipient: dict[str, Any], user: User | None) -> str | None:
    if channel == "email":
        if recipient.get("email"):
            return str(recipient["email"])
        return user.email if user is not None and user.email_verified_at is not None else None
    if channel == "sms":
        if recipient.get("phone"):
            return str(recipient["phone"])
        return user.phone if user is not None and user.phone_verified_at is not None else None
    return str(recipient["chat_id"]) if recipient.get("chat_id") else None
