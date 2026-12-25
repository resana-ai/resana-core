"""A product discovery can invalidate the registry as another database session closes."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
from harness import Core
from sqlalchemy.ext.asyncio import AsyncSession


async def test_registry_invalidation_during_session_close(
    core: Core, monkeypatch: pytest.MonkeyPatch
) -> None:
    rt = core.rt
    sessions = rt.sessionmaker
    attempts = 0

    @asynccontextmanager
    async def opening() -> AsyncIterator[AsyncSession]:
        nonlocal attempts
        attempts += 1
        async with sessions() as session:
            yield session
        if attempts == 1:
            # Simulate the next product committing its description at exactly
            # the point at which the first reader would cache a stale result.
            rt.invalidate_registry()

    rt.invalidate_registry()
    monkeypatch.setattr(rt, "sessionmaker", opening)
    first = await rt.registry()
    assert "tik" in first.products
    assert attempts == 2

    rt.invalidate_registry()
    others = await asyncio.gather(*(rt.registry() for _ in range(17)))
    assert all(loaded is others[0] for loaded in others)
    assert attempts == 3
