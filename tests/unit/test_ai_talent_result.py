"""The Talent response formatter produces data only and never exposes an operation."""

import json
from dataclasses import replace
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from resana_core.ai.catalog import Catalog
from resana_core.ai.config import AiLayerSettings
from resana_core.ai.router import (
    AiRequestError,
    AiUnavailableError,
    ChatRequest,
    FreeReceiptError,
    ModelRouter,
)
from resana_core.ai.state import MemoryState
from resana_core.services.assist import CORRECTION_SCHEMA

pytestmark = pytest.mark.anyio
MODEL = "recursive/flint-v1.1:free"
MESSAGES = [
    {"role": "system", "content": "Provide the requested draft."},
    {"role": "user", "content": "I practise Python."},
]
LETTER = ChatRequest(
    product="jooya",
    route="fast",
    free_only=True,
    max_tokens=2200,
    messages=MESSAGES,
    response_format={"type": "json_object", "name": "jooya_letter"},
)
FIX = ChatRequest(
    product="masir",
    route="fast",
    masir_week_fix=True,
    org_id="org_synthetic",
    temperature=0.1,
    max_tokens=4000,
    messages=MESSAGES,
    response_format={
        "type": "json_schema",
        "json_schema": {"name": "resana_refine", "strict": False, "schema": CORRECTION_SCHEMA},
    },
)


def router(http: httpx.AsyncClient, *, enabled: bool = True) -> ModelRouter:
    settings = AiLayerSettings(
        ai_openrouter_api_key=SecretStr("offline-test"),
        ai_model_allow=[MODEL],
        ai_openrouter_data_collection="deny",
        ai_openrouter_fallback_models=True,
        ai_free_models_only=True,
        ai_json_retries=1,
        ai_talent_schema_tools=[MODEL] if enabled else [],
    )
    return ModelRouter(settings, http, MemoryState(), Catalog.seed())


def response(field: str, value: str) -> dict[str, Any]:
    call = {
        "type": "function",
        "function": {
            "name": "return_result",
            "arguments": json.dumps({field: value}, ensure_ascii=False),
        },
    }
    return {
        "model": MODEL,
        "choices": [
            {
                "message": {"role": "assistant", "content": None, "tool_calls": [call]},
                "finish_reason": "tool_calls",
            }
        ],
        "usage": {"prompt_tokens": 38, "completion_tokens": 19, "cost": 0},
    }


@pytest.mark.parametrize(("draft", "field"), [(LETTER, "letter"), (FIX, "text")])
@pytest.mark.parametrize("value", ["I practise Python.", "پایتون تمرین می‌کنم."])
async def test_one_output_field_is_validated_and_returned_without_a_tool(
    draft: ChatRequest, field: str, value: str
) -> None:
    sent = []

    async def answer(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        payload = response(field, value)
        payload["model"] = MODEL.removesuffix(":free")
        return httpx.Response(200, json=payload)

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
        result = await router(client).chat(draft)
    [body] = sent
    assert body["model"] == MODEL
    assert "models" not in body
    assert body["max_tokens"] == draft.max_tokens
    assert body["provider"] == {
        "data_collection": "deny",
        "require_parameters": True,
        "max_price": {"prompt": 0, "completion": 0, "request": 0},
    }
    assert "response_format" not in body
    assert body["messages"][-1] == MESSAGES[-1]
    assert "org_synthetic" not in json.dumps(body)
    [tool] = body["tools"]
    assert tool["function"] == {
        "name": "return_result",
        "description": "Return the requested data to the caller. No action is taken.",
        "parameters": {
            "type": "object",
            "properties": {field: {"type": "string"}},
            "required": [field],
            "additionalProperties": False,
        },
    }
    assert json.loads(result.text) == result.parsed == {field: value}
    assert not result.tool_calls
    assert result.finish_reason == "stop"
    assert result.usage.total == 57
    assert result.usage.cost_usd == 0
    [reply] = result.openai()["choices"]
    assert reply["message"] == {"role": "assistant", "content": result.text}


async def test_only_the_two_opted_in_requests_on_the_approved_model_are_eligible() -> None:
    async with httpx.AsyncClient() as client:
        selected = router(client)
        model = selected.catalog.get(MODEL)
        assert model
        default = router(client, enabled=False)
        for draft in (LETTER, FIX):
            normal = default._body(model, draft, MESSAGES, [], stream=False)
            assert not normal.get("tools")
            assert normal["response_format"] == {"type": "json_object"}
            for extra in (
                {"route": "smart"},
                {"product": "other"},
                {"model": MODEL},
                {"tool_choice": "none"},
                {"run_id": "run_other"},
                {"extra": {"stream": True}},
                {"tools": [{"type": "function"}]},
                {"messages": MESSAGES[1:]},
                {"messages": [*MESSAGES, MESSAGES[1]]},
                {"messages": [MESSAGES[0], {"role": "tool", "content": "not a task"}]},
                {"messages": [MESSAGES[0], {**MESSAGES[1], "name": "other"}]},
                {"response_format": {"type": "json_object"}},
                {"free_only": not draft.free_only},
                {"max_tokens": 4097},
                {"max_tokens": 1500},
            ):
                assert not selected._result_tool(model, replace(draft, **extra))
            with pytest.raises(AiRequestError):
                selected._body(model, draft, MESSAGES, [], stream=True)
            for blocked in (
                replace(model, metered=True),
                replace(model, provider="local"),
                replace(model, id="unlisted:free"),
                replace(model, parameters=model.parameters - {"tools"}),
                replace(model, parameters=model.parameters - {"max_tokens"}),
            ):
                assert not selected._fits(blocked, draft, None)
        assert not selected._result_tool(model, replace(FIX, org_id=None))
        assert not selected._result_tool(model, replace(FIX, masir_week_fix=False))
        selected.settings.ai_openrouter_data_collection = "allow"
        assert not selected.rank(FIX)
        assert not selected.rank(LETTER)
        selected.settings.ai_openrouter_data_collection = "deny"
        selected.settings.ai_free_models_only = False
        assert not selected.rank(FIX)
        assert not selected.rank(LETTER)


@pytest.mark.parametrize(
    "fault",
    [
        "extra",
        "wrong-field",
        "wrong-model",
        "price",
        "missing-price",
        "tokens",
        "truncated",
        "operation",
        "duplicate",
        "refusal",
        "text",
        "two-results",
        "no-role",
        "two-choices",
    ],
)
@pytest.mark.parametrize(("draft", "field"), [(LETTER, "letter"), (FIX, "text")])
async def test_bad_result_keeps_metering_without_retry_or_executable_output(
    fault: str, draft: ChatRequest, field: str
) -> None:
    calls = 0

    async def answer(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        payload = response(field, "sample")
        choice = payload["choices"][0]
        message = choice["message"]
        function = message["tool_calls"][0]["function"]
        if fault == "extra":
            function["arguments"] = json.dumps({field: "note", "send": True})
        elif fault == "wrong-field":
            function["arguments"] = '{"other":"note"}'
        elif fault == "wrong-model":
            payload["model"] = "other:free"
        elif fault == "price":
            payload["usage"]["cost"] = 0.07
        elif fault == "missing-price":
            del payload["usage"]["cost"]
        elif fault == "tokens":
            payload["usage"]["completion_tokens"] = 5000
        elif fault == "truncated":
            choice["finish_reason"] = "length"
        elif fault == "operation":
            function["name"] = "send"
        elif fault == "duplicate":
            function["arguments"] = f'{{"{field}":"first","{field}":"second"}}'
        elif fault == "refusal":
            message["refusal"] = "no"
        elif fault == "text":
            message["content"] = "also some text"
        elif fault == "two-results":
            message["tool_calls"] *= 2
        elif fault == "no-role":
            del message["role"]
        elif fault == "two-choices":
            payload["choices"] *= 2
        return httpx.Response(200, json=payload)

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
        with pytest.raises(FreeReceiptError) as caught:
            await router(client).chat(draft)
        assert caught.value.usage.input_tokens == 38
        assert caught.value.usage.cost_usd == (0.07 if fault == "price" else 0.0)
    assert calls == 1


async def test_a_lost_response_is_not_retried() -> None:
    calls = 0

    async def answer(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ReadTimeout("no response")

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
        with pytest.raises(AiUnavailableError):
            await router(client).chat(LETTER)
    assert calls == 1
