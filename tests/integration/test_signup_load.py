"""Run verified signup bursts only on the disposable Core integration stack."""

import asyncio
import os
import time

import pytest
from harness import Core, new_org, sign_up


@pytest.mark.skipif(os.environ.get("CORE_TEST_SIGNUP_LOAD") != "1", reason="isolated load sample")
async def test_concurrent_signups(core: Core) -> None:
    assert core.rt.settings.env == "test"
    assert core.base_url.startswith("http://127.0.0.1:")
    n, rounds = 8, int(os.environ.get("CORE_TEST_SIGNUP_WAVES", "6"))
    assert 1 <= rounds <= 60
    health: list[float] = []
    journeys: list[float] = []
    observations: list[float] = []

    async def heartbeat() -> None:
        while True:
            start = time.monotonic()
            await asyncio.sleep(0.02)
            observations.append(time.monotonic() - start - 0.02)
            start = time.monotonic()
            response = await core.http.get("/livez")
            health.append(time.monotonic() - start)
            assert response.status_code == 200

    async def applicant(index: int) -> tuple[str, str]:
        start = time.monotonic()
        person = await sign_up(core, f"Applicant {index}")
        try:
            org = await new_org(core, person, f"Team {index}", install=False)
            journeys.append(time.monotonic() - start)
            return person.user_id, org
        finally:
            await person.browser.aclose()

    accounts: set[str] = set()
    companies: set[str] = set()
    task = asyncio.create_task(heartbeat())
    try:
        for wave in range(rounds):
            async with asyncio.timeout(40):
                completed = await asyncio.gather(*(applicant(wave * n + i) for i in range(n)))
            accounts.update(user for user, _ in completed)
            companies.update(org for _, org in completed)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert len(accounts) == rounds * n
    assert len(companies) == rounds * n
    assert len(health) >= rounds
    for name, samples in (
        ("journey", journeys),
        ("liveness", health),
        ("event_loop_lag", observations),
    ):
        print(
            "SIGNUP_SAMPLE",
            name,
            len(samples),
            "p95_ms",
            round(sorted(samples)[int(0.95 * len(samples))] * 1000),
            "max_ms",
            round(max(samples) * 1000),
            flush=True,
        )
