"""Small private fixtures for the opt-in OpenSandbox installation in fleet-setup.sh."""

import asyncio
import os
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import asyncpg
from harness import Core


def _fixture_socket() -> Path:
    socket = Path(Path("/work/full26/.db").read_text().strip())
    if (
        socket.parent != Path("/tmp")  # noqa: S108 - fleet-setup owns this private directory
        or not re.fullmatch("mcpfleet-[A-Za-z0-9]+", socket.name)
        or socket.resolve() != socket
        or not (socket / "pg/PG_VERSION").is_file()
        or not (socket / ".s.PGSQL.25483").is_socket()
    ):
        raise RuntimeError("The disposable product database is unavailable")
    return socket


@asynccontextmanager
async def records(core: Core, product: str) -> AsyncIterator[asyncpg.Connection]:
    """Insert isolated examples where a public write would send or publish something.

    Only fixture authors use this connection. API and search requests use the product's
    normal restricted login. Never accept an environment-supplied application DB URL.
    """
    if (
        not __debug__
        or core.rt.settings.env != "test"
        or core.base_url != "http://127.0.0.1:25190"
        or os.environ.get("CORE_TEST_PRODUCT_FLEET") != "1"
        or os.environ.get("CORE_TEST_POPULATED_FLEET") != "1"
        or not re.fullmatch("[a-z]+", product)
        or product not in (await core.rt.registry()).products
    ):
        raise RuntimeError("A disposable local product fleet is required")
    socket = await asyncio.to_thread(_fixture_socket)
    name = "test_mcp_" + product
    db = await asyncpg.connect(
        host=str(socket), port=25483, user="postgres", database=name, timeout=5, command_timeout=10
    )
    try:
        if await db.fetchval("SELECT current_database()") != name:
            raise RuntimeError("Unexpected fixture database")
        if await db.fetchval("SHOW data_directory") != str(socket / "pg"):
            raise RuntimeError("Unexpected fixture data directory")
        async with db.transaction():
            yield db
    finally:
        await db.close()
