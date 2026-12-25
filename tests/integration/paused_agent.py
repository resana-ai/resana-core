"""A real child worker halted after reading an approval, before any outward call."""

import asyncio
import os
import signal
import sys
from pathlib import Path

from resana_core.agents.runtime import AgentWorker, LeaseLostError
from resana_core.runtime import Runtime
from resana_core.settings import get_settings


async def pause_after_claim(run_id: str, ready: Path) -> None:
    rt = Runtime.build(get_settings())
    await rt.start()
    try:
        worker = AgentWorker(rt)
        assert await worker.claim() == run_id
        state, definition = await worker._load(run_id)
        await asyncio.to_thread(ready.touch)
        os.kill(os.getpid(), signal.SIGSTOP)
        try:
            await worker._advance(state, definition)
        except LeaseLostError:
            return
        raise AssertionError("the stale worker retained control of an approved offer")
    finally:
        await rt.stop()


if __name__ == "__main__":
    asyncio.run(pause_after_claim(sys.argv[1], Path(sys.argv[2])))
