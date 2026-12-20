"""Managed Zoom credentials are configured for specific organisations and Resana hosts."""

import json
import re
from datetime import UTC, datetime
from typing import Any

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core import audit, crypto
from resana_core.errors import conflict, forbidden, invalid
from resana_core.models import Membership, User
from resana_core.models.system import ZoomBooking
from resana_core.providers.zoom import Meetings
from resana_core.runtime import Runtime


class ZoomHost(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_id: str = Field(min_length=1, max_length=40)


class ZoomCreate(ZoomHost):
    request_id: str = Field(min_length=1, max_length=256)
    start: AwareDatetime
    end: AwareDatetime


class ZoomCancel(ZoomHost):
    request_id: str = Field(min_length=1, max_length=256)
    meeting_id: str | None = Field(default=None, pattern=r"^[0-9]{9,11}$")


def fingerprint(*parts: str) -> str:
    return crypto.token_hash(json.dumps(parts, separators=(",", ":")))


def interval(start: datetime, end: datetime) -> tuple[str, int]:
    seconds = (end.astimezone(UTC) - start.astimezone(UTC)).total_seconds()
    if seconds < 60 or seconds > 86400 or seconds % 60 or start.microsecond:
        raise invalid("Use a whole number of minutes between 1 and 1440")
    return start.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), int(seconds // 60)


async def configured(rt: Runtime, session: AsyncSession, org: str, user_id: str) -> Meetings | None:
    account = rt.settings.zoom_accounts.get(org)
    if account is None:
        return None
    host = account.hosts.get(user_id, "")
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", host) or host.lower() == "me":
        return None
    member = await session.scalar(
        select(Membership.user_id)
        .join(User, User.id == Membership.user_id)
        .where(
            Membership.org_id == org,
            Membership.user_id == user_id,
            User.disabled_at.is_(None),
            User.erased_at.is_(None),
        )
    )
    return Meetings(rt.http, account, host) if member else None


async def execute(
    rt: Runtime, session: AsyncSession, org: str, body: ZoomCreate | ZoomCancel, key: str | None
) -> dict[str, Any]:
    if not key or len(key) > 200 or not body.request_id.strip():
        raise invalid("A stable request_id and Idempotency-Key are required")
    client = await configured(rt, session, org, body.user_id)
    if not client:
        raise forbidden("This host has no Zoom account in this organisation")
    scope = fingerprint(org, body.user_id, body.request_id)
    owner = fingerprint(client.account.account_id, client.host)
    create = isinstance(body, ZoomCreate)
    start, duration = interval(body.start, body.end) if isinstance(body, ZoomCreate) else ("", 0)
    times = fingerprint(start, str(duration)) if create else None
    idem = fingerprint(org, body.user_id, key) if create else None
    # Persist the random recovery marker BEFORE talking to Zoom. The row lock below
    # serializes retries with cancellation. A process failure leaves a recoverable record.
    known = await session.scalar(select(ZoomBooking.id).where(ZoomBooking.id == scope))
    first = False
    if not known:
        if create:
            await client.authorize()
        async with rt.sessionmaker.begin() as reservation:
            first = bool(
                await reservation.scalar(
                    insert(ZoomBooking)
                    .values(
                        id=scope,
                        org_id=org,
                        user_id=body.user_id,
                        product="vaght",
                        key_hash=idem,
                        owner_hash=owner,
                        times_hash=times,
                        marker=crypto.random_token(16),
                        state="uncertain" if create else "cancelled",
                    )
                    .on_conflict_do_nothing()
                    .returning(ZoomBooking.id)
                )
            )
    row = await session.get(ZoomBooking, scope, with_for_update=True)
    if row is None:
        raise conflict("Idempotency key already used by a different booking")
    if row.owner_hash != owner:
        raise forbidden("The Zoom host mapping changed")
    if row.state == "cancelled":
        if create:
            raise conflict("This booking was cancelled")
        return {"cancelled": True}
    if create and (row.times_hash != times or row.key_hash != idem):
        raise conflict("The booking has different times or an idempotency key")
    topic = "Resana interview " + row.marker
    if row.sealed:
        result = json.loads(crypto.unseal(row.sealed, purpose="zoom-booking", context=scope))
        if create:
            return {"meeting_id": result["meeting_id"], "join_url": result["join_url"]}
        await client.authorize()
    elif first:
        result = await client.create(topic, start, duration)
    else:
        await client.authorize()
        result = await client.recover(topic)
    if isinstance(body, ZoomCancel):
        if body.meeting_id and result["meeting_id"] != body.meeting_id:
            raise conflict("Meeting does not belong to this booking")
        await client.cancel(result["meeting_id"])
        row.state = "cancelled"
        row.sealed = None
        result = {"cancelled": True}
    else:
        row.sealed = crypto.seal(json.dumps(result), purpose="zoom-booking", context=scope)
        row.state = "created"
    await audit.record(
        session,
        org_id=org,
        product="vaght",
        actor={"type": "service", "id": "vaght-api"},
        action="zoom." + row.state,
        subject=scope[:32],
        meta={},
    )
    return dict(result)
