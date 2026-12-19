"""Personal Google Calendar grants for Vaght. Tokens never pass through a product."""

import hmac
import json
import time
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core import audit, crypto, outbox
from resana_core.errors import ProblemError, forbidden, invalid, not_found
from resana_core.kit.ids import new_id
from resana_core.models import Connection, Org, Product, User
from resana_core.providers import google_calendar
from resana_core.runtime import Runtime
from resana_core.services import federation, installs, orgs

KIND = "google_calendar"
BUSY = "https://www.googleapis.com/auth/calendar.freebusy"
WRITE = "https://www.googleapis.com/auth/calendar.events.owned"
AUTHORIZE = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"  # noqa: S105
CALLBACK = "/calendar/google/callback"
LIFETIME = timedelta(minutes=10)


def configured(rt: Runtime) -> bool:
    s = rt.settings
    return bool(
        s.google_calendar_client_id
        and s.google_calendar_client_secret
        and s.google_calendar_client_secret.get_secret_value()
    )


def require_config(rt: Runtime) -> None:
    if not configured(rt):
        raise ProblemError(503, "calendar_unconfigured", "Configure Google Calendar on Core first")


async def destination(session: AsyncSession, value: str | None) -> str:
    product = await session.get(Product, "vaght")
    if not product or not product.app_url:
        raise not_found("vaght")
    origin = product.app_url.rstrip("/")
    paths = ("/app/calendars", "/fa/app/calendars", "/en/app/calendars")
    if not value:
        return origin + paths[0]
    if value in paths:
        return origin + value
    if value in (origin + p for p in paths):
        return value
    raise invalid("use the configured Vaght calendar page", field="return_to")


def _status(link: Connection) -> str:
    """The connection list and the consent callback share the same expiry boundary."""
    if link.status == "pending" and link.created_at + LIFETIME <= datetime.now(UTC):
        return "expired"
    return link.status


def view(link: Connection) -> dict[str, Any]:
    return {
        "id": link.id,
        "user_id": link.user_id,
        "provider": "google",
        "kind": KIND,
        "display_name": link.display_name,
        "personal": True,
        "status": _status(link),
        "scope_level": link.config["level"],
    }


async def start(
    session: AsyncSession,
    rt: Runtime,
    *,
    org_id: str,
    user: User,
    scopes: list[str],
    return_to: str | None,
) -> dict[str, Any]:
    require_config(rt)
    if not await installs.installed(session, org_id, "vaght"):
        raise forbidden()
    if set(scopes) not in ({BUSY}, {BUSY, WRITE}):
        raise invalid("request free/busy and optionally events on owned calendars", field="scopes")
    link = Connection(
        id=new_id("conn"),
        org_id=org_id,
        user_id=user.id,
        provider="google",
        kind=KIND,
        status="pending",
        display_name="Google Calendar",
        config={
            "level": "events" if WRITE in scopes else "freebusy",
            "return_to": await destination(session, return_to),
        },
        created_by=user.id,
    )
    session.add(link)
    await session.flush()
    return {
        **view(link),
        "authorize_url": f"{rt.settings.public_url.rstrip('/')}/calendar/google/connect/{link.id}",
    }


async def owned(
    session: AsyncSession,
    *,
    user_id: str,
    connection_id: str,
    org_id: str | None = None,
    lock: bool = False,
) -> Connection:
    q = select(Connection).where(
        Connection.id == connection_id,
        Connection.provider == "google",
        Connection.kind == KIND,
        Connection.user_id == user_id,
        Connection.revoked_at.is_(None),
    )
    if org_id:
        q = q.where(Connection.org_id == org_id)
    link = await session.scalar(q.with_for_update() if lock else q)
    if not link:
        raise not_found("connection")
    return link


async def access(session: AsyncSession, link: Connection) -> None:
    org = await session.get(Org, link.org_id)
    user = await session.get(User, link.user_id)
    if (
        not org
        or org.deleted_at
        or not user
        or user.disabled_at
        or user.erased_at
        or not await orgs.role_of(session, link.org_id, user.id)
        or not await installs.installed(session, link.org_id, "vaght")
    ):
        raise not_found("connection")


def scopes_for(link: Connection) -> list[str]:
    return [BUSY, WRITE] if link.config["level"] == "events" else [BUSY]


def begin(rt: Runtime, link: Connection, session_id: str) -> str:
    require_config(rt)
    nonce = crypto.random_token()
    state = link.id + "." + nonce
    verifier = crypto.random_token(48)
    link.config = {**link.config, "check": crypto.token_hash(state + "|" + session_id)}
    link.secret_sealed = crypto.seal(verifier, purpose="calendar-pending", context=link.id)
    return (
        AUTHORIZE
        + "?"
        + urlencode(
            {
                "client_id": rt.settings.google_calendar_client_id,
                "redirect_uri": rt.settings.public_url.rstrip("/") + CALLBACK,
                "response_type": "code",
                "access_type": "offline",
                "prompt": "consent",
                "scope": " ".join(scopes_for(link)),
                "state": state,
                "code_challenge": federation.code_challenge(verifier),
                "code_challenge_method": "S256",
            }
        )
    )


def pending(link: Connection) -> None:
    if _status(link) != "pending":
        raise invalid("request a new Google Calendar connection")


async def _exchange(rt: Runtime, link: Connection, data: dict[str, str]) -> dict[str, Any]:
    require_config(rt)
    secret = rt.settings.google_calendar_client_secret
    if secret is None:
        raise ProblemError(503, "calendar_unconfigured", "Configure Google Calendar on Core first")
    try:
        response = await rt.http.post(
            TOKEN,
            data={
                **data,
                "client_id": rt.settings.google_calendar_client_id,
                "client_secret": secret.get_secret_value(),
            },
            timeout=12,
            follow_redirects=False,
        )
        result = response.json()
    except httpx.HTTPError, ValueError:
        raise ProblemError(503, "google_unavailable", "Could not reach Google Calendar") from None
    if not isinstance(result, dict):
        raise ProblemError(502, "google_response", "Invalid token response")
    if result.get("error") == "invalid_grant":
        raise ProblemError(409, "google_reconnect", "Reconnect Google Calendar")
    if (
        response.status_code != 200
        or not isinstance(result.get("access_token"), str)
        or not result["access_token"]
        or type(result.get("expires_in")) is not int
        or result["expires_in"] <= 0
    ):
        raise ProblemError(503, "google_token_failure", "Google could not complete the connection")
    if ("scope" in result or data.get("grant_type") == "authorization_code") and not set(
        scopes_for(link)
    ) <= set(str(result.get("scope", "")).split()):
        raise ProblemError(403, "google_scope_missing", "Grant all requested calendar permissions")
    refresh = result.get("refresh_token") or data.get("refresh_token")
    if not isinstance(refresh, str) or not refresh:
        raise ProblemError(409, "google_reconnect", "Reconnect with offline access")
    credentials = {
        "access": result["access_token"],
        "refresh": refresh,
        "expires": time.time() + result["expires_in"],
    }
    link.secret_sealed = crypto.seal(
        json.dumps(credentials), purpose="calendar-google", context=link.id
    )
    return credentials


async def complete(
    session: AsyncSession, rt: Runtime, *, user_id: str, session_id: str, state: str, code: str
) -> str:
    link = await owned(session, user_id=user_id, connection_id=state.partition(".")[0], lock=True)
    await access(session, link)
    pending(link)
    if not link.secret_sealed or not hmac.compare_digest(
        str(link.config.get("check", "")), crypto.token_hash(state + "|" + session_id)
    ):
        raise invalid("this calendar request belongs to another browser session")
    dest = await destination(session, link.config["return_to"])
    if not code:
        link.status = "revoked"
        link.revoked_at = datetime.now(UTC)
        link.secret_sealed = None
        return dest
    verifier = crypto.unseal(link.secret_sealed, purpose="calendar-pending", context=link.id)
    await _exchange(
        rt,
        link,
        {
            "grant_type": "authorization_code",
            "code": code,
            "code_verifier": verifier,
            "redirect_uri": rt.settings.public_url.rstrip("/") + CALLBACK,
        },
    )
    link.status = "active"
    link.config = {"level": link.config["level"]}
    link.verified_at = datetime.now(UTC)
    await audit.record(
        session,
        org_id=link.org_id,
        product="vaght",
        actor={"type": "user", "id": user_id},
        action="connection.created",
        subject=link.id,
        meta={"provider": "google", "kind": KIND},
    )
    return dest


async def unlink(session: AsyncSession, link: Connection) -> None:
    # The same Google grant can cover other workspaces. Disconnect only this local link.
    link.revoked_at = datetime.now(UTC)
    link.status = "revoked"
    link.secret_sealed = None
    await audit.record(
        session,
        org_id=link.org_id,
        product="vaght",
        actor={"type": "user", "id": link.user_id},
        action="connection.revoked",
        subject=link.id,
    )
    await outbox.emit(
        session,
        "core.connection.revoked",
        key=link.id,
        org_id=link.org_id,
        data={"connection_id": link.id, "provider": "google"},
    )


async def remove_access(session: AsyncSession, org_id: str, user_id: str | None = None) -> None:
    q = select(Connection).where(
        Connection.org_id == org_id, Connection.kind == KIND, Connection.revoked_at.is_(None)
    )
    if user_id:
        q = q.where(Connection.user_id == user_id)
    for link in await session.scalars(q.with_for_update()):
        await unlink(session, link)


async def ready(
    session: AsyncSession, org_id: str, operation: str, body: dict[str, Any]
) -> Connection:
    if operation not in ("create_event", "free_busy", "cancel_event"):
        raise not_found("calendar action")
    if body.get("calendar_id", "primary") != "primary" or body.get("calendars", ["primary"]) != [
        "primary"
    ]:
        raise invalid("only the primary calendar can be used")
    link = await owned(
        session,
        user_id=str(body.get("user_id", "")),
        org_id=org_id,
        connection_id=str(body.get("connection_id", "")),
        lock=True,
    )
    await access(session, link)
    if link.status != "active" or not link.secret_sealed:
        raise ProblemError(409, "google_pending", "Complete the calendar connection")
    if operation != "free_busy" and link.config["level"] != "events":
        raise forbidden("Calendar writing is disabled")
    return link


async def run(
    rt: Runtime, link: Connection, operation: str, body: dict[str, Any]
) -> dict[str, Any]:
    require_config(rt)
    tokens = json.loads(
        crypto.unseal(link.secret_sealed or "", purpose="calendar-google", context=link.id)
    )
    for attempt in range(2):
        if attempt or tokens["expires"] <= time.time() + 45:
            tokens = await _exchange(
                rt, link, {"grant_type": "refresh_token", "refresh_token": tokens["refresh"]}
            )
        try:
            return await google_calendar.action(
                rt.http, tokens["access"], operation, body, connection_id=link.id
            )
        except google_calendar.CalendarError as exc:
            if exc.status == 401 and not attempt:
                continue
            if exc.status == 401:
                break
            raise ProblemError(
                exc.status, exc.code, "Google Calendar could not complete this operation"
            ) from None
    raise ProblemError(409, "google_reconnect", "Reconnect Google Calendar")
