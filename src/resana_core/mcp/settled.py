"""A card a person has answered settles that action for the rest of the turn.

A model that forgets this asks again in other words, also after a no. After a no the same action on
the same thing is not put before the person again, whatever else its words say; after a yes, not the
very same call. When the person writes a new message, everything may be asked again.
"""

from collections.abc import Mapping
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core.models import AgentStep, AgentToolCall, Approval

ANSWERED = (
    "the person has already answered a card in this turn ({title}: {verdict}). Do not ask about it "
    "again. After a yes, tell them the result the tool gave; after a no, accept it and say that "
    "nothing was done. Put any other question into your answer"
)
SAID_NO = (
    "the person has already said no to this in this turn, so they were not asked again and nothing "
    "was done. Accept it and tell them; do not try other words or another tool"
)
SAID_YES = (
    "the person has already said yes to exactly this call in this turn and it was carried out. It "
    "was not done a second time. Tell them the result you were given"
)

UNFINISHED = ("pending_approval", "needs_person", "working", "started")


def _things(args: Mapping[str, Any]) -> dict[str, Any]:
    """What a call is about: its ids and addresses, without the words in it."""
    return {
        k: v
        for k, v in args.items()
        if v is not None and k.lower().endswith(("id", "ids", "email", "slug", "ref"))
    }


def _done(card: Approval, call: AgentToolCall) -> bool:
    """Whether the tool really did it, not only answered that it waits for something."""
    value = call.result.get("value")
    said = value if isinstance(value, dict) else {}
    waits = said.get("status") or said.get("outcome")
    return card.outcome == "executed" and waits not in UNFINISHED


async def answered(session: AsyncSession, run_id: str) -> list[Approval]:
    """The cards of this run a person said yes or no to since their last message, newest first."""
    since = (
        select(func.max(AgentStep.created_at))
        .where(AgentStep.run_id == run_id, AgentStep.kind == "user_message")
        .scalar_subquery()
    )
    rows = await session.scalars(
        select(Approval)
        .where(
            Approval.run_id == run_id,
            Approval.status.in_(("approved", "rejected")),
            Approval.decided_at >= func.coalesce(since, Approval.decided_at),
        )
        .order_by(Approval.decided_at.desc())
    )
    return list(rows)


async def settled(
    session: AsyncSession, run_id: str, step_seq: int, tool: str, args: dict[str, Any]
) -> str | None:
    """Why this call needs no new card, when the person has answered it already. Calls of the same
    answer of the model were proposed together: each has its own card."""
    for card in await answered(session, run_id):
        if card.action != tool:
            continue
        call = await session.get(AgentToolCall, card.tool_call_id) if card.tool_call_id else None
        if call is not None and call.step_seq == step_seq:
            continue
        proposed = call.arguments if call is not None else card.payload
        if card.status == "rejected":
            if _things(args) == _things(proposed):
                return SAID_NO
        elif call is not None and _done(card, call) and args in (proposed, card.edited_payload):
            return SAID_YES
    return None
