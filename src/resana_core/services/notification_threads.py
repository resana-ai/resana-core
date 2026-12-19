"""One inbox entry per interview, scoped to the recipient, role, product and organization."""

import json
from collections.abc import Sequence
from datetime import datetime

from pydantic import BaseModel, Field
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from resana_core.errors import invalid
from resana_core.models import Notification

CANCELLED = {"applicant_interview_cancelled", "interview_cancelled"}
KINDS = CANCELLED | {
    "applicant_interview",
    "applicant_interview_moved",
    "applicant_interview_pending",
    "interview_assigned",
    "interview_scheduled",
    "interview_rescheduled",
}


class InterviewRevision(BaseModel):
    """The producer's stable interview record and monotonic version, never a portal token."""

    id: str = Field(pattern=r"^int_[A-Za-z0-9_-]{1,36}$")
    version: int = Field(ge=1, le=2_147_483_647, strict=True)

    def reference(self, product: str, org_id: str | None, kind: str) -> str:
        if product != "kadr" or not org_id or kind not in KINDS:
            raise invalid("Interview updates require a Kadr interview and organization")
        role = "applicant" if kind.startswith("applicant_") else "staff"
        return f"{role}/{self.id}"


async def attach(
    session: AsyncSession, note: Notification, revision: InterviewRevision, now: datetime
) -> bool:
    """Insert late history without sending a second notice. Return False for duplicate versions."""
    ref = revision.reference(note.product, note.org_id, note.kind)
    scope = json.dumps(["interview", note.user_id, note.org_id, note.product, ref])
    # A first update can race a cancellation even before any row exists to lock.
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:scope,0))"), {"scope": scope}
    )
    where = (
        Notification.user_id == note.user_id,
        Notification.org_id == note.org_id,
        Notification.product == note.product,
        Notification.thread_ref == ref,
    )
    latest = await session.scalar(
        select(Notification).where(*where, Notification.superseded_at.is_(None)).with_for_update()
    )
    if latest is not None and latest.thread_version is not None:
        if revision.version <= latest.thread_version:
            if await session.scalar(
                select(Notification.id).where(
                    *where, Notification.thread_version == revision.version
                )
            ):
                return False
            note.superseded_at = now
            note.read_at = latest.read_at
            note.link = None
        elif latest.kind in CANCELLED:
            # Cancelled interviews are terminal. A fresh invitation needs its own id.
            return False
        else:
            latest.link = None
            latest.superseded_at = now
            latest.in_digest = False
    if note.kind in CANCELLED:
        note.link = None
    note.thread_ref, note.thread_version = ref, revision.version
    return True


async def prior(
    session: AsyncSession, items: Sequence[Notification]
) -> dict[str, list[Notification]]:
    """Resolve a page in a single query. The current receipt stays first when events arrived late."""
    keys = [item.id for item in items if item.thread_ref]
    if not keys:
        return {}
    head = aliased(Notification)
    result: dict[str, list[Notification]] = {}
    rows = await session.execute(
        select(head.id, Notification)
        .join_from(
            head,
            Notification,
            (Notification.user_id == head.user_id)
            & (Notification.org_id == head.org_id)
            & (Notification.product == head.product)
            & (Notification.thread_ref == head.thread_ref)
            & (Notification.thread_version < head.thread_version),
        )
        .where(head.id.in_(keys))
        .order_by(Notification.thread_version.desc())
    )
    for parent, row in rows:
        result.setdefault(parent, []).append(row)
    return result


async def acknowledge(
    session: AsyncSession, user_id: str, ids: list[str] | None, now: datetime
) -> None:
    """Acknowledge only through the revision on screen, even if a reschedule arrived meanwhile."""
    stmt = update(Notification).where(
        Notification.user_id == user_id, Notification.read_at.is_(None)
    )
    if ids is not None:
        if not ids:
            return
        seen = aliased(Notification)
        same = (
            select(seen.id)
            .where(
                seen.id.in_(ids),
                seen.user_id == user_id,
                seen.org_id == Notification.org_id,
                seen.product == Notification.product,
                seen.thread_ref == Notification.thread_ref,
                Notification.thread_version < seen.thread_version,
            )
            .correlate(Notification)
            .exists()
        )
        stmt = stmt.where(Notification.id.in_(ids) | same)
    await session.execute(stmt.values(read_at=now).execution_options(synchronize_session=False))
