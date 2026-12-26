"""The headers of every answer, and a body larger than Core reads."""

from collections.abc import AsyncIterator

import httpx
import pytest
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response
from starlette.routing import Route

from resana_core.kit.edge import Edge

pytestmark = pytest.mark.anyio


async def _read(request: Request) -> Response:
    size = len(await request.body())
    return PlainTextResponse(str(size), headers={"Referrer-Policy": "no-referrer"})


async def _swallow(request: Request) -> Response:
    try:
        await request.body()
    except Exception:
        return PlainTextResponse("bad form", 400)
    return PlainTextResponse("ok")


def _client(https: bool = True) -> httpx.AsyncClient:
    app = Starlette(
        routes=[
            Route("/", _read, methods=["GET", "POST"]),
            Route("/form", _swallow, methods=["POST"]),
        ]
    )
    edge = Edge(app, max_body=100, https=https)
    return httpx.AsyncClient(transport=httpx.ASGITransport(edge), base_url="http://core")


async def test_every_answer_has_the_headers_and_keeps_stricter_ones() -> None:
    async with _client() as http:
        seen = await http.get("/")
        assert seen.headers["x-content-type-options"] == "nosniff"
        assert seen.headers["referrer-policy"] == "no-referrer"
        assert "max-age" in seen.headers["strict-transport-security"]
        assert (await http.get("/missing")).headers["x-content-type-options"] == "nosniff"
    async with _client(https=False) as http:
        assert "strict-transport-security" not in (await http.get("/")).headers


async def test_a_body_over_the_limit_is_refused_declared_or_not() -> None:
    async def pieces() -> AsyncIterator[bytes]:
        for _ in range(30):
            yield b"x" * 10

    async with _client() as http:
        assert (await http.post("/", content=b"x" * 100)).text == "100"
        for path in ("/", "/form"):
            for body in (b"x" * 101, pieces()):
                refused = await http.post(path, content=body)
                assert refused.status_code == 413
                assert refused.json()["code"] == "CORE_TOO_LARGE"
                assert refused.headers["x-content-type-options"] == "nosniff"
