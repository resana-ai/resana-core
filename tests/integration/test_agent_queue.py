"""Who goes next when many people ask and one slow model answers."""

import secrets
from datetime import UTC, datetime, timedelta

import pytest
from harness import Core, new_org, sign_up
from sqlalchemy import select, update

from resana_core.agents.runtime import AgentWorker
from resana_core.models import AgentRun

pytestmark = pytest.mark.integration


def _run(org: str, person: str, age: int, title: str) -> AgentRun:
    at = datetime.now(UTC) - timedelta(minutes=age)
    return AgentRun(
        id=f"run_{secrets.token_hex(8)}", org_id=org, product="core", agent="testprod.offer_bot",
        kind="agent", executor="core", requested_by=person, on_behalf_of=person, status="queued",
        autonomy="act_with_approval", title=title, input={}, output={}, budget={}, usage={},
        scopes=[], step_seq=0, attempts=0, cancel_requested=False, trace_id=secrets.token_hex(16),
        created_at=at, updated_at=at,
    )  # fmt: skip


async def test_one_person_does_not_hold_up_the_others(core: Core) -> None:
    busy = await sign_up(core, "Many Runs")
    colleague = await sign_up(core, "Same Company")
    other = await sign_up(core, "Other Company")
    crowded, small = await new_org(core, busy, "Crowded Co"), await new_org(core, other, "Small Co")
    old = 100_000  # older than anything another test left waiting
    waiting = [
        *(_run(crowded, busy.user_id, old - i, f"busy {i}") for i in range(3)),
        _run(crowded, colleague.user_id, old - 10, "colleague"),
        _run(small, other.user_id, old - 20, "other company"),
    ]
    names = {r.id: r.title for r in waiting}
    async with core.rt.sessionmaker() as session, session.begin():
        session.add_all(waiting)
    # runs that other tests left waiting are held here, so a worker passes them by; they would
    # rightly go before the colleague, whose company already has a run at work
    held = core.rt.sessionmaker()
    try:
        await held.scalars(
            select(AgentRun.id)
            .where(AgentRun.status.in_(("queued", "running")), AgentRun.id.not_in(list(names)))
            .with_for_update()
        )
        # two copies of the worker share the one queue and never take the same run
        workers = [
            AgentWorker(core.rt, worker_id=f"queue-{n}-{secrets.token_hex(2)}") for n in "ab"
        ]
        taken = [await workers[i % 2].claim() for i in range(5)]
        assert [names.get(str(t)) for t in taken] == [
            "busy 0", "other company", "colleague", "busy 1", "busy 2",
        ]  # fmt: skip
    finally:
        await held.rollback()
        await held.close()
        async with core.rt.sessionmaker() as session, session.begin():
            await session.execute(
                update(AgentRun).where(AgentRun.id.in_(list(names))).values(
                    status="cancelled", lease_until=None
                )
            )  # fmt: skip
