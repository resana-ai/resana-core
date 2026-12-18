"""Personal API keys: a long-lived credential for one person in one organization.

A key works where a user token works, only for its org and only with scopes from ``ALLOWED``.
Reading or changing the account, deciding approvals, changing members or billing and minting other
credentials are not on that list: those need a person in the browser. The key stops with the person's membership.
"""

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core import audit, scopes
from resana_core.crypto import random_token, token_hash
from resana_core.errors import ProblemError, conflict, invalid, not_found
from resana_core.kit.ids import new_id
from resana_core.models import ApiKey, Org, User
from resana_core.services import access

if TYPE_CHECKING:
    from resana_core.runtime import Runtime

PREFIX: Final = "rsk_"
ALLOWED: Final = (
    "core.orgs:read",
    "core.products:read",
    "core.jobs:read",
    "core.pipeline:read",
    "core.approvals:read",
    "core.agents:read",
    "core.agents:write",
    "core.workspace:read",
    "core.notifications:read",
    "core.calendar:read",
    "core.webhooks:read",
    "core.webhooks:write",
    "core.audit:read",
)
MOST = 20
PER_MINUTE = 120
DAYS = (30, 90, 365)


def view(key: ApiKey) -> dict[str, Any]:
    now = datetime.now(UTC)
    state = (
        "revoked"
        if key.revoked_at
        else "expired"
        if key.expires_at and key.expires_at <= now
        else "active"
    )
    return {
        "id": key.id,
        "name": key.name,
        "org_id": key.org_id,
        "hint": key.hint,
        "scopes": list(key.scopes),
        "state": state,
        "created_at": key.created_at.isoformat(),
        "expires_at": key.expires_at.isoformat() if key.expires_at else None,
        "last_used_at": key.last_used_at.isoformat() if key.last_used_at else None,
    }


async def create(
    session: AsyncSession, *, user: User, org_id: str, name: str, wanted: list[str], days: int
) -> tuple[ApiKey, str]:
    """The key and its text, which is shown this once."""
    await access.require(session, org_id, user.id, "api_keys")
    name = " ".join(name.split())
    if not 2 <= len(name) <= 120:
        raise invalid("the name needs 2 to 120 characters", field="name")
    chosen = [s for s in ALLOWED if s in set(wanted)]
    if not chosen or set(wanted) - set(ALLOWED):
        raise invalid("choose scopes a key may hold", field="scopes", allowed=list(ALLOWED))
    if days not in DAYS:
        raise invalid("choose 30, 90 or 365 days", field="days")
    now = datetime.now(UTC)
    count = await session.scalar(
        select(func.count()).where(
            ApiKey.user_id == user.id, ApiKey.revoked_at.is_(None), ApiKey.expires_at > now
        )
    )
    if int(count or 0) >= MOST:
        raise conflict(f"you can have {MOST} active keys; revoke one first")
    secret = PREFIX + random_token(32)
    key = ApiKey(
        id=new_id("key"),
        user_id=user.id,
        org_id=org_id,
        name=name,
        hint=f"{secret[:8]}…{secret[-4:]}",
        token_hash=token_hash(secret),
        scopes=chosen,
        created_at=now,
        expires_at=now + timedelta(days=days),
    )
    session.add(key)
    await _audit(session, key, "created")
    return key, secret


async def _audit(session: AsyncSession, key: ApiKey, what: str) -> None:
    await audit.record(
        session,
        org_id=key.org_id,
        product="core",
        actor={"type": "user", "id": key.user_id},
        action=f"api_key.{what}",
        subject=key.id,
        meta={"name": key.name, "scopes": list(key.scopes)},
    )


async def mine(session: AsyncSession, user_id: str) -> list[ApiKey]:
    query = select(ApiKey).where(ApiKey.user_id == user_id).order_by(ApiKey.created_at.desc())
    return list((await session.scalars(query.limit(100))).all())


async def revoke(session: AsyncSession, *, user: User, key_id: str) -> ApiKey:
    key = await session.get(ApiKey, key_id, with_for_update=True)
    if key is None or key.user_id != user.id:
        raise not_found("API key")
    if key.revoked_at is None:
        key.revoked_at = datetime.now(UTC)
        await _audit(session, key, "revoked")
    return key


async def verify(
    session: AsyncSession, rt: Runtime, secret: str, org_hint: str | None
) -> tuple[ApiKey, User]:
    """The key and its person. The call must name the key's own org, so a key can never read an
    answer that spans the person's other organizations."""
    refused = ProblemError(401, "invalid_token", "the API key is invalid, expired or revoked")
    key = await session.scalar(select(ApiKey).where(ApiKey.token_hash == token_hash(secret)))
    now = datetime.now(UTC)
    if key is None or key.revoked_at or (key.expires_at and key.expires_at <= now):
        raise refused
    user = await session.get(User, key.user_id)
    org = await session.get(Org, key.org_id)
    if user is None or user.disabled_at is not None or org is None or org.deleted_at is not None:
        raise refused
    if not org_hint:
        raise ProblemError(400, "org_required", "send the organization in X-Resana-Org")
    if org_hint != key.org_id:
        raise ProblemError(404, "not_found", "organization not found")
    # the org may have taken this area from the person's role since the key was made
    await access.require(session, key.org_id, user.id, "api_keys")
    allowed, retry = await rt.limiter.hit(f"api-key:{key.id}", limit=PER_MINUTE, window_seconds=60)
    if not allowed:
        raise ProblemError(429, "rate_limited", "too many calls with this key", retry_after=retry)
    if key.last_used_at is None or now - key.last_used_at > timedelta(minutes=5):
        key.last_used_at = now
    return key, user


def label(scope: str, locale: str) -> str:
    return scopes.CORE_SCOPES[scope][1 if locale == "fa" else 0]
