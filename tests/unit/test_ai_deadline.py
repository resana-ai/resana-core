"""One limit for a whole AI call: over every model tried, every correction and all waiting.

A stand-in model answers slowly; on 24 December a call took 166 s under a "90 s" limit because the
correction of a wrong JSON answer got a second full limit of its own."""

import asyncio
import json
import time
from collections.abc import AsyncIterator, Awaitable, Callable

import httpx
import pytest
from pydantic import SecretStr

from resana_core.ai.catalog import Catalog
from resana_core.ai.config import AiLayerSettings
from resana_core.ai.router import (
    AiInvalidOutputError,
    AiUnavailableError,
    ChatRequest,
    ModelRouter,
)
from resana_core.ai.state import MemoryState

pytestmark = pytest.mark.anyio

SCHEMA = {
    "type": "json_schema",
    "json_schema": {
        "name": "answer",
        "schema": {
            "type": "object",
            "properties": {"n": {"type": "integer"}},
            "required": ["n"],
        },
    },
}


def _says(text: str) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})


async def _with(
    answer: Callable[[int], Awaitable[httpx.Response]],
    use: Callable[[ModelRouter], Awaitable[None]],
    *,
    limit: float,
    first: float = 55.0,
    only: list[str] | None = None,
) -> tuple[list[str], float]:
    """(the models asked, seconds taken) while ``use`` talks to a stand-in model."""
    asked: list[str] = []

    async def handle(request: httpx.Request) -> httpx.Response:
        asked.append(json.loads(request.content)["model"])
        return await answer(len(asked))

    settings = AiLayerSettings(
        ai_openrouter_api_key=SecretStr("test-only"),
        ai_timeout_seconds=limit,
        ai_min_attempt_seconds=limit / 3,
        ai_first_attempt_seconds=first,
        ai_model_allow=only or [],
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        router = ModelRouter(settings, http, MemoryState(), Catalog.seed())
        started = time.monotonic()
        await use(router)
        return asked, time.monotonic() - started


def _request(**more: object) -> ChatRequest:
    request = ChatRequest(messages=[{"role": "user", "content": "hi"}], route="fast")
    for name, value in more.items():
        setattr(request, name, value)
    return request


async def test_a_correction_gets_only_the_time_that_is_left() -> None:
    async def answer(n: int) -> httpx.Response:
        await asyncio.sleep(0.8)
        return _says("no json")

    async def use(router: ModelRouter) -> None:
        with pytest.raises(AiInvalidOutputError):
            await router.chat(_request(response_format=SCHEMA))

    asked, seconds = await _with(answer, use, limit=1.0)
    assert len(asked) == 1  # 0.2 s are too few for a correction or another model
    assert seconds < 1.5


async def test_a_correction_is_asked_when_there_is_time() -> None:
    async def answer(n: int) -> httpx.Response:
        return _says("no json" if n == 1 else '{"n": 3}')

    async def use(router: ModelRouter) -> None:
        assert (await router.chat(_request(response_format=SCHEMA))).parsed == {"n": 3}

    asked, _ = await _with(answer, use, limit=5.0)
    assert len(asked) == 2


async def test_a_slow_model_does_not_start_a_second_limit() -> None:
    async def answer(n: int) -> httpx.Response:
        await asyncio.sleep(30)
        return _says("late")

    async def use(router: ModelRouter) -> None:
        with pytest.raises(AiUnavailableError) as caught:
            await router.chat(_request())
        assert "no time left for another model" in caught.value.attempts

    asked, seconds = await _with(answer, use, limit=1.0)
    assert len(asked) == 1
    assert seconds < 2


async def test_a_quick_failure_leaves_time_for_the_next_model() -> None:
    async def answer(n: int) -> httpx.Response:
        if n == 1:
            return httpx.Response(429, json={"error": {"message": "busy"}})
        return _says("ok")

    async def use(router: ModelRouter) -> None:
        assert (await router.chat(_request())).text == "ok"

    asked, _ = await _with(answer, use, limit=5.0)
    assert len(set(asked)) == 2


async def test_a_callers_shorter_limit_is_not_held_against_the_model() -> None:
    async def answer(n: int) -> httpx.Response:
        await asyncio.sleep(30)
        return _says("late")

    async def use(router: ModelRouter) -> None:
        with pytest.raises(AiUnavailableError):
            await router.chat(_request(seconds=0.5))
        name = router.rank(_request())[0].id
        assert (await router.state.breaker(name)).failures == 0

    asked, seconds = await _with(answer, use, limit=20.0)
    assert len(asked) == 1
    assert seconds < 2


async def test_keepalives_do_not_hold_a_stream_open() -> None:
    class Alive(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            for _ in range(200):
                await asyncio.sleep(0.1)
                yield b": still working\n\n"

    async def answer(n: int) -> httpx.Response:
        return httpx.Response(200, stream=Alive())

    async def use(router: ModelRouter) -> None:
        with pytest.raises(AiUnavailableError):
            await anext(aiter(router.stream(_request())))

    asked, seconds = await _with(answer, use, limit=1.0)
    assert len(asked) == 1
    assert seconds < 2


async def test_a_steps_limit_also_ends_a_stream_that_keeps_talking() -> None:
    class Endless(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            for n in range(300):
                await asyncio.sleep(0.1)
                yield f'data: {{"choices": [{{"delta": {{"content": "{n} "}}}}]}}\n\n'.encode()

    async def answer(n: int) -> httpx.Response:
        return httpx.Response(200, stream=Endless())

    heard: list[dict[str, object]] = []

    async def listen(router: ModelRouter) -> None:
        async for chunk in router.stream(_request(seconds=1.5)):
            heard.append(chunk)  # noqa: PERF401 (kept although the stream ends in an error)

    async def use(router: ModelRouter) -> None:
        with pytest.raises(AiUnavailableError, match="deadline"):
            await listen(router)

    # the step's own limit (150 s in a run) is the one that counts, also above a model's limit
    asked, seconds = await _with(answer, use, limit=1.0)
    assert len(asked) == 1
    assert heard
    assert 1.2 < seconds < 2.5


ONE = ["recursive/flint-v1.1:free"]


async def test_one_allowed_attempt_gets_the_whole_call_deadline() -> None:
    async def answer(n: int) -> httpx.Response:
        await asyncio.sleep(0.45)
        return _says("ok")

    async def use(router: ModelRouter) -> None:
        router.settings.ai_max_candidates = 1
        assert (await router.chat(_request())).text == "ok"

    asked, _ = await _with(answer, use, limit=2.0, first=0.1, only=ONE)
    assert asked == ONE


async def test_a_stuck_model_is_asked_again_with_the_rest_of_the_time() -> None:
    async def answer(n: int) -> httpx.Response:
        if n == 1:
            await asyncio.sleep(120)
        return _says("ok")

    async def use(router: ModelRouter) -> None:
        done = await router.chat(_request())
        assert done.text == "ok"
        assert done.attempts
        assert "timeout" in done.attempts[0]

    asked, seconds = await _with(answer, use, limit=60.0, first=1.0, only=ONE)
    assert asked == ONE * 2
    assert 0.9 < seconds < 20


async def test_a_lost_connection_is_tried_again_at_once_and_only_once() -> None:
    async def lost(n: int) -> httpx.Response:
        raise httpx.ConnectError("gone")

    async def use(router: ModelRouter) -> None:
        with pytest.raises(AiUnavailableError):
            await router.chat(_request())

    asked, seconds = await _with(lost, use, limit=60.0, only=ONE)
    assert asked == ONE * 2
    assert seconds < 20


async def test_a_stream_that_does_not_begin_is_asked_again() -> None:
    class Silent(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            await asyncio.sleep(1)  # the connection is slow too, which says nothing about time left
            yield b": still working\n\n"
            await asyncio.sleep(120)

    async def answer(n: int) -> httpx.Response:
        if n == 1:
            return httpx.Response(200, stream=Silent())
        line = b'data: {"choices": [{"delta": {"content": "ok"}}]}\n\ndata: [DONE]\n\n'
        return httpx.Response(200, content=line)

    async def use(router: ModelRouter) -> None:
        first = await anext(aiter(router.stream(_request())))
        assert first["choices"][0]["delta"]["content"] == "ok"

    asked, seconds = await _with(answer, use, limit=60.0, first=1.0, only=ONE)
    assert asked == ONE * 2
    assert seconds < 20


async def test_registered_prompt_budget_is_isolated_from_chat_and_intentional_reasoning() -> None:
    from dataclasses import replace

    from resana_core.ai.catalog import ModelInfo

    async def answer(n: int) -> httpx.Response:
        pytest.fail("body inspection must never make an HTTP request")

    async def use(router: ModelRouter) -> None:
        model = ModelInfo(
            id="sandbox/structured:free",
            parameters=frozenset({"response_format", "reasoning"}),
        )
        request = _request(
            prompt_id="prompts/kadr/job_brief",
            response_format=SCHEMA,
            max_tokens=800,
            temperature=0,
        )

        def body(req: ChatRequest, info: ModelInfo = model) -> dict:
            return router._body(info, req, [], [], stream=False)

        default = {"effort": "low", "exclude": True}
        assert body(request)["reasoning"] == default
        old = router._cache_key(request, [])
        router.settings.ai_prompt_reasoning_tokens = {model.id: 256}
        assert body(request)["reasoning"] == {"max_tokens": 256, "exclude": True}
        assert body(request)["max_tokens"] == 800
        assert old != router._cache_key(request, [])
        assert body(replace(request, prompt_id=None))["reasoning"] == default
        assert body(request, replace(model, id="elsewhere/free"))["reasoning"] == default
        assert body(request, replace(model, provider="private"))["reasoning"] == default
        assert body(replace(request, route="reasoning"))["reasoning"]["effort"] == "high"
        assert body(replace(request, max_tokens=128))["reasoning"] == default
        assert body(request, replace(model, max_output=140))["reasoning"] == default
        assert body(replace(request, extra={"reasoning": {"effort": "high"}}))["reasoning"] == {
            "effort": "high"
        }
        assert "reasoning" not in body(request, replace(model, parameters=frozenset()))
        router.settings.ai_prompt_reasoning_tokens = {model.id: 0}
        assert body(request)["reasoning"] == default
        optional = replace(model, reasoning_off=True)
        assert body(request, optional)["reasoning"] == {"effort": "none", "exclude": True}
        assert body(replace(request, prompt_id=None), optional)["reasoning"] == default
        assert body(replace(request, route="reasoning"), optional)["reasoning"]["effort"] == "high"
        assert body(request, replace(optional, provider="private"))["reasoning"] == default
        assert body(replace(request, extra={"reasoning": {"effort": "high"}}), optional)[
            "reasoning"
        ] == {"effort": "high"}
        assert old != router._cache_key(request, [])

    asked, _ = await _with(answer, use, limit=10)
    assert asked == []


async def test_model_calls_do_not_share_provider_cookies_on_the_next_turn() -> None:
    seen: list[str] = []
    observed: list[bool] = []

    async def handle(request: httpx.Request) -> httpx.Response:
        assert "cookie" not in request.headers
        assert request.headers["authorization"] == "Bearer ephemeral"
        seen.append(request.url.path)
        if json.loads(request.content).get("stream"):
            return httpx.Response(
                200,
                content=(
                    b'data: {"choices":[{"delta":{"content":"ok"},"finish_reason":"stop"}]}\n\n'
                    b"data: [DONE]\n\n"
                ),
            )
        answer = _says("ok")
        answer.headers["set-cookie"] = "preference=example; Path=/"
        return answer

    async def observe(request: httpx.Request) -> None:
        observed.append("cookie" in request.headers)

    settings = AiLayerSettings(ai_openrouter_api_key=SecretStr("ephemeral"))
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handle), event_hooks={"request": [observe]}
    ) as http:
        router = ModelRouter(settings, http, MemoryState(), Catalog.seed())
        assert (await router.chat(_request())).text == "ok"
        assert http.cookies.get("preference") == "example"
        assert (await router.chat(_request())).text == "ok"
        chunks = [part async for part in router.stream(_request())]
        assert chunks
        assert len(seen) == 3
        assert observed == [False, False, False]
        assert http.cookies.get("preference") == "example"


async def test_minimal_effort_is_explicit_and_has_a_separate_cache_entry() -> None:
    from resana_core.ai.catalog import ModelInfo
    from resana_core.ai.config import RouteSettings

    model = ModelInfo(
        id="sandbox/mandatory:free",
        parameters=frozenset({"response_format", "reasoning"}),
    )
    request = _request(
        prompt_id="prompts/kadr/job_brief",
        response_format=SCHEMA,
        max_tokens=800,
        temperature=0,
    )
    settings = AiLayerSettings(ai_cache_ttl_seconds=60)
    async with httpx.AsyncClient() as http:
        baseline = ModelRouter(settings, http, MemoryState(), Catalog.seed())
        previous = baseline._cache_key(request, [])
        assert previous is not None
        assert baseline._body(model, request, [], [], stream=False)["reasoning"]["effort"] == "low"
        route = settings.ai_routes["fast"].model_dump()
        settings.ai_routes["fast"] = RouteSettings.model_validate(
            {**route, "reasoning_effort": "minimal"}
        )
        router = ModelRouter(settings, http, MemoryState(), Catalog.seed())
        body = router._body(model, request, [], [], stream=False)
        assert body["reasoning"] == {"effort": "minimal", "exclude": True}
        assert body["max_tokens"] == 800
        assert router._cache_key(request, []) != previous
        assert router.route_specs["smart"].reasoning_effort == "medium"
        assert router.route_specs["reasoning"].reasoning_effort == "high"
        router.settings.ai_prompt_reasoning_tokens = {model.id: 128}
        assert router._body(model, request, [], [], stream=False)["reasoning"] == {
            "max_tokens": 128,
            "exclude": True,
        }
