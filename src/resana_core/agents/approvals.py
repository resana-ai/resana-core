"""Approvals: a person decides what an agent (Core's or a product's) proposed.

A product or Core's runtime asks (``POST /approvals``, idempotent per product and key); people
who may decide are notified; one of them approves, rejects or asks for changes, optionally editing
the fields the requester marked ``editable``. The decision is an event
(``core.approval.decided``) without personal data: products read payload and note with
``GET /approvals/{id}``. An approved action also leaves a one-shot policy grant, so a product that
checks ``/policies/check`` again before acting is allowed once. A Core run waiting on the approval
resumes. Pending approvals expire after ``CORE_AGENTS_APPROVAL_TTL_HOURS`` (decision ``expired``).
"""

from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import ColumnElement, case, false, func, or_, select, text, true, update
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core import audit, outbox
from resana_core.agents import policy
from resana_core.ai import metrics
from resana_core.ai.config import AiLayerSettings
from resana_core.errors import ProblemError, conflict, forbidden, invalid, not_found
from resana_core.idempotency import fingerprint, hold, same
from resana_core.kit.ids import new_id
from resana_core.kit.money import amounts
from resana_core.mcp import job_report, member_review, tajrobe_review
from resana_core.models import (
    AgentRun,
    AgentToolCall,
    Approval,
    LedgerEntry,
    Membership,
    Notification,
)

if TYPE_CHECKING:
    from resana_core.runtime import Runtime

DECISIONS = {
    "approve": "approved",
    "approved": "approved",
    "reject": "rejected",
    "rejected": "rejected",
    "request_changes": "changes_requested",
    "changes_requested": "changes_requested",
}
ALWAYS_DECIDE = ("owner", "admin")
DEFAULT_DECIDERS = ("owner", "admin", "recruiter", "hiring_manager")
RUN_CHANNEL = "agent_runs"


@dataclass(slots=True)
class ApprovalRequest:
    org_id: str
    product: str
    action: str
    tool_class: str
    agent: str | None = None
    tool: str | None = None
    subject: str | None = None
    subject_ref: str | None = None  # what the action is about in the product (a mission, a hire)
    kind: str = "generic"
    title: str | None = None
    summary: str | None = None
    summary_i18n: dict[str, str] | None = None
    payload: dict[str, Any] | None = None
    editable: list[str] | None = None
    not_said: list[dict[str, Any]] | None = None
    approver_ids: list[str] | None = None
    approver_role: str | None = None
    subject_only: bool = False
    review_url: str | None = None
    callback_ref: str | None = None
    idempotency_key: str | None = None
    requested_by: str | None = None
    requester_user_id: str | None = None
    run_id: str | None = None
    tool_call_id: str | None = None
    expires_at: datetime | None = None


def refs_of(payload: dict[str, Any] | None) -> dict[str, Any]:
    """Identifiers from a payload (``*_id``, ``*_ref``): safe to put on the event bus."""
    return {
        key: value
        for key, value in (payload or {}).items()
        if (key.endswith("_id") or key.endswith("_ref")) and isinstance(value, (str, int))
    }


def _private(approval: Approval) -> dict[str, bool]:
    """Tells Core's worker to keep the event from the org's webhooks, alerts and automations."""
    return {"subject_only": True} if approval.subject_only else {}


def view(approval: Approval, *, full: bool = True) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": approval.id,
        "approval_id": approval.id,
        "org_id": approval.org_id,
        "product": approval.product,
        "agent": approval.agent,
        "kind": approval.kind,
        "action": approval.action,
        "tool": approval.tool,
        "tool_class": approval.action_class,
        "subject": f"user:{approval.on_behalf_of}"
        if approval.on_behalf_of
        else approval.subject_ref,
        "subject_ref": approval.subject_ref,
        "title": approval.title,
        "summary": approval.summary_i18n or ({"en": approval.summary} if approval.summary else {}),
        "status": approval.status,
        "decision": approval.status if approval.status != "pending" else None,
        "run_id": approval.run_id,
        "callback_ref": approval.callback_ref,
        "review_url": approval.review_url,
        "approver_role": approval.approver_role,
        "required_role": approval.approver_role,
        "subject_only": approval.subject_only,
        "expires_at": approval.expires_at.isoformat() if approval.expires_at else None,
        "created_at": approval.created_at.isoformat(),
        "decided_by": approval.decided_by,
        "decided_at": approval.decided_at.isoformat() if approval.decided_at else None,
        "outcome": approval.outcome,
    }
    if full:
        out |= {
            "payload": approval.payload,
            "amounts": amounts(approval.payload),  # money in words, for the person's eye
            "editable": approval.editable,
            "not_said": approval.not_said,  # fields the agent left out, with the payload's default
            "edited_payload": approval.edited_payload,
            "approved_payload": approval.edited_payload or approval.payload
            if approval.status == "approved"
            else None,
            "note": approval.note,
            "result": approval.result or None,
        }
    return out


async def create(
    session: AsyncSession, settings: AiLayerSettings, request: ApprovalRequest
) -> tuple[Approval, bool]:
    """Create the approval, or return the one already made with the same idempotency key for
    the same request (``422 idempotency_key_reused`` for another)."""
    digest = fingerprint(**{k: v for k, v in asdict(request).items() if k != "idempotency_key"})
    if request.idempotency_key:
        await hold(session, f"approval:{request.org_id}:{request.product}", request.idempotency_key)
        existing = await session.scalar(
            select(Approval).where(
                Approval.org_id == request.org_id,
                Approval.product == request.product,
                Approval.idempotency_key == request.idempotency_key,
            )
        )
        if existing is not None:
            same(
                existing.idempotency_hash,
                digest,
                what="approval",
                key=request.idempotency_key,
                approval_id=existing.id,
            )
            return existing, False
    payload = request.payload or {}
    editable = [str(f) for f in request.editable or []]
    unknown = [f for f in editable if f not in payload]
    if unknown:
        raise invalid("editable names fields the payload does not have", fields=unknown)
    now = datetime.now(UTC)
    expires = request.expires_at or now + timedelta(hours=settings.agents_approval_ttl_hours)
    if expires <= now:
        raise invalid("expires_at must be in the future")
    user_id = policy.subject_user(request.subject)
    if user_id and not await policy.person_active(session, user_id):
        raise invalid(policy.PERSON_GONE, field="subject")
    if request.subject_only:
        if not user_id:
            raise invalid("subject_only needs the person it is for", field="subject")
        if request.approver_ids or request.approver_role:
            raise invalid("only its subject decides a subject_only approval", field="subject_only")
        if policy.subject_user(request.requester_user_id) == user_id:
            raise invalid("its subject cannot also be requested_by", field="requested_by")
    approval = Approval(
        id=new_id("apv"),
        org_id=request.org_id,
        product=request.product,
        agent=request.agent,
        kind=request.kind,
        action=request.action,
        action_class=policy.stricter(request.tool_class),
        tool=request.tool or request.action,
        subject_ref=request.subject_ref or request.subject,
        on_behalf_of=user_id or None,
        title=request.title,
        summary=request.summary,
        summary_i18n=request.summary_i18n or {},
        payload=payload,
        editable=editable,
        not_said=request.not_said or [],
        approver_ids=[str(a) for a in request.approver_ids or []],
        approver_role=request.approver_role,
        subject_only=request.subject_only,
        review_url=request.review_url,
        callback_ref=request.callback_ref,
        idempotency_key=request.idempotency_key,
        idempotency_hash=digest if request.idempotency_key else None,
        requested_by=request.requested_by,
        requester_user_id=policy.subject_user(request.requester_user_id) or None,
        status="pending",
        run_id=request.run_id,
        tool_call_id=request.tool_call_id,
        result={},
        expires_at=expires,
        created_at=now,
    )
    session.add(approval)
    await session.flush()
    await outbox.emit(
        session,
        "core.approval.requested",
        key=approval.id,
        org_id=approval.org_id,
        data={
            "approval_id": approval.id,
            "org_id": approval.org_id,
            "product": approval.product,
            "agent": approval.agent,
            "action": approval.action,
            "tool": approval.tool,
            "tool_class": approval.action_class,
            "run_id": approval.run_id,
            "callback_ref": approval.callback_ref,
            "expires_at": expires.isoformat(),
            "refs": {} if approval.subject_only else refs_of(payload),
            **_private(approval),
        },
    )
    metrics.APPROVALS.labels(approval.action_class, "requested").inc()
    return approval, True


async def deciders(session: AsyncSession, approval: Approval) -> list[str]:
    """Members who may decide (owners and admins always; else the named role or people)."""
    rows = (
        await session.execute(
            select(Membership.user_id, Membership.role).where(Membership.org_id == approval.org_id)
        )
    ).all()
    return [
        user_id
        for user_id, role in rows
        if may_decide(approval, user_id, role) and user_id != approval.requester_user_id
    ]


def may_decide(approval: Approval, user_id: str, role: str | None) -> bool:
    if role is None:
        return False
    if approval.subject_only:
        return user_id == approval.on_behalf_of
    if role in ALWAYS_DECIDE:
        return True
    if approval.approver_ids:
        return user_id in approval.approver_ids
    if approval.approver_role:
        return role == approval.approver_role
    if approval.agent and user_id == approval.on_behalf_of:
        return True  # people approve what their own agents propose
    return role in DEFAULT_DECIDERS


def may_see(approval: Approval, user_id: str, role: str | None) -> bool:
    if approval.subject_only:
        return role is not None and user_id == approval.on_behalf_of
    return may_decide(approval, user_id, role) or user_id in (
        approval.on_behalf_of,
        approval.requester_user_id,
    )


def for_person(user_id: str, role: str | None, *, actionable: bool) -> ColumnElement[bool]:
    """Apply may_decide or may_see before counting or paging an organization's queue."""
    if role is None:
        return false()
    own = Approval.on_behalf_of == user_id
    usual: ColumnElement[bool] = true()
    if role not in ALWAYS_DECIDE:
        usual = case(
            (
                func.jsonb_array_length(Approval.approver_ids) > 0,
                Approval.approver_ids.contains([user_id]),
            ),
            (func.coalesce(Approval.approver_role, "") != "", Approval.approver_role == role),
            else_=true()
            if role in DEFAULT_DECIDERS
            else (func.coalesce(Approval.agent, "") != "") & own,
        )
    if not actionable:
        usual = or_(usual, own, Approval.requester_user_id == user_id)
    allowed = or_(Approval.subject_only & own, ~Approval.subject_only & usual)
    if actionable:
        return allowed & Approval.requester_user_id.is_distinct_from(user_id)
    return allowed


def waiting_for(user_id: str, role: str | None, now: datetime) -> ColumnElement[bool]:
    return (
        for_person(user_id, role, actionable=True)
        & (Approval.status == "pending")
        & or_(Approval.expires_at.is_(None), Approval.expires_at > now)
    )


async def get(session: AsyncSession, approval_id: str, *, lock: bool = False) -> Approval:
    query = select(Approval).where(Approval.id == approval_id)
    if lock:
        query = query.with_for_update()
    approval = await session.scalar(query)
    if approval is None:
        raise not_found("approval")
    return approval


async def decide(
    session: AsyncSession,
    settings: AiLayerSettings,
    *,
    approval_id: str,
    user_id: str,
    decision: str,
    edits: dict[str, Any] | None,
    note: str | None,
    via: str,
    expected_org: str | None = None,
) -> Approval:
    status = DECISIONS.get(decision)
    if status is None:
        raise invalid("decision must be approve, reject or request_changes")
    approval = await get(session, approval_id, lock=True)
    if expected_org is not None and approval.org_id != expected_org:
        raise not_found("approval")
    if approval.status != "pending":
        if approval.status == status and approval.decided_by == user_id:
            return approval  # the same decision again
        raise conflict(f"the approval is already {approval.status}", current_status=approval.status)
    now = datetime.now(UTC)
    if approval.expires_at is not None and approval.expires_at <= now:
        await _close(session, settings, approval, "expired", None, None, None, "expiry")
        raise ProblemError(410, "approval_expired", "the approval has expired")
    role = await session.scalar(
        select(Membership.role).where(
            Membership.org_id == approval.org_id, Membership.user_id == user_id
        )
    )
    if role is None:
        raise not_found("approval")
    if approval.requester_user_id and approval.requester_user_id == user_id:
        raise forbidden("the person who asked for an approval cannot decide it")
    if not may_see(approval, user_id, role):
        raise (
            not_found("approval")
            if approval.subject_only
            else forbidden("your role cannot decide this approval")
        )
    if not may_decide(approval, user_id, role):
        raise forbidden("your role cannot decide this approval")
    if (
        approval.product == "core"
        and approval.action == member_review.ACTION
        and status == "approved"
    ):
        if (
            not approval.subject_only
            or approval.on_behalf_of != user_id
            or role not in ("owner", "admin")
        ):
            raise forbidden("only the initiating manager may approve a role change")
        if role != "owner" and "owner" in (
            approval.payload.get("role"),
            approval.payload.get("expected_role"),
        ):
            raise forbidden("only owners can change owner roles")
    edited: dict[str, Any] | None = None
    if edits:
        if status != "approved":
            raise invalid("only an approval can carry edits")
        if approval.product == "core" and approval.action == member_review.ACTION:
            raise invalid(member_review.CHANGED)
        if approval.product == "core" and approval.action == job_report.ACTION:
            raise invalid(job_report.CHANGED)
        if approval.product == "core" and approval.action in tajrobe_review.ACTIONS:
            raise invalid(
                "Tajrobe reviews are fixed. Request a new approval to change the details."
            )
        # the fields the requester marked editable; without a list, any field it proposed
        allowed = set(approval.editable) if approval.editable else set(approval.payload)
        outside = sorted(set(edits) - allowed)
        if outside:
            raise invalid("these fields are not editable", fields=outside)
        edited = {**approval.payload, **edits}
    await _close(session, settings, approval, status, user_id, edited, note, via)
    return approval


async def withdraw(
    session: AsyncSession, settings: AiLayerSettings, approval: Approval, *, via: str
) -> None:
    """Close a pending approval that nobody may decide any more: its run was cancelled, or the
    person it acts for is gone. The decision is ``cancelled``; the product hears it like any other
    decision."""
    await _close(session, settings, approval, "cancelled", None, None, None, via)


async def _close(
    session: AsyncSession,
    settings: AiLayerSettings,
    approval: Approval,
    status: str,
    user_id: str | None,
    edited: dict[str, Any] | None,
    note: str | None,
    via: str,
) -> None:
    now = datetime.now(UTC)
    approval.status = status
    approval.decided_by = user_id
    approval.decided_via = via
    approval.decided_at = now
    approval.note = note
    approval.edited_payload = edited
    # nobody has to look at the notice "wants to run …" any more
    await session.execute(
        update(Notification)
        .where(
            Notification.kind == "approval_requested",
            Notification.read_at.is_(None),
            Notification.link.endswith(approval.id, autoescape=True),
        )
        .values(read_at=now)
    )
    if (
        status == "approved"
        and approval.action
        and approval.on_behalf_of
        and not approval.run_id
        and not approval.tool_call_id
    ):
        await policy.grant(
            session,
            org_id=approval.org_id,
            user_id=approval.on_behalf_of,
            agent=approval.agent or "*",
            action=approval.action,
            approval_id=approval.id,
            run_id=approval.run_id,
            arguments=edited or approval.payload,
            ttl=timedelta(minutes=settings.agents_grant_ttl_minutes),
        )
    await outbox.emit(
        session,
        "core.approval.decided",
        key=approval.id,
        org_id=approval.org_id,
        data={
            "approval_id": approval.id,
            "org_id": approval.org_id,
            "product": approval.product,
            "agent": approval.agent,
            "action": approval.action,
            "tool": approval.tool,
            "tool_class": approval.action_class,
            "decision": status,
            "decided_by": None if approval.subject_only else user_id,
            "decided_at": now.isoformat(),
            "subject": f"user:{approval.on_behalf_of}"
            if approval.on_behalf_of and not approval.subject_only
            else None,
            "run_id": approval.run_id,
            "callback_ref": approval.callback_ref,
            "edited": edited is not None,
            "has_note": bool(note),
            "refs": {} if approval.subject_only else refs_of(edited or approval.payload),
            **_private(approval),
        },
    )
    await audit.record(
        session,
        # the org's managers read the org's log; a private decision stays in Core's own
        org_id=None if approval.subject_only else approval.org_id,
        product=approval.product,
        actor={"type": "user", "id": user_id} if user_id else {"type": "system", "id": "core"},
        action=f"approval.{status}",
        subject=approval.id,
        meta={"action": approval.action, "agent": approval.agent, "via": via},
    )
    metrics.APPROVALS.labels(approval.action_class, status).inc()
    if approval.tool_call_id:
        await session.execute(
            update(AgentToolCall)
            .where(AgentToolCall.id == approval.tool_call_id)
            .values(decision=status, status=f"decided_{status}")
        )
    if approval.run_id:
        resumed = await session.execute(
            update(AgentRun)
            .where(AgentRun.id == approval.run_id, AgentRun.status == "awaiting_approval")
            .values(status="queued", updated_at=now, lease_until=None)
            .returning(AgentRun.id)
        )
        if resumed.scalar_one_or_none():
            await session.execute(
                text("SELECT pg_notify(:channel, :run)"),
                {"channel": RUN_CHANNEL, "run": approval.run_id},
            )


async def record_outcome(
    session: AsyncSession,
    *,
    approval_id: str,
    product: str,
    status: str,
    result: dict[str, Any] | None,
) -> Approval:
    """A product reports what happened after the decision; executed actions count in the ledger."""
    if status not in ("executed", "failed"):
        raise invalid("status must be executed or failed")
    approval = await get(session, approval_id, lock=True)
    if approval.product != product:
        raise not_found("approval")
    if approval.status != "approved":
        raise conflict("only an approved action has an outcome", current_status=approval.status)
    if approval.outcome == status:
        return approval
    if approval.outcome is not None:
        raise conflict(f"the outcome is already {approval.outcome}")
    now = datetime.now(UTC)
    approval.outcome = status
    approval.result = result or {}
    approval.outcome_at = now
    if status == "executed":
        session.add(
            LedgerEntry(
                id=new_id("led"),
                org_id=approval.org_id,
                run_id=approval.run_id,
                product=approval.product,
                agent=approval.agent,
                action=approval.action or approval.kind,
                tool_class=approval.action_class,
                on_behalf_of=approval.on_behalf_of,
                reason=None if approval.subject_only else approval.summary,
                input={},
                output={} if approval.subject_only else refs_of(result),
                approval_id=approval.id,
                cost={},
                entry={"source": "approval_outcome", **_private(approval)},
                at=now,
            )
        )
    return approval


async def expire_due(session: AsyncSession, settings: AiLayerSettings, *, limit: int = 100) -> int:
    now = datetime.now(UTC)
    due = (
        await session.scalars(
            select(Approval)
            .where(Approval.status == "pending", Approval.expires_at <= now)
            .order_by(Approval.expires_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
    ).all()
    for approval in due:
        await _close(session, settings, approval, "expired", None, None, None, "expiry")
    return len(due)


async def notify_deciders(session: AsyncSession, rt: Runtime, approval: Approval) -> None:
    """Tell the people who may decide, in the app and by their notification settings."""
    from resana_core.services import comms

    people = await deciders(session, approval)
    if not people:
        return
    title = approval.summary_i18n or approval.title or approval.summary or approval.action or ""
    await comms.notify_users(
        session,
        rt,
        org_id=approval.org_id,
        product=approval.product,
        user_ids=people,
        kind="approval_requested",
        title=title,
        body=None,
        link=approval.review_url
        or f"{rt.settings.public_url.rstrip('/')}/copilot?approval={approval.id}",
        private=approval.subject_only,
        approval_id=approval.id,
    )
