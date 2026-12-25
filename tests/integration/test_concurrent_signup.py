"""Repeated signup requests must not create duplicate accounts or return server errors."""

import asyncio
import secrets

import httpx
from harness import Core, _csrf
from sqlalchemy import func, select

from resana_core.models import User


async def test_two_tabs_register_one_address(core: Core) -> None:
    email = f"signup.{secrets.token_hex(6)}@resana.test"
    password = secrets.token_urlsafe(20) + "Aa1!"
    ready = asyncio.Barrier(2)

    async def submit() -> int:
        async with httpx.AsyncClient(base_url=core.base_url) as browser:
            page = await browser.get("/signup")
            form = {
                "name": "New member",
                "email": email,
                "password": password,
                "csrf": _csrf(page.text),
                "accept": "yes",
            }
            await asyncio.wait_for(ready.wait(), timeout=5)
            response = await browser.post("/signup", data=form)
            return response.status_code

    results = await asyncio.gather(submit(), submit())
    assert results == [200, 200]
    async with core.rt.sessionmaker() as session:
        count = await session.scalar(
            select(func.count()).select_from(User).where(User.email == email)
        )
        assert count == 1
