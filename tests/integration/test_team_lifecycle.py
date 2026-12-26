"""Seat changes and owner lifecycle at transaction boundaries on PostgreSQL."""

import asyncio
import secrets
from datetime import UTC, datetime, timedelta

import pytest
from harness import Core
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core.crypto import token_hash
from resana_core.errors import ProblemError
from resana_core.kit.ids import new_id
from resana_core.models import DsrRequest, Invitation, Membership, Org, Plan, Subscription, User
from resana_core.services import billing, consent, erasure, orgs

pytestmark = pytest.mark.integration


async def _team(session: AsyncSession, *, second_owner: bool = False) -> tuple[Org, User, User]:
    first, other = (
        User(id=new_id("usr"), name=name, email=f"{secrets.token_hex(10)}@resana.test")
        for name in ("Team owner", "Team partner")
    )
    session.add_all([first, other])
    await session.flush()
    org = await orgs.create_org(session, user=first, name=f"Team {secrets.token_hex(5)}")
    if second_owner:
        session.add(
            Membership(org_id=org.id, user_id=other.id, role="owner", created_at=datetime.now(UTC))
        )
    await session.flush()
    return org, first, other


async def _invitation(
    session: AsyncSession, org: Org, owner: User, other: User, role: str
) -> tuple[Invitation, str]:
    now = datetime.now(UTC)
    token = secrets.token_urlsafe(32)
    row = Invitation(
        id=new_id("inv"),
        org_id=org.id,
        email=other.email,
        role=role,
        invited_by=owner.id,
        token_hash=token_hash(token),
        created_at=now,
        expires_at=now + timedelta(days=1),
    )
    session.add(row)
    await session.flush()
    return row, token


async def test_acceptance_rechecks_the_current_plan_without_counting_its_own_seat(
    core: Core,
) -> None:
    await _accept_under_reduced_plan(core, "recruiter")


async def test_an_employee_can_join_a_full_team(core: Core) -> None:
    await _accept_under_reduced_plan(core, "employee")


async def _accept_under_reduced_plan(core: Core, role: str) -> None:
    # These private plans and seats exist only inside this rolled-back transaction.
    async with core.rt.sessionmaker() as session:
        org, owner, candidate = await _team(session)
        plans = []
        for product in await billing.product_ids(session):
            plan = Plan(
                id=secrets.token_hex(12),
                product=product,
                name_en="Two seats",
                name_fa="دو نفر",
                limits={"seats": 2},
                public=False,
            )
            session.add(plan)
            await session.flush()
            await session.merge(Subscription(org_id=org.id, product=product, plan_id=plan.id))
            plans.append(plan)
        await session.flush()
        assert await billing.seat_limit(session, org.id) == 2
        invite, token = await _invitation(session, org, owner, candidate, role)
        for plan in plans:
            plan.limits = {"seats": 1}
        await session.flush()
        if role == "recruiter":
            with pytest.raises(ProblemError) as denied:
                await orgs.accept_invitation(session, token=token, user=candidate)
            assert denied.value.status == 402
            assert denied.value.extra["limit"] == "seats"
            assert invite.accepted_at is None
            assert await orgs.role_of(session, org.id, candidate.id) is None
            for plan in plans:
                plan.limits = {"seats": 2}
            await session.flush()
        await orgs.accept_invitation(session, token=token, user=candidate)
        assert await orgs.role_of(session, org.id, candidate.id) == role
        with pytest.raises(ProblemError) as taken:
            await orgs.revoke_invitation(
                session, org_id=org.id, actor=owner, invitation_id=invite.id
            )
        assert taken.value.status == 409
        assert invite.accepted_at is not None
        assert invite.revoked_at is None
        assert await orgs.role_of(session, org.id, candidate.id) == role


async def test_revocation_prevents_acceptance_from_an_already_open_page(core: Core) -> None:
    async with core.rt.sessionmaker() as session, session.begin():
        org, owner, candidate = await _team(session)
        invitation, token = await _invitation(session, org, owner, candidate, "employee")
    async with core.rt.sessionmaker() as visitor:
        opened = await orgs.invitation_by_token(visitor, token)
        assert opened is not None
        async with core.rt.sessionmaker() as manager, manager.begin():
            await orgs.revoke_invitation(
                manager, org_id=org.id, actor=owner, invitation_id=invitation.id
            )
        with pytest.raises(ProblemError) as expired:
            await orgs.accept_invitation(visitor, token=token, user=candidate)
        assert expired.value.status == 410
        assert await orgs.role_of(visitor, org.id, candidate.id) is None


async def test_closing_waits_for_an_earlier_owner_demotion_then_rechecks_the_role(
    core: Core,
) -> None:
    async with core.rt.sessionmaker() as session, session.begin():
        org, owner, partner = await _team(session, second_owner=True)

    started = asyncio.get_running_loop().create_future()

    async def close() -> int:
        async with core.rt.sessionmaker() as closing, closing.begin():
            started.set_result(await closing.scalar(text("SELECT pg_backend_pid()")))
            try:
                await orgs.close_org(closing, org_id=org.id, actor=partner)
            except ProblemError as refused:
                return refused.status
            return 200

    async with (
        asyncio.timeout(15),
        asyncio.TaskGroup() as tasks,
        core.rt.sessionmaker() as changing,
        changing.begin(),
    ):
        await orgs.change_role(
            changing, org_id=org.id, actor=owner, user_id=partner.id, role="viewer"
        )
        result = tasks.create_task(close())
        pid = await started
        # Release the first transaction only after the second actually waits for it.
        while not await changing.scalar(
            text("SELECT pg_backend_pid() = ANY(pg_blocking_pids(:pid))"), {"pid": pid}
        ):
            assert not result.done()
            await asyncio.sleep(0.01)
    assert result.result() == 403
    async with core.rt.sessionmaker() as check:
        assert (await check.get_one(Org, org.id)).deleted_at is None
        assert await orgs.role_of(check, org.id, partner.id) == "viewer"


async def test_two_erasures_preserve_one_owner_across_shared_organizations(core: Core) -> None:
    async with core.rt.sessionmaker() as session, session.begin():
        first, owner, partner = await _team(session, second_owner=True)
        second = await orgs.create_org(
            session, user=partner, name=f"Second team {secrets.token_hex(5)}"
        )
        session.add(
            Membership(
                org_id=second.id, user_id=owner.id, role="owner", created_at=datetime.now(UTC)
            )
        )
        await session.flush()
        requests = [
            await consent.request_dsr(session, core.rt, kind="delete", user=user)
            for user in (owner, partner)
        ]
    gate = asyncio.Barrier(2)

    async def erase(request_id: str) -> bool:
        async with core.rt.sessionmaker() as worker, worker.begin():
            request = await worker.get_one(DsrRequest, request_id, with_for_update=True)
            await gate.wait()
            return await erasure.erase(worker, core.rt, request, now=request.erase_after)

    async with asyncio.timeout(25):
        results = await asyncio.gather(*(erase(r.id) for r in requests))
    assert sorted(results) == [False, True]
    survivor = requests[results.index(False)]
    async with core.rt.sessionmaker() as check:
        assert (await check.get_one(DsrRequest, survivor.id)).status == "blocked"
        assert (await check.get_one(User, survivor.user_id)).erased_at is None
        for org in (first, second):
            remaining = await check.scalars(
                select(Membership.user_id).where(
                    Membership.org_id == org.id, Membership.role == "owner"
                )
            )
            assert remaining.all() == [survivor.user_id]
