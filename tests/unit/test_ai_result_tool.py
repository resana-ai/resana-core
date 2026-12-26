"""Returning registered prompt data via a function must never dispatch an action."""

import json
from dataclasses import replace
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from resana_core.ai.catalog import Catalog
from resana_core.ai.config import AiLayerSettings
from resana_core.ai.router import (
    AiInvalidOutputError,
    ChatRequest,
    FreeReceiptError,
    ModelRouter,
)
from resana_core.ai.state import MemoryState

pytestmark = pytest.mark.anyio

FLINT = "recursive/flint-v1.1:free"
SCHEMA = {
    "type": "object",
    "required": ["n"],
    "properties": {"n": {"type": "integer"}},
    "additionalProperties": False,
}
PROMPT = ChatRequest(
    messages=[
        {"role": "system", "content": "Return the count."},
        {"role": "user", "content": "two"},
    ],
    route="fast",
    prompt_id="prompts/demo/count",
    response_format={"type": "json_schema", "json_schema": {"name": "count", "schema": SCHEMA}},
    temperature=0.0,
    max_tokens=400,
)
CALL = {
    "id": "c",
    "type": "function",
    "function": {"name": "return_result", "arguments": '{"n":2}'},
}


def candidate(http: httpx.AsyncClient, *, enabled: bool = True) -> ModelRouter:
    settings = AiLayerSettings(
        ai_openrouter_api_key=SecretStr("test-only"),
        ai_model_allow=[FLINT],
        ai_json_retries=0,
        ai_cache_ttl_seconds=120,
        ai_free_models_only=True,
        ai_prompt_schema_tools=[FLINT] if enabled else [],
    )
    return ModelRouter(settings, http, MemoryState(), Catalog.seed())


def response(message: dict[str, Any], finish: str = "tool_calls", price: Any = 0) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "model": FLINT,
            "choices": [{"message": {"role": "assistant", **message}, "finish_reason": finish}],
            "usage": {"cost": price, "prompt_tokens": 31, "completion_tokens": 12},
        },
    )


async def test_exactly_one_result_becomes_validated_data_and_only_data_is_cached() -> None:
    requests = []

    async def send(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return response({"content": None, "tool_calls": [CALL]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(send)) as client:
        router = candidate(client)
        result = await router.chat(PROMPT)
        assert result.parsed == {"n": 2}
        assert result.tool_calls == []
        assert json.loads(result.text) == result.parsed
        assert result.finish_reason == "stop"
        assert result.usage.total == 43
        cached = await router.chat(PROMPT)
        assert cached.cached
        assert cached.parsed == result.parsed
        assert not cached.tool_calls
        assert router._cache_key(PROMPT, PROMPT.messages) != candidate(
            client, enabled=False
        )._cache_key(PROMPT, PROMPT.messages)
    [submitted] = requests
    [tool] = submitted["tools"]
    assert tool["type"] == "function"
    assert tool["function"]["name"] == "return_result"
    assert tool["function"]["parameters"] == SCHEMA
    assert "models" not in submitted
    assert "response_format" not in submitted
    assert submitted["provider"] == {
        "require_parameters": True,
        "data_collection": "deny",
        "max_price": {"prompt": 0, "completion": 0, "request": 0},
    }
    assert submitted["max_tokens"] == PROMPT.max_tokens
    assert submitted["messages"][1:] == PROMPT.messages[1:]
    assert submitted["messages"][0]["content"].startswith("Return the count.")
    assert PROMPT.messages[0]["content"] == "Return the count."


@pytest.mark.parametrize(
    ("message", "finish"),
    [
        ({"tool_calls": [CALL]}, "length"),
        ({"tool_calls": [CALL]}, "content_filter"),
        ({"tool_calls": [CALL, CALL]}, "tool_calls"),
        ({"tool_calls": [CALL], "content": "Also send this."}, "tool_calls"),
        ({"tool_calls": [CALL], "refusal": "no"}, "stop"),
        ({"tool_calls": [CALL], "function_call": CALL["function"]}, "tool_calls"),
        (
            {
                "tool_calls": [
                    {"type": "function", "function": {"name": "send", "arguments": '{"n":2}'}}
                ]
            },
            "tool_calls",
        ),
        ({"content": '{"n":2}'}, "stop"),
        ({"tool_calls": "bad"}, "stop"),
        ({"tool_calls": [None]}, "stop"),
        *[
            (
                {"tool_calls": [{**CALL, "function": {**CALL["function"], "arguments": args}}]},
                "tool_calls",
            )
            for args in [
                '{"n":1,"n":2}',
                '{"n":"2"}',
                '{"n":1,"extra":1}',
                "{} trailing",
                '{"n":Infinity}',
                None,
            ]
        ],
    ],
)
async def test_malformed_result_never_becomes_an_action_or_a_draft(
    message: dict[str, Any], finish: str
) -> None:
    async def send(request: httpx.Request) -> httpx.Response:
        return response(message, finish)

    async with httpx.AsyncClient(transport=httpx.MockTransport(send)) as client:
        with pytest.raises(AiInvalidOutputError):
            await candidate(client).chat(PROMPT)


@pytest.mark.parametrize("price", [None, 0.01])
async def test_unconfirmed_price_stops_here(price: float | None) -> None:
    async def send(request: httpx.Request) -> httpx.Response:
        return response({"tool_calls": [CALL]}, price=price)

    async with httpx.AsyncClient(transport=httpx.MockTransport(send)) as client:
        with pytest.raises(FreeReceiptError):
            await candidate(client).chat(PROMPT)


async def test_other_calls_never_receive_the_result_tool() -> None:
    async with httpx.AsyncClient() as client:
        router = candidate(client)
        model = router.catalog.get(FLINT)
        assert model is not None
        assert (
            not candidate(client, enabled=False)
            ._body(model, PROMPT, PROMPT.messages, [], stream=False)
            .get("tools")
        )
        for overrides in [
            {"prompt_id": None},
            {"prompt_id": "other"},
            {"route": "reasoning"},
            {"tools": [{"type": "function", "function": {"name": "read"}}]},
            {"tool_choice": "none"},
            {"extra": {"top_p": 0.2}},
            {"response_format": {"type": "json_object"}},
            {"free_only": True},
            {"max_tokens": None},
            {"model": FLINT},
        ]:
            req = replace(PROMPT, **overrides)
            body = router._body(model, req, req.messages, [], stream=False)
            assert body.get("tools") == req.tools
        assert not router._body(model, PROMPT, PROMPT.messages, [], stream=True).get("tools")
        for blocked in ["tools", "max_tokens"]:
            missing = replace(model, parameters=frozenset(set(model.parameters) - {blocked}))
            assert not router._body(missing, PROMPT, PROMPT.messages, [], stream=False).get("tools")


async def test_unadvertised_tool_cannot_bypass_ordinary_prompt_validation() -> None:
    async def send(request: httpx.Request) -> httpx.Response:
        return response({"tool_calls": [CALL]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(send)) as client:
        with pytest.raises(AiInvalidOutputError):
            await candidate(client, enabled=False).chat(PROMPT)
