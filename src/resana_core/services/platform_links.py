"""The outside services this Resana can use, with their true state: what is set, what is missing and
which products use it. A test asks the service itself; it messages nobody, except an e-mail to the
person who asked, and spends no text message."""

import json
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core.errors import ProblemError, conflict, not_found
from resana_core.models import Connection, ExternalPost, JobFeed, Message, Product, User
from resana_core.providers import job_sources
from resana_core.providers.mail import MailError, OutgoingMail
from resana_core.providers.messengers import BotApi, EitaaApi, IncomingWebhook, MessengerError
from resana_core.providers.sms import SmsError
from resana_core.services import connectors, google_links, job_search, person_chats

if TYPE_CHECKING:
    from resana_core.runtime import Runtime

WINDOW = timedelta(days=30)
LABELS = {
    "email": ("E-mail", "ایمیل"),
    "sms": ("Text messages", "پیامک"),
    "telegram": ("Telegram bot of Resana", "بات تلگرام رسانا"),
    "bale": ("Bale bot of Resana", "بات بلهٔ رسانا"),
    "google": ("Sign-in with Google", "ورود با گوگل"),
    "microsoft": ("Sign-in with Microsoft", "ورود با مایکروسافت"),
    "google_calendar": ("Google Calendar and Meet", "تقویم گوگل و گوگل میت"),
    "zoom": ("Zoom", "زوم"),
    "jitsi": ("Jitsi", "جیتسی"),
    "payment": ("Zarinpal payments", "پرداخت زرین‌پال"),
}
# what the operator of this Resana sets; a manager cannot, so the page says whom to ask
SETTINGS = {
    "email": ("CORE_SMTP_HOST", "CORE_MAIL_FROM"),
    "sms": ("CORE_SMS_PROVIDER", "CORE_SMS_API_KEY"),
    "telegram": ('CORE_BOT_TOKENS {"core:telegram": …}',),
    "bale": ('CORE_BOT_TOKENS {"core:bale": …}',),
    "google": ("CORE_GOOGLE_CLIENT_ID", "CORE_GOOGLE_CLIENT_SECRET"),
    "microsoft": ("CORE_MICROSOFT_CLIENT_ID", "CORE_MICROSOFT_CLIENT_SECRET"),
    "google_calendar": ("CORE_GOOGLE_CALENDAR_CLIENT_ID", "CORE_GOOGLE_CALENDAR_CLIENT_SECRET"),
    "zoom": ("CORE_ZOOM_ACCOUNTS",),
    "payment": ("CORE_ZARINPAL_MERCHANT_ID",),
}
# a product uses a service when its manifest asks for one of these
USES = {
    "email": ("core.messages:write", "core.notifications:write"),
    "sms": ("core.messages:write", "core.notifications:write"),
    "telegram": ("core.notifications:write",),
    "bale": ("core.notifications:write",),
    "payment": ("core.billing:write",),
}
MEETINGS = ("google_calendar", "zoom", "jitsi")
TESTS = ("email", "sms", "telegram", "bale", "google", "microsoft")


def _set(rt: Runtime, org_id: str) -> dict[str, bool]:
    s = rt.settings
    login = s.identity_providers()
    return {
        "email": rt.mailer.configured,
        "sms": rt.sms is not None,
        "telegram": person_chats.bot(rt, "telegram") is not None,
        "bale": person_chats.bot(rt, "bale") is not None,
        "google": "google" in login,
        "microsoft": "microsoft" in login,
        "google_calendar": google_links.configured(rt),
        "zoom": org_id in s.zoom_accounts,
        "jitsi": True,  # Vaght makes a room address; there is no account and no key
        "payment": bool(s.zarinpal_merchant_id and s.zarinpal_merchant_id.get_secret_value()),
    }


async def overview(
    session: AsyncSession, rt: Runtime, org_id: str, installed: set[str]
) -> list[dict[str, Any]]:
    manifests = await session.execute(
        select(Product.id, Product.manifest).where(Product.id.in_(installed))
    )
    asks = {product: json.dumps(manifest) for product, manifest in manifests}
    since = datetime.now(UTC) - WINDOW
    good = func.max(Message.delivered_at).filter(Message.status == "delivered")
    bad = func.max(Message.created_at).filter(Message.status == "failed")
    seen = {
        channel: (ok, no)
        for channel, ok, no in await session.execute(
            select(Message.channel, good, bad)
            .where(
                Message.org_id == org_id,
                Message.direction == "outbound",
                Message.created_at >= since,
            )
            .group_by(Message.channel)
        )
    }
    out = []
    for name, on in _set(rt, org_id).items():
        ok, no = seen.get(name, (None, None))
        users = sorted(
            p for p, text in asks.items() if any(f'"{s}"' in text for s in USES.get(name, ()))
        )
        if name in MEETINGS and "vaght" in installed:
            users = ["vaght"]
        out.append(
            {
                "name": name,
                "label": LABELS[name],
                "state": "not_connected"
                if not on
                else "failing"
                if no and (not ok or no > ok)
                else "on",
                "products": users,
                "last_ok": ok,
                "last_failed": no,
                "needs": () if on else SETTINGS.get(name, ()),
                "test": on and name in TESTS,
            }
        )
    return out


def check_state(row: Connection) -> str:
    """Only stable provider codes may determine a recommendation. Keep legacy text private."""
    if row.last_error in ("bot_not_admin", "bot_not_allowed"):
        return "permission"
    if row.last_error == "invalid_token":
        return "credentials"
    if row.last_error in ("no_answer", "provider_error"):
        return "outage"
    if row.status != "active":
        return "check"
    return "ready" if row.verified_at else "unverified"


async def missing_agreements(session: AsyncSession, rt: Runtime) -> list[dict[str, Any]]:
    """Only shared public feeds. Never read an individual's query or employer-board key."""
    missing = [
        source
        for source in job_sources.SOURCES.values()
        if source.agreement and job_search.off(rt, source.id) == "needs_agreement"
    ]
    if not missing:
        return []
    last = dict(
        (
            await session.execute(
                select(JobFeed.source, JobFeed.fetched_at).where(
                    JobFeed.source.in_([s.id for s in missing]), JobFeed.key == ""
                )
            )
        ).all()
    )
    return [{"en": s.en, "fa": s.fa, "terms": s.terms, "last": last.get(s.id)} for s in missing]


async def channels(session: AsyncSession, org_id: str) -> dict[str, tuple[Any, Any]]:
    """When a post to each connected channel last went out, and last failed."""
    good = func.max(ExternalPost.updated_at).filter(ExternalPost.status == "published")
    bad = func.max(ExternalPost.updated_at).filter(ExternalPost.status == "failed")
    rows = await session.execute(
        select(ExternalPost.connection_id, good, bad)
        .where(ExternalPost.org_id == org_id)
        .group_by(ExternalPost.connection_id)
    )
    return {connection: (ok, no) for connection, ok, no in rows}


async def test(
    session: AsyncSession, rt: Runtime, *, org_id: str, name: str, actor: User
) -> dict[str, Any]:
    """Ask the service now. The answer is what it said, or why it could not be asked."""
    if name.startswith("conn_"):
        return await _channel(session, rt, org_id, name)
    if name not in TESTS:
        raise not_found("connection")
    if not _set(rt, org_id)[name]:
        raise conflict("this service is not connected")
    if name in person_chats.CHATS:
        api = person_chats.bot(rt, name)
        assert api is not None  # noqa: S101 (_set just said so)
        try:
            me = await api.me()
        except MessengerError as exc:
            raise ProblemError(502, f"provider_{exc.code}", str(exc)) from exc
        return {"ok": True, "detail": f"@{me.username}"}
    if name == "email":
        fa = actor.locale == "fa"
        words = (
            ("آزمایش ایمیل رسانا", "این پیام نشان می‌دهد ارسال ایمیل کار می‌کند.")
            if fa
            else ("Resana e-mail test", "This message shows that sending e-mail works.")
        )
        try:
            await rt.mailer.send(OutgoingMail(to=actor.email, subject=words[0], text=words[1]))
        except MailError as exc:
            raise ProblemError(
                502, "provider_error", "the mail server refused the message"
            ) from exc
        return {"ok": True, "detail": actor.email}
    if name == "sms":
        assert rt.sms is not None  # noqa: S101 (_set just said so)
        ask = getattr(rt.sms, "credit", None)
        if ask is None:
            raise conflict("this text message provider cannot be asked without sending")
        try:
            return {"ok": True, "detail": str(await ask())}
        except SmsError as exc:
            raise ProblemError(502, "provider_error", str(exc)) from exc
    issuer = (rt.settings.identity_providers()[name].issuer or "").rstrip("/")
    try:
        res = await rt.http.get(f"{issuer}/.well-known/openid-configuration", timeout=10)
        res.raise_for_status()
    except httpx.HTTPError as exc:
        raise ProblemError(502, "provider_error", "the sign-in service did not answer") from exc
    return {"ok": True, "detail": issuer}


async def _channel(
    session: AsyncSession, rt: Runtime, org_id: str, connection_id: str
) -> dict[str, Any]:
    """The channel's own check, the one made when it was connected: nothing is posted."""
    row = await session.get(Connection, connection_id)
    if (
        row is None
        or row.org_id != org_id
        or row.user_id is not None
        or row.revoked_at is not None
        or row.provider not in connectors.MESSENGERS
    ):
        raise not_found("connection")
    try:
        api = connectors.bot_api(rt, row)
        if row.kind == connectors.BOT_KIND and isinstance(api, BotApi):
            detail = f"@{(await api.me()).username}"
        else:
            chat = row.display_name if row.provider in connectors.HOOKS else row.config["chat_id"]
            assert isinstance(api, BotApi | EitaaApi | IncomingWebhook)  # noqa: S101
            detail = (await api.verify(str(chat))).title
    except MessengerError as exc:
        await connectors.mark_broken(rt, row, exc, "core")
        raise ProblemError(502, f"provider_{exc.code}", str(exc)) from exc
    if row.status == "error":
        row.status = "active"
    row.last_error = None
    row.verified_at = datetime.now(UTC)
    return {"ok": True, "detail": detail}
