"""An explicit free drafting route cannot promote a request to paid inference."""

from dataclasses import replace

import httpx
import pytest
from pydantic import SecretStr

from resana_core.ai.catalog import Catalog, ModelInfo
from resana_core.ai.config import AiLayerSettings
from resana_core.ai.router import AiRequestError, AiUnavailableError, ChatRequest, ModelRouter
from resana_core.ai.state import MemoryState

pytestmark = pytest.mark.anyio

FREE = ModelInfo(id="demo/text:free")
PRICED = ModelInfo(id="demo/priced", prompt_price=0.1)
STATIC = ModelInfo(id="local/else:free", provider="self-hosted")
EXTRA = ModelInfo(id="demo/fee:free", metered=True)


def draft(**options: object) -> ChatRequest:
    return replace(
        ChatRequest(
            messages=[{"role": "user", "content": "Check spelling"}],
            route="fast",
            temperature=0,
            max_tokens=3600,
            free_only=True,
        ),
        **options,
    )


def service(http: httpx.AsyncClient) -> ModelRouter:
    settings = AiLayerSettings(
        ai_openrouter_api_key=SecretStr("test-only"),
        ai_free_models_only=False,
        ai_openrouter_data_collection="allow",
        ai_openrouter_fallback_models=True,
    )
    return ModelRouter(
        settings, http, MemoryState(), Catalog({m.id: m for m in [FREE, PRICED, STATIC, EXTRA]})
    )


async def test_enforce_free_selection_even_in_a_mixed_catalog() -> None:
    async with httpx.AsyncClient() as http:
        router = service(http)
        assert router.rank(draft()) == [FREE]
        assert PRICED in router.rank(draft(free_only=False))
        for forbidden in [PRICED, STATIC, EXTRA]:
            with pytest.raises(AiRequestError):
                router.rank(draft(model=forbidden.id))
        assert router._cache_key(draft(), []) is None
        body = router._body(FREE, draft(), [], [PRICED.id], stream=False)
        assert body["provider"] == {
            "data_collection": "deny",
            "max_price": {"request": 0, "completion": 0, "prompt": 0},
        }
        assert "models" not in body
        assert body["max_tokens"] == 3600
        with pytest.raises(AiRequestError):
            router._body(PRICED, draft(), [], [], stream=False)


@pytest.mark.parametrize("cost", [None, False, "unknown", 0.00001, "1e-500", "NaN"])
async def test_free_drafts_require_explicit_zero_with_no_second_provider(cost: object) -> None:
    calls = 0

    async def send(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "Answer"}, "finish_reason": "stop"}],
                "usage": {} if cost is None else {"cost": cost},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(send)) as http:
        with pytest.raises(AiUnavailableError, match="zero"):
            await service(http).chat(draft())
        assert calls == 1


@pytest.mark.parametrize("cost", [0, 0.0, "0.000"])
async def test_free_drafts_accept_a_confirmed_receipt(cost: object) -> None:
    async def send(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": FREE.id,
                "choices": [{"message": {"content": "Checked"}, "finish_reason": "stop"}],
                "usage": {"cost": cost, "prompt_tokens": 20, "completion_tokens": 13},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(send)) as http:
        result = await service(http).chat(draft())
        assert result.message["content"] == "Checked"
        assert result.usage.output_tokens == 13
        assert result.usage.cost_usd == 0


@pytest.mark.parametrize(
    "overrides",
    [
        {"usage": ["unexpected"]},
        {"usage": {"cost": 0, "completion_tokens": -1}},
        {"usage": {"cost": 0, "prompt_tokens": "private"}},
        {"usage": {"cost": 0, "completion_tokens": 0.5}},
        {"usage": {"cost": 0, "prompt_tokens": True}},
        {"usage": {"cost": 0, "prompt_tokens": 2**32}},
        {"choices": [{"message": {"content": "Cut"}}]},
        {"choices": [{"message": {"content": "Cut"}, "finish_reason": "length"}]},
        {"choices": [{"message": {"content": " "}, "finish_reason": "stop"}]},
        {"choices": [{"message": {"content": ["invalid"]}, "finish_reason": "stop"}]},
        {"choices": [{"message": {"content": "a", "tool_calls": [{}]}, "finish_reason": "stop"}]},
        {"choices": [{"message": {"content": "a", "role": "user"}, "finish_reason": "stop"}]},
        {
            "choices": [
                {
                    "message": {"content": "a", "function_call": {"name": "do"}},
                    "finish_reason": "stop",
                }
            ]
        },
    ],
)
async def test_reject_incomplete_free_drafts_and_malformed_usage(
    overrides: dict[str, object],
) -> None:
    calls = 0

    async def send(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            json={
                "model": FREE.id,
                "choices": [{"message": {"content": "Response"}, "finish_reason": "stop"}],
                "usage": {"cost": 0, "completion_tokens": 11},
                **overrides,
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(send)) as http:
        with pytest.raises(AiUnavailableError):
            await service(http).chat(draft())
        assert calls == 1


async def test_a_free_receipt_is_authoritative_over_unqualified_model_pricing() -> None:
    async def send(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": FREE.id.removesuffix(":free"),
                "choices": [{"message": {"content": "Result"}, "finish_reason": "stop"}],
                "usage": {"cost": 0.0, "prompt_tokens": 24, "completion_tokens": 8},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(send)) as http:
        router = service(http)
        base = replace(FREE, id=FREE.id.removesuffix(":free"), prompt_price=0.001)
        router.catalog.add([base])
        result = await router.chat(draft())
        assert result.usage.cost_usd == 0


@pytest.mark.parametrize("stream", [True, False])
async def test_free_catalog_pins_prices_on_native_requests_and_fallbacks(stream: bool) -> None:
    async with httpx.AsyncClient() as http:
        router = service(http)
        router.settings.ai_free_models_only = True
        router.settings.ai_openrouter_data_collection = "deny"
        request = draft(
            free_only=False,
            prompt_id="prompts/demo/rewrite",
            extra={"provider": {"data_collection": "allow", "max_price": {"prompt": 1}}},
        )
        body = router._body(FREE, request, request.messages, ["demo/second:free"], stream=stream)
        assert body["provider"] == {
            "data_collection": "deny",
            "max_price": {"request": 0, "completion": 0, "prompt": 0},
        }
        assert body["models"] == [FREE.id, "demo/second:free"]
        assert request.extra["provider"]["max_price"] == {"prompt": 1}
        assert request.extra["provider"]["data_collection"] == "allow"


async def test_mixed_catalog_keeps_the_operators_price_setting() -> None:
    async with httpx.AsyncClient() as http:
        router = service(http)
        request = draft(free_only=False, extra={"provider": {"max_price": {"prompt": 1}}})
        body = router._body(PRICED, request, request.messages, [], stream=False)
        assert body["provider"] == {"data_collection": "allow", "max_price": {"prompt": 1}}
