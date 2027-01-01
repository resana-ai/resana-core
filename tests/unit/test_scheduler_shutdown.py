"""Exercise a complete leader term without a database or wall-clock sleep."""

import asyncio
from collections.abc import Awaitable, Callable
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from resana_core.runtime import Runtime
from resana_core.workers import scheduler

pytestmark = pytest.mark.anyio


def _start(
    monkeypatch: pytest.MonkeyPatch,
    job: Callable[[Runtime], Awaitable[int]],
    catalog: Callable[[asyncio.Event], Awaitable[None]] | None = None,
    *,
    heartbeat: bool = False,
) -> tuple[asyncio.Event, Mock, asyncio.Task[None]]:
    connection = Mock()
    connection.is_closed.return_value = False
    connection.fetchval = AsyncMock(side_effect=[True, ConnectionError("session lost")])
    connection.close = AsyncMock()
    monkeypatch.setattr(scheduler.asyncpg, "connect", AsyncMock(return_value=connection))
    monkeypatch.setattr(scheduler, "jobs", lambda _: [scheduler.Job("test", 3600, job)])
    rt = Mock(spec=Runtime)
    rt.settings = SimpleNamespace(
        session_dsn="unused",
        scheduler_standby_seconds=0.01 if heartbeat else 3600,
        ai_catalog_refresh_hours=1 if catalog else 0,
    )
    rt.ai = SimpleNamespace(catalog_loop=catalog)
    stop = asyncio.Event()
    return stop, connection, asyncio.create_task(scheduler.elect(rt, stop, {}))


async def test_stop_finishes_the_transaction_and_catalog_before_unlocking(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = asyncio.Event()
    draining = asyncio.Event()
    release = asyncio.Event()
    completed: list[str] = []

    async def tick(_: Runtime) -> int:
        started.set()
        await release.wait()
        completed.append("job")
        return 1

    async def catalog(stopping: asyncio.Event) -> None:
        await stopping.wait()
        draining.set()
        await release.wait()
        completed.append("catalog")

    stop, connection, leader = _start(monkeypatch, tick, catalog)
    async with asyncio.timeout(3):
        await started.wait()
        stop.set()
        await draining.wait()
        connection.close.assert_not_awaited()
        release.set()
        await leader
    assert sorted(completed) == ["catalog", "job"]
    connection.close.assert_awaited_once()
    callback = connection.add_termination_listener.call_args.args[0]
    connection.remove_termination_listener.assert_called_once_with(callback)


async def test_busy_stop_blocks_the_next_batch(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    async def tick(_: Runtime) -> int:
        nonlocal calls
        calls += 1
        stop.set()
        return int(calls == 1)

    stop, _, leader = _start(monkeypatch, tick)
    await asyncio.wait_for(leader, timeout=3)
    assert calls == 1


async def test_cancelled_lock_attempt_closes_session(monkeypatch: pytest.MonkeyPatch) -> None:
    requested = asyncio.Event()

    async def pending(_query: str, _key: int) -> bool:
        requested.set()
        await asyncio.Event().wait()
        return True

    tick = AsyncMock(return_value=0)
    _, connection, leader = _start(monkeypatch, tick)
    connection.fetchval.side_effect = pending
    async with asyncio.timeout(3):
        await requested.wait()
        leader.cancel()
        with pytest.raises(asyncio.CancelledError):
            await leader
    connection.fetchval.assert_awaited_once_with(
        "SELECT pg_try_advisory_lock($1)", scheduler.LEADER_LOCK
    )
    connection.close.assert_awaited_once()
    tick.assert_not_awaited()


@pytest.mark.parametrize(
    "cause", ["deadline", "disconnect", "heartbeat", "cancel", "cancel_rollback"]
)
async def test_forced_exit_waits_for_rollback_before_releasing_the_session(
    monkeypatch: pytest.MonkeyPatch, cause: str
) -> None:
    started = asyncio.Event()
    draining = asyncio.Event()
    cancelled = asyncio.Event()
    rollback = asyncio.Event()
    rolled_back = asyncio.Event()

    async def tick(_: Runtime) -> int:
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.set()
            await rollback.wait()
            rolled_back.set()
            raise
        return 0

    async def catalog(stopping: asyncio.Event) -> None:
        await stopping.wait()
        draining.set()

    # No real deadline can expire in the session-loss and caller-cancellation cases.
    monkeypatch.setattr(scheduler, "_DRAIN_SECONDS", 0 if cause == "deadline" else 3600)
    heartbeat = cause in {"heartbeat", "cancel_rollback"}
    stop, connection, leader = _start(monkeypatch, tick, catalog, heartbeat=heartbeat)
    async with asyncio.timeout(3):
        try:
            await started.wait()
            if not heartbeat:
                stop.set()
            if cause in {"disconnect", "cancel"}:
                await draining.wait()
                if cause == "disconnect":
                    connection.add_termination_listener.call_args.args[0](connection)
                else:
                    leader.cancel()
            await cancelled.wait()
            connection.close.assert_not_awaited()
            if heartbeat:
                connection.fetchval.assert_awaited_with("SELECT 1")
                assert not stop.is_set()
            if cause == "cancel_rollback":
                leader.cancel()
        finally:
            stop.set()
            rollback.set()
        if cause in {"cancel", "cancel_rollback"}:
            with pytest.raises(asyncio.CancelledError):
                await leader
        else:
            await leader
    assert rolled_back.is_set()
    connection.close.assert_awaited_once()
