"""Use actual product credentials to settle holds through the platform API."""

import asyncio
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from harness import Core, new_org, service, sign_up
from sqlalchemy import text, update
from sqlalchemy.ext.asyncio import AsyncSession

from resana_core.errors import ProblemError
from resana_core.models import UsageReservation
from resana_core.services import billing


async def test_hold_is_a_limit_and_a_receipt_survives_release(core: Core) -> None:
    owner = await sign_up(core, "Reservation Owner")
    org = await new_org(core, owner, "Reservation Settlement")
    auth = await service(core, "fori-api")
    usage = "/platform/v1/usage"
    base = {"org_id": org, "unit": "sms"}

    async def hold(key: str, amount: int = 2, unit: str = "sms") -> httpx.Response:
        return await core.http.post(
            usage + "/reservations",
            json={**base, "unit": unit, "quantity": amount},
            headers={**auth, "Idempotency-Key": key},
        )

    async def use(reservation: str, key: str, amount: int = 1) -> httpx.Response:
        return await core.http.post(
            usage,
            json={**base, "reservation_id": reservation, "quantity": amount},
            headers={**auth, "Idempotency-Key": key},
        )

    async def release(reservation: str) -> int:
        response = await core.http.delete(
            usage + "/reservations/" + reservation, params={"org_id": org}, headers=auth
        )
        assert response.status_code == 200
        return int(response.json()["freed"])

    reserved = (await hold("first")).json()["id"]
    assert (await use("", "empty")).status_code == 422
    assert (await use(reserved, "too-much", 3)).status_code == 409
    # A refusal cannot burn the key or spend any of the hold.
    assert (await use(reserved, "too-much")).json()["replayed"] is False
    assert (await use(reserved, "too-much", 2)).status_code == 409
    assert await release(reserved) == 1
    assert await release(reserved) == 0
    assert (await use(reserved, "too-much")).json()["replayed"] is True
    assert (await use(reserved, "new")).status_code == 409

    expired = (await hold("second")).json()["id"]
    assert (await use(expired, "too-much")).status_code == 409
    assert (await use(expired, "early")).status_code == 202
    async with core.rt.sessionmaker() as session, session.begin():
        await session.execute(
            update(UsageReservation)
            .where(UsageReservation.id == expired)
            .values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
        )
    assert (await use(expired, "early")).json()["replayed"] is True
    assert (await use(expired, "late")).status_code == 409
    assert await release(expired) == 0

    race = (await hold("last", 1)).json()["id"]
    a, b = await asyncio.gather(use(race, "left"), use(race, "right"))
    assert sorted((a.status_code, b.status_code)) == [202, 409]
    winner = "left" if a.status_code == 202 else "right"
    assert (await use(race, winner)).json()["replayed"] is True
    assert (await hold("rest", 297)).status_code == 201
    assert (await hold("beyond", 1)).status_code == 402

    other = (await hold("x" * 200, 1, "reports_exported")).json()["id"]
    twins = await asyncio.gather(
        use_other(core, org, auth, other), use_other(core, org, auth, other)
    )
    assert sorted(r.json()["replayed"] for r in twins) == [False, True]
    assert (await hold("x" * 201, 1, "reports_exported")).status_code == 422
    shared = await asyncio.gather(hold("cross-unit", 1, "a"), hold("cross-unit", 1, "b"))
    assert sorted(r.status_code for r in shared) == [201, 409]
    await owner.browser.aclose()


async def use_other(core: Core, org: str, auth: dict[str, str], reservation: str) -> httpx.Response:
    return await core.http.post(
        "/platform/v1/usage",
        json={"org_id": org, "unit": "reports_exported", "reservation_id": reservation},
        headers={**auth, "Idempotency-Key": "y" * 200},
    )


async def test_settlement_cannot_split_a_quota_read(
    core: Core, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await sign_up(core, "Settlement Owner")
    org = await new_org(core, owner, "Quota Transfer")
    sessions = core.rt.sessionmaker
    args = {"org_id": org, "product": "fori", "unit": "sms"}
    async with sessions() as session, session.begin():
        hold = await billing.reserve(session, **args, quantity=300, seconds=60, key="full")

    # Pause exactly after reading usage. Either settlement blocks behind the
    # reader or it finishes, in which case the reader would overbook.
    original = billing.usage
    ready = asyncio.Event()
    pid: asyncio.Future[int] = asyncio.get_running_loop().create_future()

    async def settle() -> None:
        await ready.wait()
        async with sessions() as writer, writer.begin():
            pid.set_result(await writer.scalar(text("SELECT pg_backend_pid()")))
            await billing.use_reserved(writer, hold["id"], **args, quantity=300, key="delivered")

    async def pause(session: AsyncSession, org_id: str, product: str) -> dict[str, int]:
        result = await original(session, org_id, product)
        ready.set()
        writer_pid = await pid
        while not task.done():
            blocked = await session.scalar(
                text("SELECT pg_backend_pid() = ANY(pg_blocking_pids(:pid))"), {"pid": writer_pid}
            )
            if blocked:
                break
            await asyncio.sleep(0.01)
        return result

    monkeypatch.setattr(billing, "usage", pause)
    async with asyncio.timeout(10), asyncio.TaskGroup() as workers:
        task = workers.create_task(settle())
        with pytest.raises(ProblemError) as error:
            async with sessions() as reader, reader.begin():
                await billing.reserve(reader, **args, quantity=1, seconds=60, key="one-more")
        assert error.value.status == 402
    await owner.browser.aclose()
