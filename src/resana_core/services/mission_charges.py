"""Use the sourcing product's actual metered amounts. No currency conversion or money movement."""

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import BigInteger, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core.agents import service
from resana_core.errors import conflict, invalid
from resana_core.models import AgentRun, Approval, LedgerEntry

KIND = "mission_settlement"
SOURCE = "ahanroba"
SIZE = 20


class Settlement(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    kind: Literal["mission_settlement"]
    currency: Literal["IRR"]
    receipt: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    amount: int = Field(ge=0, le=10**14)
    refund: int = Field(ge=0, le=10**14)


def _verified(org_id: str) -> tuple[Any, ...]:
    return (
        LedgerEntry.org_id == org_id,
        LedgerEntry.product == SOURCE,
        LedgerEntry.entry["settlement"].astext == "v1",
        LedgerEntry.entry["subject_only"].astext.is_distinct_from("true"),
    )


async def settle(
    session: AsyncSession, org_id: str, product: str, action: str, item: dict[str, Any]
) -> LedgerEntry:
    try:
        cost = Settlement.model_validate(item["cost"])
    except ValidationError:
        raise invalid("Expected a mission receipt and whole rial amounts", field="cost") from None
    if cost.refund > cost.amount:
        raise invalid("The refund cannot exceed the charge", field="cost")
    if product != SOURCE or not re.fullmatch(r"ahanroba\.ai\.[a-z0-9_]{1,80}", action):
        raise invalid("A sourcing operation is required", field="action")
    run_id, card_id = item["run_id"], item["approval_id"]
    if not isinstance(run_id, str) or (card_id is not None and not isinstance(card_id, str)):
        raise invalid("Missing or invalid mission reference")
    # The product may replay an entire batch after losing a response. Serialize
    # settlement per mission, including the very first debit.
    run = await session.scalar(
        select(AgentRun)
        .where(
            AgentRun.id == run_id,
            AgentRun.product == product,
            AgentRun.org_id == org_id,
            AgentRun.executor == "product",
            AgentRun.kind == "sourcing_mission",
            AgentRun.private.is_(False),
        )
        .with_for_update()
    )
    if not run or not run.subject_ref or item["subject_ref"] != run.subject_ref:
        raise invalid("The receipt does not belong to this mission")
    budget = run.budget.get("max_ai_cost")
    if type(budget) is not int or not 0 <= budget <= 10**14:
        raise invalid("The mission has no integral rial budget")
    where = (*_verified(org_id), LedgerEntry.run_id == run_id)
    previous = await session.scalar(
        select(LedgerEntry).where(*where, LedgerEntry.cost["receipt"].astext == cost.receipt)
    )
    if previous is not None:
        if (
            previous.action != action
            or previous.approval_id != card_id
            or any(previous.cost.get(k) != v for k, v in cost.model_dump().items())
        ):
            raise conflict(
                "This receipt has already been recorded with different amounts or references"
            )
        return previous
    # Planning creates the brief itself. Subsequent operations require that exact approved brief.
    if action != "ahanroba.ai.mission_planner" or card_id is not None:
        approved = await session.scalar(
            select(Approval.id).where(
                Approval.id == card_id,
                Approval.product == product,
                Approval.org_id == org_id,
                Approval.subject_ref == run.subject_ref,
                Approval.kind == "mission_brief",
                Approval.status == "approved",
                Approval.subject_only.is_(False),
                Approval.run_id.is_(None) | (Approval.run_id == run_id),
            )
        )
        if not approved:
            raise invalid("An approved brief for this mission is required", field="approval_id")
    used = await session.scalar(
        select(func.sum(cast(LedgerEntry.cost["net"].astext, BigInteger))).where(*where)
    )
    net = cost.amount - cost.refund
    # A provider can report an overrun. Preserve the true signed remainder.
    balance = budget - int(used or 0) - net
    entry = await service.record(
        session,
        org_id=org_id,
        product=product,
        action=action,
        tool_class="read",
        agent=run.agent,
        run_id=run_id,
        on_behalf_of=run.on_behalf_of,
        reason=None,
        tool_input={},
        tool_output={},
        approval_id=card_id,
        cost={**cost.model_dump(), "net": net, "budget": budget, "balance_after": balance},
        source=product,
        subject_ref=run.subject_ref,
    )
    entry.entry = {**entry.entry, "settlement": "v1"}
    await session.flush()
    return entry


async def rows(
    session: AsyncSession, org_id: str, identifier: str | None, page: int
) -> list[dict[str, Any]]:
    query = (
        select(LedgerEntry, AgentRun.title, AgentRun.subject_ref, Approval.id, Approval.decided_at)
        .join(
            AgentRun,
            (AgentRun.id == LedgerEntry.run_id)
            & (AgentRun.org_id == LedgerEntry.org_id)
            & (AgentRun.product == LedgerEntry.product)
            & AgentRun.private.is_(False),
        )
        .outerjoin(
            Approval,
            (Approval.id == LedgerEntry.approval_id)
            & (Approval.org_id == AgentRun.org_id)
            & (Approval.product == AgentRun.product)
            & (Approval.subject_ref == AgentRun.subject_ref)
            & (Approval.kind == "mission_brief")
            & (Approval.status == "approved")
            & Approval.subject_only.is_(False),
        )
        .where(*_verified(org_id))
        .order_by(LedgerEntry.at.desc(), LedgerEntry.id.desc())
    )
    if identifier is not None:
        query = query.where(LedgerEntry.id == identifier)
    else:
        query = query.limit(SIZE + 1).offset((page - 1) * SIZE)
    return [
        {
            "id": row.id,
            "title": title,
            "mission": mission,
            "run_id": row.run_id,
            "action": row.action,
            "approval": approval_id,
            "approved_at": when,
            "at": row.at,
            "cost": row.cost,
        }
        for row, title, mission, approval_id, when in await session.execute(query)
    ]
