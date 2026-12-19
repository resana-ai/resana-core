"""A manager can trace one invitation without sending its contents to support."""

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core.kit.ids import is_id
from resana_core.models import AuditEvent, Invitation, Message

# SMTP accepting a message does not establish that a person received or read it.
STATES = {
    "delivered": "smtp_accepted",
    "retrying": "retrying",
    "failed": "failed",
    "suppressed": "stopped",
    "queued": "queued",
}
OUTCOMES = {"smtp_accepted", "retrying", "failed"}


def is_invitation(message: Message) -> bool:
    return (
        message.product == "core"
        and message.kind == "team_invitation"
        and message.direction == "outbound"
        and message.channel == "email"
    )


async def active(session: AsyncSession, message: Message) -> bool:
    """Serialize dispatch with revocation. An old retry must not send an obsolete token."""
    found = await session.scalar(
        select(Invitation.id)
        .where(
            Invitation.org_id == message.org_id,
            Invitation.id == message.ref,
            Invitation.revoked_at.is_(None),
            Invitation.accepted_at.is_(None),
            Invitation.expires_at > datetime.now(UTC),
        )
        .with_for_update(read=True)
    )
    return found is not None


def _utc(at: datetime) -> str:
    return at.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def record(message: Message) -> None:
    if is_invitation(message):
        message.delivery_attempts = [
            *message.delivery_attempts,
            {
                "at": _utc(datetime.now(UTC)),
                "result": STATES[message.status],
                "number": message.attempts,
            },
        ]


@dataclass(frozen=True, slots=True)
class Attempt:
    number: int
    at: datetime
    result: str


@dataclass(frozen=True, slots=True)
class Delivery:
    id: str
    status: str
    count: int
    queued_at: datetime
    next_at: datetime | None
    history: list[Attempt]


@dataclass(frozen=True, slots=True)
class Receipt:
    id: int
    ref: str
    at: datetime
    deliveries: list[Delivery]

    def summary(self) -> str:
        # Only validated IDs, typed timestamps, counters and fixed codes. Do not serialize
        # audit metadata, mail headers, provider references, errors or template variables.
        lines = [
            f"{_utc(self.at)} product=core event={self.id} action=member.invited",
            f"invitation={self.ref}",
        ]
        for post in self.deliveries:
            lines.append(f"{_utc(post.queued_at)} message={post.id} channel=email")
            lines.append(f"status={post.status} attempts={post.count}")
            lines.extend(f"{_utc(t.at)} attempt={t.number} result={t.result}" for t in post.history)
            if post.next_at:
                lines.append(f"next_attempt_at={_utc(post.next_at)}")
        if not self.deliveries:
            lines.append("status=no_delivery_record")
        return "\n".join(lines)


def _safe_ref(ref: str | None, prefix: str) -> bool:
    return ref is not None and len(ref) == len(prefix) + 27 and is_id(ref, prefix)


def _history(rows: list[dict[str, object]], count: int) -> list[Attempt]:
    items: list[Attempt] = []
    for item in rows:
        if not isinstance(item, dict):
            continue
        result, at, number = item.get("result"), item.get("at"), item.get("number")
        if not isinstance(result, str) or result not in OUTCOMES:
            continue
        if type(number) is not int or not 1 <= number <= count or not isinstance(at, str):
            continue
        try:
            date = datetime.fromisoformat(at)
        except ValueError:
            continue
        if date.tzinfo is not None:
            items.append(Attempt(number, date, result))
    return items


async def for_event(session: AsyncSession, org_id: str, event_id: int) -> Receipt | None:
    if not 0 < event_id < 2**63:
        return None
    event = (
        await session.execute(
            select(AuditEvent.at, AuditEvent.subject).where(
                AuditEvent.org_id == org_id,
                AuditEvent.id == event_id,
                AuditEvent.product == "core",
                AuditEvent.action == "member.invited",
            )
        )
    ).one_or_none()
    if event is None or event.subject is None or not _safe_ref(event.subject, "inv"):
        return None
    rows = await session.execute(
        select(
            Message.id,
            Message.status,
            Message.attempts,
            Message.created_at,
            Message.next_attempt_at,
            Message.delivery_attempts,
        )
        .where(
            Message.org_id == org_id,
            Message.ref == event.subject,
            Message.product == "core",
            Message.direction == "outbound",
            Message.channel == "email",
            Message.kind == "team_invitation",
        )
        .order_by(Message.created_at, Message.id)
    )
    return Receipt(
        event_id,
        event.subject,
        event.at,
        [
            Delivery(
                row.id,
                STATES.get(row.status, "unknown"),
                row.attempts,
                row.created_at,
                row.next_attempt_at if row.status == "retrying" else None,
                _history(row.delivery_attempts, row.attempts),
            )
            for row in rows
            if _safe_ref(row.id, "msg")
        ],
    )
