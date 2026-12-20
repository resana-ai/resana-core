"""The model router.

A request names a *route* (``fast``, ``smart``, ``reasoning``, ``vision``, ``long_context``,
``embed``) or a concrete model. The router filters the catalog by policy (free-only, allow/deny
lists, data region) and by what the request needs (tools, JSON schema, images, context size),
scores the survivors by quality prior × observed latency × price × success rate, and walks the best
few with a per-model circuit breaker in front of each. Answers that must match a JSON schema are
validated and corrected once. Personal data is masked before an external model sees it and restored
in the answer. Budgets, metering and the call log live one level up in :mod:`resana_core.ai.gateway`.
"""

import asyncio
import base64
import hashlib
import json
import math
import os
import re
import time
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from fnmatch import fnmatchcase
from typing import Any

import httpx
import jsonschema
import structlog

from resana_core.ai import metrics, result_tool, tracing
from resana_core.ai.catalog import Catalog, ModelInfo
from resana_core.ai.config import AiLayerSettings
from resana_core.ai.pii import Masker, StreamUnmasker
from resana_core.ai.state import BreakerState, ModelStats, RouterState

log = structlog.get_logger(__name__)


def _provider_auth(request: httpx.Request) -> httpx.Request:
    """Each model request uses its configured header, even on a shared connection pool.

    HTTPX merges the client's cookie jar while constructing a request. Drop that
    header after the merge without changing another concurrent request's jar.
    """
    request.headers.pop("cookie", None)
    return request


ROUTES = ("fast", "smart", "reasoning", "vision", "long_context", "embed")
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


class AiUnavailableError(Exception):
    """No model answered: every candidate failed, was rate limited or is not configured."""

    def __init__(
        self,
        detail: str,
        *,
        attempts: list[str] | None = None,
        retry_after: int | None = None,
        failure_kind: str | None = None,
    ) -> None:
        super().__init__(detail)
        self.attempts = attempts or []
        self.retry_after = retry_after
        self.failure_kind = failure_kind


class AiInvalidOutputError(Exception):
    """The models answered but never matched the required JSON schema."""

    def __init__(self, errors: list[str], *, attempts: list[str] | None = None) -> None:
        super().__init__("; ".join(errors[:5]))
        self.errors = errors
        self.attempts = attempts or []


class AiRequestError(Exception):
    """The request itself is unusable (unknown route or model, model not allowed)."""


@dataclass(frozen=True, slots=True)
class RouteSpec:
    name: str
    quality: float
    latency: float
    reference_seconds: float
    needs_reasoning: bool = False
    needs_vision: bool = False
    min_context: int = 0
    reasoning_effort: str | None = None


@dataclass(slots=True)
class ChatRequest:
    messages: list[dict[str, Any]]
    route: str | None = "smart"
    model: str | None = None
    tools: list[dict[str, Any]] | None = None
    tool_choice: Any = None
    response_format: dict[str, Any] | None = None
    temperature: float | None = None
    max_tokens: int | None = None
    product: str = "core"
    org_id: str | None = None
    prompt_id: str | None = None
    run_id: str | None = None
    mask_pii: bool = True
    region: str | None = None
    cache: bool = True
    extra: dict[str, Any] = field(default_factory=dict)
    masker: Masker | None = None
    seconds: float | None = None  # the caller's limit for the whole call; None: ai_timeout_seconds
    # of those, the first attempt; None: ai_first_attempt_seconds
    first_seconds: float | None = None
    free_only: bool = False
    # Set by the authenticated assistance service, never from chat request extras.
    masir_week_fix: bool = False

    @property
    def schema(self) -> dict[str, Any] | None:
        fmt = self.response_format or {}
        if fmt.get("type") == "json_schema":
            spec = fmt.get("json_schema") or {}
            schema = spec.get("schema")
            return schema if isinstance(schema, dict) else None
        return None

    @property
    def wants_json(self) -> bool:
        return (self.response_format or {}).get("type") in ("json_schema", "json_object")

    @property
    def has_images(self) -> bool:
        for message in self.messages:
            content = message.get("content")
            if isinstance(content, list) and any(
                isinstance(p, dict) and p.get("type") == "image_url" for p in content
            ):
                return True
        return False

    @property
    def has_audio(self) -> bool:
        for message in self.messages:
            content = message.get("content")
            if isinstance(content, list) and any(
                isinstance(p, dict) and p.get("type") == "input_audio" for p in content
            ):
                return True
        return False

    def prompt_tokens(self) -> int:
        """A generous estimate of the prompt's tokens (about three characters per token)."""
        size = len(json.dumps(self.messages, ensure_ascii=False))
        size += len(json.dumps(self.tools or [], ensure_ascii=False))
        return size // 3

    def estimated_tokens(self) -> int:
        return self.prompt_tokens() + (self.max_tokens or 1024)


@dataclass(slots=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0

    @property
    def total(self) -> int:
        return self.input_tokens + self.output_tokens

    def add(self, other: Usage) -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.cost_usd += other.cost_usd


class FreeReceiptError(AiUnavailableError):
    """An unusable final response must stop the attempt and retain any valid metering."""

    def __init__(
        self, model: str, usage: Usage, detail: str = "provider did not confirm a zero cost"
    ) -> None:
        super().__init__(detail, attempts=[model])
        self.usage = usage


def _zero_price(model: ModelInfo, raw: object) -> Usage:
    """Retain the token counts and any real charge when a provider breaks its quote."""
    step = Usage()
    if not isinstance(raw, dict):
        raise FreeReceiptError(model.id, step)
    counts = [raw.get(key, 0) for key in ("prompt_tokens", "completion_tokens")]
    # Core's token counters are signed PostgreSQL integers.
    valid = all(type(count) is int and 0 <= count < 2**31 for count in counts)
    if valid:
        step.input_tokens, step.output_tokens = counts
    try:
        price = Decimal(str(raw.get("cost")))
    except InvalidOperation:
        price = Decimal("NaN")
    if not price.is_zero():
        if price.is_finite() and price > 0 and math.isfinite(float(price)):
            step.cost_usd = float(price)
        raise FreeReceiptError(model.id, step)
    if not valid:
        raise FreeReceiptError(model.id, step, "invalid provider token counts")
    return step


def _confirmed_free_usage(model: ModelInfo, raw: object, choice: dict[str, Any]) -> Usage:
    """Only a complete text reply with a provider-reported zero price can be used as a draft."""
    step = _zero_price(model, raw)
    message = choice.get("message")
    if (
        choice.get("finish_reason") != "stop"
        or not isinstance(message, dict)
        or message.get("role", "assistant") != "assistant"
        or not isinstance(message.get("content"), str)
        or not message["content"].strip()
        or message.get("tool_calls")
        or message.get("function_call")
        or message.get("refusal")
    ):
        raise FreeReceiptError(model.id, step, "provider did not complete the text draft")
    # Some providers return the base model ID. Its normal paid price is irrelevant here.
    return step


@dataclass(slots=True)
class ChatResult:
    message: dict[str, Any]
    model: str
    provider: str
    route: str | None
    finish_reason: str
    usage: Usage
    latency_ms: int
    attempts: list[str] = field(default_factory=list)
    cached: bool = False
    parsed: dict[str, Any] | None = None
    masked_entities: int = 0
    response_id: str | None = None

    @property
    def text(self) -> str:
        return str(self.message.get("content") or "")

    @property
    def tool_calls(self) -> list[dict[str, Any]]:
        return list(self.message.get("tool_calls") or [])

    def openai(self) -> dict[str, Any]:
        return {
            "id": self.response_id
            or f"chatcmpl-{hashlib.sha256(self.text.encode()).hexdigest()[:24]}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": self.model,
            "choices": [{"index": 0, "message": self.message, "finish_reason": self.finish_reason}],
            "usage": {
                "prompt_tokens": self.usage.input_tokens,
                "completion_tokens": self.usage.output_tokens,
                "total_tokens": self.usage.total,
                "cost": round(self.usage.cost_usd, 8),
            },
        }


@dataclass(slots=True)
class Failure:
    kind: str
    detail: str
    reset_at: float | None = None

    def __str__(self) -> str:
        return f"{self.kind}: {self.detail}"


class _CandidateFailedError(Exception):
    def __init__(self, failure: Failure) -> None:
        super().__init__(str(failure))
        self.failure = failure


def parse_json_answer(
    text: str, schema: dict[str, Any] | None
) -> tuple[dict[str, Any] | None, list[str]]:
    cleaned = _FENCE.sub("", (text or "").strip()).strip()
    if not cleaned.startswith("{"):
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start == -1 or end <= start:
            return None, ["the answer is not a JSON object"]
        cleaned = cleaned[start : end + 1]
    try:
        value = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        return None, [f"invalid JSON: {exc.msg}"]
    if not isinstance(value, dict):
        return None, ["the answer is not a JSON object"]
    if schema:
        validator = jsonschema.Draft202012Validator(schema)
        errors = [
            f"{'/'.join(map(str, e.absolute_path)) or '$'}: {e.message}"
            for e in validator.iter_errors(value)
        ]
        if errors:
            return value, errors
    return value, []


def reset_at(headers: Mapping[str, str], default: float, now: float | None = None) -> float:
    """When a rate limit lifts: ``X-RateLimit-Reset`` (epoch ms or s), else ``Retry-After``."""
    now = time.time() if now is None else now
    header = headers.get("x-ratelimit-reset")
    if header:
        try:
            value = float(header)
            value = value / 1000 if value > 1e11 else value
            if value > now:
                return min(value, now + 86_400)
        except ValueError:
            pass
    retry = headers.get("retry-after")
    if retry:
        try:
            return now + min(float(retry), 86_400)
        except ValueError:
            pass
    return now + default


# The provider has the model, but nobody who serves it may see our prompts (data collection denied,
# free models only). It answers this with different statuses, so the words decide.
_POLICY = re.compile(
    r"data policy|guardrail restrictions|no allowed providers|data[_ ]collection", re.IGNORECASE
)
_RATE = re.compile(r"\brate.?limit|too many requests|quota", re.IGNORECASE)


def classify_status(
    status: int, headers: Mapping[str, str], text: str, default_cooldown: float
) -> Failure:
    text = text[:400]
    if status != 429 and _POLICY.search(text):
        return Failure("policy", text)
    if status == 429:
        return Failure("rate_limited", text, reset_at(headers, default_cooldown))
    if status in (401, 403):
        return Failure("auth", text)
    if status == 402:
        return Failure("payment", text)
    if "No endpoints found that support" in text:
        return Failure("bad_request", text)  # this request's needs, not the model's health
    if status == 404 or "No endpoints found" in text or "not a valid model" in text:
        return Failure("not_found", text)
    if status in (400, 413, 422):
        return Failure("bad_request", text)
    if status == 408:
        return Failure("timeout", text)
    return Failure("server", f"HTTP {status} {text}")


def classify(response: httpx.Response, default_cooldown: float) -> Failure:
    return classify_status(
        response.status_code,
        {k.lower(): v for k, v in response.headers.items()},
        response.text,
        default_cooldown,
    )


def _body_error(body: dict[str, Any], default_cooldown: float) -> Failure | None:
    error = body.get("error")
    if not error:
        return None
    code = error.get("code") if isinstance(error, dict) else None
    message = str(error.get("message") if isinstance(error, dict) else error)[:300]
    if str(code) != "429" and _POLICY.search(message):
        return Failure("policy", message)
    if str(code) == "429" or _RATE.search(message):
        return Failure("rate_limited", message, time.time() + default_cooldown)
    if code in (401, 403):
        return Failure("auth", message)
    if code == 404:
        return Failure("not_found", message)
    return Failure("server", message)


def allowed(s: AiLayerSettings, model: ModelInfo) -> tuple[bool, str]:
    """Whether policy lets a model be used at all (free-only, retired, deny and allow lists)."""
    if model.provider == "openrouter" and s.ai_free_models_only and not model.free:
        return False, "not a free model (CORE_AI_FREE_MODELS_ONLY)"
    if model.expired():
        return False, "retired"
    if any(fnmatchcase(model.id, p) for p in s.ai_model_deny):
        return False, "denied by CORE_AI_MODEL_DENY"
    if s.ai_model_allow and not any(fnmatchcase(model.id, p) for p in s.ai_model_allow):
        return False, "not in CORE_AI_MODEL_ALLOW"
    return True, ""


def _free_chat(model: ModelInfo) -> bool:
    return model.kind == "chat" and model.provider == "openrouter" and model.free


def _requires_one_tool(request: ChatRequest) -> bool:
    """A tool-only model cannot clarify missing details or answer without taking action."""
    if not request.tools or request.extra.get("parallel_tool_calls"):
        return False
    choice = request.tool_choice
    if choice == "required":
        return True
    if not isinstance(choice, dict) or choice.get("type") != "function":
        return False
    function = choice.get("function")
    name = function.get("name") if isinstance(function, dict) else None
    return bool(name) and any(
        item.get("type") == "function"
        and isinstance(item.get("function"), dict)
        and item["function"].get("name") == name
        for item in request.tools
    )


def fits(model: ModelInfo, request: ChatRequest, spec: RouteSpec | None) -> bool:
    """Whether a model can serve the request: tools, images, audio, region, context, route needs."""
    if model.id.startswith("scaledown/toolcall") and not _requires_one_tool(request):
        return False
    if request.tools and not model.tools:
        return False
    if request.has_images and not model.vision:
        return False
    if request.has_audio and not model.audio:
        return False
    if request.region and model.region != request.region:
        return False
    if spec is not None:
        if spec.needs_reasoning and not model.reasoning:
            return False
        if spec.needs_vision and not model.vision:
            return False
        if model.context_length < spec.min_context:
            return False
    return model.context_length >= min(request.estimated_tokens(), 2_000_000)


def score(
    s: AiLayerSettings, model: ModelInfo, stats: ModelStats, spec: RouteSpec, request: ChatRequest
) -> float:
    """prior^quality × latency^latency × price^0.5 × success^1.5 × exploration × fit."""
    prior = model.prior(
        s.ai_model_priors,
        size_weight=s.ai_prior_size_weight,
        capability_bonus=s.ai_prior_capability_bonus,
    )
    observed = stats.ttft_ms if spec.name == "fast" and stats.ttft_ms else stats.latency_ms
    latency = 1.0 / (1.0 + (observed / 1000.0) / spec.reference_seconds) if observed else 0.6
    price_per_mtok = (model.prompt_price + model.completion_price) * 1e6
    price = 1.0 / (1.0 + price_per_mtok / s.ai_price_reference_per_mtok)
    success = stats.success if stats.success is not None else s.ai_prior_success
    explore = 1.0 + s.ai_explore_rate if stats.samples < 3 else 1.0
    fit = 1.0
    if request.schema is not None:
        fit *= 1.15 if model.json_schema else (1.0 if model.json_object else 0.8)
    if spec.name != "reasoning" and model.reasoning and "reasoning" in model.parameters:
        fit *= 0.97
    pinned = s.ai_route_models.get(spec.name) or []
    for index, pattern in enumerate(pinned):
        if fnmatchcase(model.id, pattern):
            fit *= 2.0 - index * 0.1
            break
    return float(
        prior**spec.quality
        * latency**spec.latency
        * price**0.5
        * max(success, 0.02) ** 1.5
        * explore
        * fit
    )


class ModelRouter:
    def __init__(
        self,
        settings: AiLayerSettings,
        http: httpx.AsyncClient,
        state: RouterState,
        catalog: Catalog,
        *,
        static: list[ModelInfo] | None = None,
        pii_masking: bool = True,
    ) -> None:
        self.settings = settings
        self._http = http
        self.state = state
        self.catalog = catalog
        self._static = list(static or [])
        self._pii = pii_masking
        self.route_specs = {
            name: RouteSpec(name=name, **spec.model_dump())
            for name, spec in settings.ai_routes.items()
        }

    # ---- configuration -------------------------------------------------------------------

    @property
    def static_models(self) -> list[ModelInfo]:
        return list(self._static)

    def swap_catalog(self, catalog: Catalog) -> None:
        self.catalog = catalog
        for kind in ("chat", "embedding"):
            for free in (True, False):
                metrics.AI_CATALOG_MODELS.labels(kind, str(free).lower()).set(
                    sum(1 for m in catalog.models.values() if m.kind == kind and m.free == free)
                )

    @property
    def configured(self) -> bool:
        return bool(self.settings.openrouter_key()) or any(m.kind == "chat" for m in self._static)

    @property
    def embeddings_configured(self) -> bool:
        return bool(self.settings.openrouter_key()) or any(
            m.kind == "embedding" for m in self._static
        )

    def any_external(self) -> bool:
        return bool(self.settings.openrouter_key()) or any(m.external for m in self._static)

    def routes(self) -> list[tuple[str, str, bool, str]]:
        """(provider, model, external, capability summary) for the admin console."""
        out: list[tuple[str, str, bool, str]] = []
        for route in ("fast", "smart", "reasoning", "vision", "long_context"):
            for model in self.rank(ChatRequest(messages=[], route=route))[:3]:
                caps = "+".join(
                    c
                    for c, ok in (
                        ("tools", model.tools),
                        ("schema", model.json_schema),
                        ("vision", model.vision),
                    )
                    if ok
                )
                out.append((f"{route}·{model.provider}", model.id, model.external, caps or "text"))
        return out

    def _pool(self, kind: str) -> list[ModelInfo]:
        models = [m for m in self.catalog.models.values() if m.kind == kind]
        return models + [m for m in self._static if m.kind == kind]

    def usable(self, model: ModelInfo) -> bool:
        """Catalog models are callable only with an OpenRouter key; static providers always."""
        return model.provider != "openrouter" or bool(self.settings.openrouter_key())

    def allowed(self, model: ModelInfo) -> tuple[bool, str]:
        return allowed(self.settings, model)

    def score(
        self, model: ModelInfo, stats: ModelStats, spec: RouteSpec, request: ChatRequest
    ) -> float:
        return score(self.settings, model, stats, spec, request)

    def _talent_schema(self, request: ChatRequest) -> dict[str, Any] | None:
        """Only two explicitly marked drafts can use the private result channel."""
        if (
            not self.settings.ai_talent_schema_tools
            or request.model
            or request.prompt_id
            or request.run_id
            or request.route != "fast"
            or request.tools is not None
            or request.tool_choice is not None
            or request.extra
            or type(request.max_tokens) is not int
            or len(request.messages) != 2
            or any(
                message.keys() != {"role", "content"}
                or message["role"] != role
                or not isinstance(message["content"], str)
                or not message["content"].strip()
                for message, role in zip(request.messages, ("system", "user"), strict=True)
            )
        ):
            return None
        field_name = "letter"
        if (
            request.product == "masir"
            and request.masir_week_fix
            and not request.free_only
            and request.org_id
            and request.max_tokens == 4000
            and request.temperature == 0.1
        ):
            field_name = "text"
        elif not (
            request.product == "jooya"
            and not request.masir_week_fix
            and request.free_only
            and request.response_format == {"type": "json_object", "name": "jooya_letter"}
            and 1500 < request.max_tokens <= 4096
            and request.temperature is None
        ):
            return None
        schema = {
            "type": "object",
            "required": [field_name],
            "properties": {field_name: {"type": "string"}},
            "additionalProperties": False,
        }
        if field_name == "text" and request.response_format != {
            "type": "json_schema",
            "json_schema": {"name": "resana_refine", "strict": False, "schema": schema},
        }:
            return None
        return schema

    def _result_tool(self, model: ModelInfo, request: ChatRequest) -> bool:
        """Keep ordinary agent tool rounds, explicit model choices and drafts unchanged."""
        registered = (
            model.id in self.settings.ai_prompt_schema_tools
            and (request.prompt_id or "").startswith("prompts/")
            and (request.schema or {}).get("type") == "object"
            and not request.free_only
        )
        talent = (
            model.id in self.settings.ai_talent_schema_tools
            and self._talent_schema(request) is not None
        )
        return (
            (registered or talent)
            and _free_chat(model)
            and self.settings.ai_free_models_only
            and self.settings.ai_openrouter_data_collection == "deny"
            and model.tools
            and not model.json_schema
            and "max_tokens" in model.parameters
            and (request.temperature is None or "temperature" in model.parameters)
            and bool(request.max_tokens)
            and not request.model
            and request.route in ("fast", "smart")
            and not request.tools
            and request.tool_choice is None
            and not request.extra
            and not request.has_images
            and not request.has_audio
        )

    def _fits(self, model: ModelInfo, request: ChatRequest, spec: RouteSpec | None) -> bool:
        if not fits(model, request, spec):
            return False
        schema = self._talent_schema(request)
        if schema and not self._result_tool(model, request):
            return False
        if self._result_tool(model, request):
            extra = (
                len(
                    json.dumps(
                        result_tool.parameters(schema or request.schema or {}), ensure_ascii=False
                    )
                )
                + len(result_tool.INSTRUCTION)
                + 8
            )
            return model.context_length >= request.estimated_tokens() + (extra + 2) // 3
        return True

    def rank(
        self, request: ChatRequest, stats: dict[str, ModelStats] | None = None
    ) -> list[ModelInfo]:
        if request.model and request.model not in self.route_specs:
            model = self.catalog.get(request.model) or next(
                (m for m in self._static if m.id == request.model), None
            )
            if model is None:
                raise AiRequestError(f"unknown model {request.model}")
            if request.free_only and not _free_chat(model):
                raise AiRequestError("a free OpenRouter text model is required")
            ok, why = self.allowed(model)
            if not ok:
                raise AiRequestError(f"model {model.id} is not allowed: {why}")
            return [model]
        route = request.model or request.route or "smart"
        spec = self.route_specs.get(route)
        if spec is None:
            raise AiRequestError(f"unknown route {route}")
        pool = [
            m
            for m in self._pool("chat")
            if (not request.free_only or _free_chat(m))
            and self.allowed(m)[0]
            and self._fits(m, request, spec)
        ]
        known = stats or {}
        return sorted(
            pool,
            key=lambda m: self.score(m, known.get(m.id, ModelStats()), spec, request),
            reverse=True,
        )

    async def candidates(self, request: ChatRequest) -> list[ModelInfo]:
        ranked = [m for m in self.rank(request) if self.usable(m)]
        stats = await self.state.stats([m.id for m in ranked[:40]])
        if stats:
            ranked = [m for m in self.rank(request, stats) if self.usable(m)]
        return ranked

    # ---- circuit breaker ----------------------------------------------------------------

    def _policy_key(self, model: ModelInfo) -> str:
        """Holds only for the data setting it was refused under: changing it asks again."""
        return f"policy:{self.settings.ai_openrouter_data_collection}:{model.id}"

    async def admit(self, model: ModelInfo) -> bool:
        for key in (f"provider:{model.provider}", self._policy_key(model), model.id):
            state = await self.state.breaker(key)
            if state.state != "open":
                continue
            if time.time() < state.open_until:
                return False
            if not await self.state.claim_probe(key, self.settings.ai_timeout_seconds):
                return False
        return True

    async def trip(self, model: ModelInfo, failure: Failure) -> None:
        s = self.settings
        now = time.time()
        key = model.id
        current = await self.state.breaker(key)
        if failure.kind == "rate_limited":
            until = failure.reset_at or now + s.ai_breaker_rate_limit_seconds
            daily = "per-day" in failure.detail.lower().replace(" ", "-")
            if until - now > s.ai_breaker_provider_reset_seconds and daily:
                key = f"provider:{model.provider}"
            state = BreakerState("open", until, current.failures + 1, failure.kind)
        elif failure.kind == "policy":
            # the model is left out of every route from the first refusal; the entry then expires
            key = self._policy_key(model)
            state = BreakerState("open", now + s.ai_breaker_policy_seconds, 1, failure.kind)
        elif failure.kind in ("not_found", "payment"):
            state = BreakerState(
                "open", now + s.ai_breaker_unavailable_seconds, current.failures + 1, failure.kind
            )
        elif failure.kind == "auth":
            key = f"provider:{model.provider}"
            state = BreakerState(
                "open", now + s.ai_breaker_auth_seconds, current.failures + 1, failure.kind
            )
        elif failure.kind == "bad_request":
            return
        else:
            failures = current.failures + 1
            if failures < s.ai_breaker_failures:
                await self.state.set_breaker(
                    key, BreakerState("closed", 0, failures, failure.kind), 3600
                )
                return
            cooldown = s.ai_breaker_cooldown_seconds * min(
                2 ** (failures - s.ai_breaker_failures), s.ai_breaker_max_backoff
            )
            state = BreakerState("open", now + cooldown, failures, failure.kind)
        metrics.AI_BREAKER_OPEN.labels(key, failure.kind).inc()
        log.warning(
            "ai.breaker_open", key=key, reason=failure.kind, seconds=int(state.open_until - now)
        )
        keep = 0 if failure.kind == "policy" else 3600
        await self.state.set_breaker(key, state, state.open_until - now + keep)

    async def recover(self, model: ModelInfo) -> None:
        current = await self.state.breaker(model.id)
        if current.state != "closed" or current.failures:
            await self.state.set_breaker(model.id, BreakerState(), 1)

    # ---- HTTP ---------------------------------------------------------------------------

    def _endpoint(self, model: ModelInfo) -> tuple[str, dict[str, str]]:
        if model.provider == "openrouter":
            headers = {
                "Authorization": f"Bearer {self.settings.openrouter_key()}",
                "HTTP-Referer": self.settings.ai_app_url,
                "X-Title": self.settings.ai_app_title,
            }
            return self.settings.ai_openrouter_base_url.rstrip("/"), headers
        headers = {}
        key = os.environ.get(model.api_key_env, "") if model.api_key_env else ""
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return (model.base_url or "").rstrip("/"), headers

    def _body(
        self,
        model: ModelInfo,
        request: ChatRequest,
        messages: list[dict[str, Any]],
        fallbacks: list[str],
        *,
        stream: bool,
    ) -> dict[str, Any]:
        if request.free_only and (not _free_chat(model) or request.extra or stream):
            raise AiRequestError("a free text request cannot change providers or stream")
        body: dict[str, Any] = {**request.extra, "model": model.id, "messages": messages}
        if request.temperature is not None:
            body["temperature"] = request.temperature
        if request.max_tokens is not None:
            limit = model.max_output or request.max_tokens
            body["max_tokens"] = min(request.max_tokens, limit)
        if request.tools:
            body["tools"] = request.tools
            if request.tool_choice is not None:
                body["tool_choice"] = request.tool_choice
        talent_schema = self._talent_schema(request)
        schema = talent_schema or request.schema
        result_only = not stream and self._result_tool(model, request)
        if talent_schema and not result_only:
            raise AiRequestError("this draft requires the selected free output model")
        if result_only and schema is not None:
            body["tools"] = result_tool.parameters(schema)
            body["messages"] = result_tool.instructions(messages)
            if "tool_choice" in model.parameters:
                body["tool_choice"] = "required"
        elif request.wants_json:
            if schema is not None and model.json_schema:
                body["response_format"] = request.response_format
            elif model.json_object:
                body["response_format"] = {"type": "json_object"}
                if schema is not None:
                    body["messages"] = _with_schema_hint(messages, schema)
            elif schema is not None:
                body["messages"] = _with_schema_hint(messages, schema)
        spec = self.route_specs.get(request.model or request.route or "")
        if model.reasoning and "reasoning" in model.parameters and spec and spec.reasoning_effort:
            # Some models spend a short structured answer's entire token allowance
            # reasoning. Keep explicit choices and preserve room for the JSON result.
            budget = self.settings.ai_prompt_reasoning_tokens.get(model.id)
            if (
                budget is not None
                and model.provider == "openrouter"
                and request.prompt_id
                and request.wants_json
                and spec.name in {"fast", "smart"}
                and (budget > 0 or model.reasoning_off)
                and (body.get("max_tokens") or 0) >= 2 * budget
            ):
                controls = {"max_tokens": budget} if budget else {"effort": "none"}
                body.setdefault("reasoning", {**controls, "exclude": True})
            else:
                body.setdefault("reasoning", {"effort": spec.reasoning_effort, "exclude": True})
        if stream:
            body["stream"] = True
            body["stream_options"] = {"include_usage": True}
        if model.provider == "openrouter":
            prefs: dict[str, Any] = {"data_collection": self.settings.ai_openrouter_data_collection}
            if result_only or request.tools or (schema is not None and model.json_schema):
                prefs["require_parameters"] = True
            body["provider"] = {**prefs, **(request.extra.get("provider") or {})}
            single_free = request.free_only or result_only
            if single_free or self.settings.ai_openrouter_data_collection == "deny":
                body["provider"]["data_collection"] = "deny"
            # Send the price ceiling even for native prompts, tool rounds and streams.
            # The local catalog can be older than the provider's current offering.
            if single_free or self.settings.ai_free_models_only:
                body["provider"]["max_price"] = {"prompt": 0, "completion": 0, "request": 0}
            if fallbacks and not single_free:
                body["models"] = [model.id, *fallbacks]
        return body

    def _end(self, request: ChatRequest) -> float:
        """When this call has to be over, however many models and corrections it takes."""
        return time.monotonic() + (request.seconds or self.settings.ai_timeout_seconds)

    def _time_left(self, end: float) -> bool:
        return end - time.monotonic() >= self.settings.ai_min_attempt_seconds

    def _room(self, end: float) -> float:
        """Seconds one request may take: a model's own limit, or what is left of the call."""
        return min(self.settings.ai_timeout_seconds, max(0.1, end - time.monotonic()))

    def _first_end(self, request: ChatRequest, end: float, tried: int) -> float:
        """When this attempt has to be over. The first one leaves time for another, unless what
        would be left is too short to use."""
        # A single-attempt policy cannot use time reserved for a second model or retry.
        if tried > 1 or tried >= self.settings.ai_max_candidates:
            return end
        first = request.first_seconds or self.settings.ai_first_attempt_seconds
        cut = time.monotonic() + first
        return cut if end - cut >= self.settings.ai_min_attempt_seconds else end

    def _too_slow(self, room: float, exc: BaseException, *, cut: bool = False) -> Failure:
        """A model that had its full time failed; one that only had the rest of a call did not.
        ``cut``: the attempt was ended early to leave time for another one."""
        full = min(self.settings.ai_timeout_seconds, self.settings.ai_first_attempt_seconds)
        return Failure(
            "timeout" if cut or room >= 0.9 * full else "deadline", f"{exc!r} after {room:.0f} s"
        )

    @staticmethod
    def _once_more(
        candidates: list[ModelInfo], index: int, failure: Failure, again: set[str]
    ) -> None:
        """A stuck or lost request says little about the model: it is asked once more, at once
        after a lost connection, after the other models when it was too slow."""
        model = candidates[index]
        if failure.kind not in ("timeout", "network") or model.id in again:
            return
        again.add(model.id)
        candidates.insert(index + 1 if failure.kind == "network" else len(candidates), model)

    async def _count(self, model: ModelInfo, failure: Failure, again: set[str]) -> None:
        """Tell the breaker of a failure. A second try that is lost the same way is still one
        request: the breaker counts requests, so it does not open after half of them."""
        if failure.kind not in ("timeout", "network") or model.id not in again:
            await self.trip(model, failure)

    async def _post(
        self, model: ModelInfo, body: dict[str, Any], end: float, *, cut: bool = False
    ) -> tuple[dict[str, Any], int]:
        base, headers = self._endpoint(model)
        started = time.monotonic()
        room = self._room(end)
        try:
            # Router keepalives can reset HTTP read timeouts indefinitely.
            async with asyncio.timeout(room):
                response = await self._http.post(
                    f"{base}/chat/completions",
                    json=body,
                    headers=headers,
                    auth=_provider_auth,
                    follow_redirects=False,
                    timeout=httpx.Timeout(
                        room, connect=min(room, self.settings.ai_connect_timeout_seconds)
                    ),
                )
        except (httpx.TimeoutException, TimeoutError) as exc:
            raise _CandidateFailedError(self._too_slow(room, exc, cut=cut)) from exc
        except httpx.HTTPError as exc:
            raise _CandidateFailedError(Failure("network", repr(exc))) from exc
        latency = int((time.monotonic() - started) * 1000)
        if response.status_code >= 400:
            raise _CandidateFailedError(
                classify(response, self.settings.ai_breaker_rate_limit_seconds)
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise _CandidateFailedError(Failure("server", "non-JSON reply")) from exc
        if not isinstance(payload, dict):
            raise _CandidateFailedError(Failure("server", "expected a structured reply"))
        failure = _body_error(payload, self.settings.ai_breaker_rate_limit_seconds)
        if failure is not None:
            raise _CandidateFailedError(failure)
        choices = payload.get("choices") or []
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise _CandidateFailedError(Failure("server", "no choices in the reply"))
        choice_error = choices[0].get("error")
        if choice_error:
            raise _CandidateFailedError(Failure("server", str(choice_error)[:300]))
        return payload, latency

    # ---- chat ---------------------------------------------------------------------------

    def _masker_for(self, request: ChatRequest) -> Masker:
        if request.masker is not None:
            return request.masker
        return Masker() if (self._pii and request.mask_pii) else Masker.disabled()

    def _cache_key(self, request: ChatRequest, masked: list[dict[str, Any]]) -> str | None:
        if (
            request.free_only
            or not request.cache
            or request.temperature != 0
            or self.settings.ai_cache_ttl_seconds <= 0
        ):
            return None
        spec = self.route_specs.get(request.model or request.route or "")
        material = json.dumps(
            {
                "route": request.model or request.route,
                "reasoning_effort": spec.reasoning_effort if spec else None,
                "messages": masked,
                "tools": request.tools,
                "tool_choice": request.tool_choice,
                "format": request.response_format,
                "prompt": request.prompt_id,
                "schema_tools": self.settings.ai_prompt_schema_tools if request.prompt_id else None,
                "reasoning": self.settings.ai_prompt_reasoning_tokens
                if request.prompt_id
                else None,
                "max_tokens": request.max_tokens,
                "extra": request.extra,
            },
            sort_keys=True,
            ensure_ascii=False,
        )
        return hashlib.sha256(material.encode()).hexdigest()

    async def chat(self, request: ChatRequest) -> ChatResult:
        end = self._end(request)
        masker = self._masker_for(request)
        before = masker.count
        masked = masker.mask_messages(request.messages)
        for kind in {t.split("_", 1)[0].strip("[") for t in list(masker.mapping)[before:]}:
            metrics.AI_PII_MASKED.labels(kind).inc()
        route = request.route if not request.model or request.model in self.route_specs else None
        route = request.model if request.model in self.route_specs else route
        cache_key = self._cache_key(request, masked)
        if cache_key:
            hit = await self.state.cache_get(cache_key)
            if hit is not None:
                metrics.AI_CACHE.labels("hit").inc()
                message = _unmask_message(hit["message"], masker)
                return ChatResult(
                    message=message,
                    model=hit["model"],
                    provider=hit.get("provider", "cache"),
                    route=route,
                    finish_reason=hit.get("finish_reason", "stop"),
                    usage=Usage(),
                    latency_ms=0,
                    cached=True,
                    parsed=_parsed(message, request),
                    masked_entities=masker.count,
                )
            metrics.AI_CACHE.labels("miss").inc()
        candidates = await self.candidates(request)
        again: set[str] = set()
        if not candidates:
            raise AiUnavailableError("no model fits this request under the current policy")
        attempts: list[str] = []
        invalid: list[str] = []
        invalid_models = 0
        last_failure: str | None = None
        tried = 0
        retry_after: float | None = None
        # An opted-in personal draft is one attempt. Never hand it to a different model.
        talent_result = self._talent_schema(request) is not None
        if talent_result:
            candidates = candidates[:1]
        for index, model in enumerate(candidates):
            if tried >= self.settings.ai_max_candidates or invalid_models >= 2:
                break
            if tried and not self._time_left(end):
                attempts.append("no time left for another model")
                break
            if not await self.admit(model):
                attempts.append(f"{model.id}: circuit open")
                metrics.AI_FALLBACKS.labels(route or "model", "circuit_open").inc()
                continue
            tried += 1
            fallbacks = []
            if model.provider == "openrouter" and self.settings.ai_openrouter_fallback_models:
                fallbacks = [
                    m.id
                    for m in candidates[index + 1 : index + 3]
                    if m.provider == "openrouter" and not self._result_tool(m, request)
                ]
            messages = masked if model.external else request.messages
            try:
                result = await self._complete(
                    model,
                    request,
                    messages,
                    fallbacks,
                    route,
                    masker,
                    end,
                    self._first_end(request, end, tried),
                )
            except _CandidateFailedError as exc:
                failure = exc.failure
                last_failure = failure.kind
                attempts.append(f"{model.id}: {failure}")
                metrics.AI_FALLBACKS.labels(route or "model", failure.kind).inc()
                if failure.kind == "deadline" and not self._time_left(end):
                    break  # the caller's time is over; that says nothing about the model
                await self.state.observe(
                    model.id,
                    latency_ms=0,
                    ok=False,
                    ttft_ms=None,
                    alpha=self.settings.ai_ewma_alpha,
                )
                await self._count(model, failure, again)
                if failure.kind in ("not_found", "policy"):
                    tried -= 1  # refused before any model ran: it does not use up a candidate
                if failure.reset_at:
                    retry_after = (
                        failure.reset_at
                        if retry_after is None
                        else min(retry_after, failure.reset_at)
                    )
                if talent_result or (failure.kind == "auth" and model.provider == "openrouter"):
                    break
                self._once_more(candidates, index, failure, again)
                continue
            except AiInvalidOutputError as exc:
                attempts.append(f"{model.id}: invalid output ({exc})")
                invalid = exc.errors
                invalid_models += 1
                continue
            result.attempts = attempts
            if cache_key and result.finish_reason in ("stop", "tool_calls"):
                await self.state.cache_set(
                    cache_key,
                    {
                        "message": _mask_message(result.message, masker),
                        "model": result.model,
                        "provider": result.provider,
                        "finish_reason": result.finish_reason,
                    },
                    self.settings.ai_cache_ttl_seconds,
                )
            return result
        if invalid:
            raise AiInvalidOutputError(invalid, attempts=attempts)
        wait = int(max(1, retry_after - time.time())) if retry_after else None
        raise AiUnavailableError(
            "; ".join(attempts) or "no model is available",
            attempts=attempts,
            retry_after=wait,
            failure_kind=last_failure,
        )

    async def _complete(
        self,
        model: ModelInfo,
        request: ChatRequest,
        messages: list[dict[str, Any]],
        fallbacks: list[str],
        route: str | None,
        masker: Masker,
        end: float,
        first_end: float,
    ) -> ChatResult:
        usage = Usage()
        conversation = list(messages)
        result_only = self._result_tool(model, request)
        started = time.monotonic()
        for attempt in range(self.settings.ai_json_retries + 1):
            body = self._body(model, request, conversation, fallbacks, stream=False)
            with tracing.model_span(
                "chat",
                model=model.id,
                provider=model.provider,
                route=route,
                product=request.product,
                org_id=request.org_id,
                prompt_id=request.prompt_id,
                run_id=request.run_id,
                temperature=request.temperature,
                max_tokens=request.max_tokens,
            ) as span:
                try:
                    payload, latency = await self._post(
                        model,
                        body,
                        end if attempt else first_end,
                        cut=not attempt and first_end < end,
                    )
                except _CandidateFailedError as exc:
                    tracing.fail(span, exc, exc.failure.kind)
                    raise
                served = str(payload.get("model") or model.id)
                served_info = self.catalog.get(served) or model
                choice = payload["choices"][0]
                raw_usage = payload.get("usage") or {}
                talent_schema = self._talent_schema(request)
                if talent_schema:
                    step = _zero_price(model, raw_usage)
                    if (
                        len(payload["choices"]) != 1
                        or payload.get("model") not in (model.id, model.id.removesuffix(":free"))
                        or not isinstance(choice.get("message"), dict)
                        or choice["message"].get("role") != "assistant"
                        or step.output_tokens > (body.get("max_tokens") or 0)
                    ):
                        raise FreeReceiptError(model.id, step, "invalid draft receipt")
                elif request.free_only:
                    step = _confirmed_free_usage(model, raw_usage, choice)
                elif result_only:
                    step = _zero_price(model, raw_usage)
                else:
                    step = Usage(
                        int(raw_usage.get("prompt_tokens") or 0),
                        int(raw_usage.get("completion_tokens") or 0),
                    )
                    step.cost_usd = float(raw_usage.get("cost") or 0.0) or served_info.cost(
                        step.input_tokens, step.output_tokens
                    )
                usage.add(step)
                message = dict(choice.get("message") or {})
                message.setdefault("role", "assistant")
                message.pop("reasoning", None)
                message.pop("reasoning_details", None)
                finish = str(choice.get("finish_reason") or "stop")
                tracing.record_response(
                    span,
                    model=served,
                    response_id=payload.get("id"),
                    finish_reason=finish,
                    input_tokens=step.input_tokens,
                    output_tokens=step.output_tokens,
                    cost_usd=step.cost_usd,
                    input_messages=tracing.content(conversation, self.settings.ai_trace_content),
                    output_messages=tracing.content(message, self.settings.ai_trace_content),
                )
            await self.state.observe(
                served, latency_ms=latency, ok=True, ttft_ms=None, alpha=self.settings.ai_ewma_alpha
            )
            await self.recover(served_info)
            metrics.AI_LATENCY.labels(route or "model", served).observe(latency / 1000)
            for direction, count in (("input", step.input_tokens), ("output", step.output_tokens)):
                metrics.AI_TOKENS.labels(route or "model", served, request.product, direction).inc(
                    count
                )
            metrics.AI_COST.labels(route or "model", served, request.product).inc(step.cost_usd)
            errors: list[str] = []
            parsed: dict[str, Any] | None = None
            if result_only:
                content = result_tool.extract(message, choice.get("finish_reason"))
                message = {"role": "assistant", "content": content or ""}
                finish = "stop"
                if content is None:
                    errors = ["expected exactly one complete return_result call"]
            elif (
                request.wants_json
                and not request.tools
                and (
                    message.get("tool_calls")
                    or message.get("function_call")
                    or message.get("refusal")
                    or finish != "stop"
                )
            ):
                errors = ["expected a complete JSON answer without actions"]
            if request.wants_json and not message.get("tool_calls") and not errors:
                parsed, errors = parse_json_answer(
                    str(message.get("content") or ""), talent_schema or request.schema
                )
            if errors:
                if talent_schema:
                    raise FreeReceiptError(model.id, step, "invalid draft result")
                metrics.AI_REQUESTS.labels(
                    route or "model", served, request.product, "invalid"
                ).inc()
                if attempt < self.settings.ai_json_retries and self._time_left(end):
                    conversation = [
                        *conversation,
                        {"role": "assistant", "content": str(message.get("content") or "")[:8000]},
                        {
                            "role": "user",
                            "content": "Your previous answer did not match the required JSON schema:\n- "
                            + "\n- ".join(errors[:8])
                            + (
                                "\nCall return_result once with the corrected object."
                                if result_only
                                else "\nReturn only the corrected JSON object."
                            ),
                        },
                    ]
                    continue
                raise AiInvalidOutputError(errors)
            metrics.AI_REQUESTS.labels(route or "model", served, request.product, "ok").inc()
            unmasked = _unmask_message(message, masker)
            return ChatResult(
                message=unmasked,
                model=served,
                provider=served_info.provider,
                route=route,
                finish_reason=finish,
                usage=usage,
                latency_ms=int((time.monotonic() - started) * 1000),
                parsed=masker.unmask(parsed) if parsed is not None else None,
                masked_entities=masker.count,
                response_id=payload.get("id"),
            )
        raise AiInvalidOutputError(["no answer"])

    # ---- streaming ----------------------------------------------------------------------

    async def stream(self, request: ChatRequest) -> AsyncIterator[dict[str, Any]]:
        """Yield OpenAI ``chat.completion.chunk`` dicts, then one ``resana.stream.summary``.

        Falls back to the next candidate only before the first chunk reaches the caller.
        """
        end = self._end(request)
        masker = self._masker_for(request)
        masked = masker.mask_messages(request.messages)
        route = (
            request.model
            if request.model in self.route_specs
            else (None if request.model else request.route)
        )
        candidates = await self.candidates(request)
        again: set[str] = set()
        if not candidates:
            raise AiUnavailableError("no model fits this request under the current policy")
        attempts: list[str] = []
        tried = 0
        retry_after: float | None = None
        for index, model in enumerate(candidates):
            if tried >= self.settings.ai_max_candidates:
                break
            if tried and not self._time_left(end):
                attempts.append("no time left for another model")
                break
            if not await self.admit(model):
                attempts.append(f"{model.id}: circuit open")
                continue
            tried += 1
            messages = masked if model.external else request.messages
            span = tracing.start_model_span(
                "chat",
                model=model.id,
                provider=model.provider,
                route=route,
                product=request.product,
                org_id=request.org_id,
                prompt_id=request.prompt_id,
                run_id=request.run_id,
                temperature=request.temperature,
                max_tokens=request.max_tokens,
                stream=True,
            )
            emitted = False
            try:
                async for chunk in self._stream_one(
                    model,
                    request,
                    messages,
                    route,
                    masker,
                    span,
                    end,
                    self._first_end(request, end, tried),
                ):
                    if chunk.get("object") == "resana.stream.summary":
                        chunk["attempts"] = attempts
                    else:
                        emitted = True
                    yield chunk
            except (_CandidateFailedError, httpx.HTTPError) as exc:
                failure = (
                    exc.failure
                    if isinstance(exc, _CandidateFailedError)
                    else Failure(
                        "timeout" if isinstance(exc, httpx.TimeoutException) else "network",
                        repr(exc),
                    )
                )
                tracing.fail(span, exc, failure.kind)
                attempts.append(f"{model.id}: {failure}")
                metrics.AI_FALLBACKS.labels(route or "model", failure.kind).inc()
                if failure.kind == "deadline" and not self._time_left(end):
                    break  # the caller's time is over; that says nothing about the model
                await self.state.observe(
                    model.id,
                    latency_ms=0,
                    ok=False,
                    ttft_ms=None,
                    alpha=self.settings.ai_ewma_alpha,
                )
                await self._count(model, failure, again)
                if emitted:
                    raise AiUnavailableError(
                        f"the stream broke: {failure}", attempts=attempts
                    ) from exc
                if failure.kind in ("not_found", "policy"):
                    tried -= 1
                if failure.reset_at:
                    retry_after = (
                        failure.reset_at
                        if retry_after is None
                        else min(retry_after, failure.reset_at)
                    )
                if failure.kind == "auth" and model.provider == "openrouter":
                    break
                self._once_more(candidates, index, failure, again)
                continue
            else:
                return
            finally:
                span.end()
        wait = int(max(1, retry_after - time.time())) if retry_after else None
        raise AiUnavailableError(
            "; ".join(attempts) or "no model is available", attempts=attempts, retry_after=wait
        )

    async def _in_time(
        self, chunks: AsyncIterator[dict[str, Any]], end: float, first_end: float
    ) -> AsyncIterator[dict[str, Any]]:
        """The chunks until the call's limit, the same one an answer in one piece has; the first
        chunk has to come within the attempt's own limit, because after it nothing else can be
        tried. Keepalive
        comments are not chunks, so they do not hold a silent stream open."""
        while True:
            room, cut = self._room(first_end), first_end < end
            first_end = end
            try:
                async with asyncio.timeout(room):
                    chunk = await anext(chunks)
            except StopAsyncIteration:
                return
            except TimeoutError as exc:
                raise _CandidateFailedError(self._too_slow(room, exc, cut=cut)) from exc
            yield chunk

    async def _stream_one(
        self,
        model: ModelInfo,
        request: ChatRequest,
        messages: list[dict[str, Any]],
        route: str | None,
        masker: Masker,
        span: Any,
        end: float,
        first_end: float,
    ) -> AsyncIterator[dict[str, Any]]:
        body = self._body(model, request, messages, [], stream=True)
        base, headers = self._endpoint(model)
        started = time.monotonic()
        unmaskers: dict[tuple[int, str], StreamUnmasker] = {}
        usage = Usage()
        served = model.id
        finish: str | None = None
        ttft: float | None = None
        output_text: list[str] = []
        async with self._http.stream(
            "POST",
            f"{base}/chat/completions",
            json=body,
            headers=headers,
            auth=_provider_auth,
            follow_redirects=False,
            timeout=httpx.Timeout(
                self._room(first_end), connect=self.settings.ai_connect_timeout_seconds
            ),
        ) as response:
            if response.status_code >= 400:
                await response.aread()
                raise _CandidateFailedError(
                    classify(response, self.settings.ai_breaker_rate_limit_seconds)
                )
            async for chunk in self._in_time(_sse_chunks(response), end, first_end):
                if chunk.get("error"):
                    raise _CandidateFailedError(
                        _body_error(chunk, self.settings.ai_breaker_rate_limit_seconds)
                        or Failure("server", "stream error")
                    )
                served = str(chunk.get("model") or served)
                if chunk.get("usage"):
                    raw = chunk["usage"]
                    usage = Usage(
                        int(raw.get("prompt_tokens") or 0), int(raw.get("completion_tokens") or 0)
                    )
                    usage.cost_usd = float(raw.get("cost") or 0.0) or (
                        self.catalog.get(served) or model
                    ).cost(usage.input_tokens, usage.output_tokens)
                for choice in chunk.get("choices") or []:
                    finish = self._unmask_delta(choice, unmaskers, masker, output_text) or finish
                if not (chunk.get("choices") or chunk.get("usage")):
                    continue
                if ttft is None and any(
                    (c.get("delta") or {}).get("content")
                    or (c.get("delta") or {}).get("tool_calls")
                    for c in chunk.get("choices") or []
                ):
                    ttft = (time.monotonic() - started) * 1000
                    metrics.AI_TTFT.labels(route or "model", served).observe(ttft / 1000)
                chunk.setdefault("object", "chat.completion.chunk")
                yield chunk
        latency = (time.monotonic() - started) * 1000
        await self.state.observe(
            served, latency_ms=latency, ok=True, ttft_ms=ttft, alpha=self.settings.ai_ewma_alpha
        )
        await self.recover(model)
        metrics.AI_LATENCY.labels(route or "model", served).observe(latency / 1000)
        metrics.AI_REQUESTS.labels(route or "model", served, request.product, "ok").inc()
        for direction, count in (("input", usage.input_tokens), ("output", usage.output_tokens)):
            metrics.AI_TOKENS.labels(route or "model", served, request.product, direction).inc(
                count
            )
        metrics.AI_COST.labels(route or "model", served, request.product).inc(usage.cost_usd)
        tracing.record_response(
            span,
            model=served,
            response_id=None,
            finish_reason=finish,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cost_usd=usage.cost_usd,
            input_messages=tracing.content(messages, self.settings.ai_trace_content),
            output_messages=tracing.content("".join(output_text), self.settings.ai_trace_content),
        )
        yield {
            "object": "resana.stream.summary",
            "model": served,
            "provider": model.provider,
            "route": route,
            "finish_reason": finish,
            "usage": {
                "input_tokens": usage.input_tokens,
                "output_tokens": usage.output_tokens,
                "cost_usd": usage.cost_usd,
            },
            "ttft_ms": int(ttft) if ttft is not None else None,
            "latency_ms": int(latency),
            "masked_entities": masker.count,
        }

    @staticmethod
    def _unmask_delta(
        choice: dict[str, Any],
        unmaskers: dict[tuple[int, str], StreamUnmasker],
        masker: Masker,
        output_text: list[str],
    ) -> str | None:
        delta = choice.get("delta") or {}
        delta.pop("reasoning", None)
        delta.pop("reasoning_details", None)
        index = int(choice.get("index") or 0)
        if delta.get("content"):
            output_text.append(delta["content"])
            unmasker = unmaskers.setdefault((index, "content"), StreamUnmasker(masker))
            delta["content"] = unmasker.feed(delta["content"])
        for call in delta.get("tool_calls") or []:
            fn = call.get("function") or {}
            if fn.get("arguments"):
                key = (index, f"tool:{call.get('index', 0)}")
                fn["arguments"] = unmaskers.setdefault(key, StreamUnmasker(masker)).feed(
                    fn["arguments"]
                )
        if not choice.get("finish_reason"):
            return None
        for (owner, part), unmasker in unmaskers.items():
            if owner != index:
                continue
            rest = unmasker.flush()
            if not rest:
                continue
            if part == "content":
                delta["content"] = (delta.get("content") or "") + rest
            else:
                position = int(part.split(":", 1)[1])
                delta.setdefault("tool_calls", []).append(
                    {"index": position, "function": {"arguments": rest}}
                )
        choice["delta"] = delta
        return str(choice["finish_reason"])

    # ---- embeddings, transcription ------------------------------------------------------

    def embedding_pool(self, model: str | None = None) -> list[ModelInfo]:
        """Embedding models in a stable order: vectors from different models do not mix, so the
        same model answers every call while it is healthy (pin one with ai_route_models.embed)."""
        pool = [m for m in self._pool("embedding") if self.allowed(m)[0]]
        if model:
            pool = [m for m in pool if m.id == model]
            if not pool:
                raise AiRequestError(f"embedding model {model} is not available")
        s = self.settings
        pinned = s.ai_route_models.get("embed") or []

        def rank(m: ModelInfo) -> tuple[int, bool, float, str]:
            pin = next((i for i, p in enumerate(pinned) if fnmatchcase(m.id, p)), len(pinned))
            prior = m.prior(
                s.ai_model_priors,
                size_weight=s.ai_prior_size_weight,
                capability_bonus=s.ai_prior_capability_bonus,
            )
            return (pin, not m.free, -prior, m.id)

        return sorted(pool, key=rank)

    async def embed(
        self,
        texts: list[str],
        *,
        model: str | None = None,
        product: str = "core",
        org_id: str | None = None,
    ) -> tuple[str, list[list[float]], Usage]:
        pool = self.embedding_pool(model)
        masker = Masker() if self._pii else Masker.disabled()
        attempts: list[str] = []
        for info in [m for m in pool if self.usable(m)][: self.settings.ai_max_candidates]:
            if not await self.admit(info):
                attempts.append(f"{info.id}: circuit open")
                continue
            base, headers = self._endpoint(info)
            inputs = [masker.mask(t) for t in texts] if info.external else texts
            started = time.monotonic()
            with tracing.model_span(
                "embeddings",
                model=info.id,
                provider=info.provider,
                route="embed",
                product=product,
                org_id=org_id,
            ) as span:
                try:
                    body: dict[str, Any] = {"model": info.id, "input": inputs}
                    if info.provider == "openrouter":
                        body["provider"] = {
                            "data_collection": self.settings.ai_openrouter_data_collection
                        }
                    response = await self._http.post(
                        f"{base}/embeddings",
                        json=body,
                        headers=headers,
                        auth=_provider_auth,
                        follow_redirects=False,
                        timeout=self.settings.ai_timeout_seconds,
                    )
                except httpx.HTTPError as exc:
                    failure = Failure("network", repr(exc))
                    tracing.fail(span, exc, failure.kind)
                    attempts.append(f"{info.id}: {failure}")
                    await self.trip(info, failure)
                    continue
                if response.status_code >= 400:
                    failure = classify(response, self.settings.ai_breaker_rate_limit_seconds)
                    tracing.fail(span, failure.detail, failure.kind)
                    attempts.append(f"{info.id}: {failure}")
                    await self.trip(info, failure)
                    continue
                payload = response.json()
                data = payload.get("data") or []
                if len(data) != len(texts):
                    attempts.append(f"{info.id}: incomplete reply")
                    continue
                vectors = [
                    list(map(float, d["embedding"]))
                    for d in sorted(data, key=lambda d: d.get("index", 0))
                ]
                raw = payload.get("usage") or {}
                usage = Usage(int(raw.get("prompt_tokens") or raw.get("total_tokens") or 0), 0)
                usage.cost_usd = float(raw.get("cost") or 0.0) or info.cost(usage.input_tokens, 0)
                tracing.record_response(
                    span,
                    model=info.id,
                    response_id=None,
                    finish_reason=None,
                    input_tokens=usage.input_tokens,
                    output_tokens=0,
                    cost_usd=usage.cost_usd,
                )
            latency = (time.monotonic() - started) * 1000
            await self.state.observe(
                info.id,
                latency_ms=latency,
                ok=True,
                ttft_ms=None,
                alpha=self.settings.ai_ewma_alpha,
            )
            metrics.AI_REQUESTS.labels("embed", info.id, product, "ok").inc()
            metrics.AI_TOKENS.labels("embed", info.id, product, "input").inc(usage.input_tokens)
            return info.id, vectors, usage
        raise AiUnavailableError(
            "; ".join(attempts) or "no embedding model is available", attempts=attempts
        )

    async def transcribe(
        self,
        audio: bytes,
        *,
        filename: str,
        content_type: str | None,
        language: str,
        hint: str | None,
        product: str,
        org_id: str | None,
    ) -> tuple[str, str, Usage]:
        s = self.settings
        if s.ai_transcription_url:
            headers = {}
            key = s.ai_transcription_api_key.get_secret_value()
            if key:
                headers["Authorization"] = f"Bearer {key}"
            data = {"model": s.ai_transcription_model, "language": language}
            if hint:
                data["prompt"] = hint
            try:
                response = await self._http.post(
                    s.ai_transcription_url.rstrip("/") + "/audio/transcriptions",
                    files={"file": (filename, audio, content_type or "application/octet-stream")},
                    data=data,
                    headers=headers,
                    auth=_provider_auth,
                    follow_redirects=False,
                    timeout=s.ai_timeout_seconds,
                )
            except httpx.HTTPError as exc:
                raise AiUnavailableError(f"transcription service: {exc!r}") from exc
            if response.status_code >= 400:
                raise AiUnavailableError(f"transcription service: HTTP {response.status_code}")
            try:
                payload = response.json()
            except ValueError:
                raise AiInvalidOutputError(["invalid speech response"]) from None
            text = payload.get("text") if isinstance(payload, dict) else None
            return _transcript(text), s.ai_transcription_model, Usage()
        fmt = (
            filename.rsplit(".", 1)[-1]
            if "." in filename
            else (content_type or "").rsplit("/", 1)[-1]
        ).lower()
        fmt = {"oga": "ogg", "opus": "ogg", "mpeg": "mp3", "x-wav": "wav", "mp4": "m4a"}.get(
            fmt, fmt
        )
        language_name = {"fa": "Persian", "en": "English", "ar": "Arabic"}.get(language, language)
        instruction = (
            f"Transcribe this audio verbatim in {language_name}. Write numbers as spoken. "
            "Return only the transcript text, nothing else. If there is no speech, return an empty string."
        )
        if hint:
            instruction += f" Vocabulary hints: {hint[:200]}"
        request = ChatRequest(
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": instruction},
                        {
                            "type": "input_audio",
                            "input_audio": {
                                "data": base64.b64encode(audio).decode(),
                                "format": fmt or "ogg",
                            },
                        },
                    ],
                }
            ],
            route="fast",
            temperature=0,
            max_tokens=2048,
            product=product,
            org_id=org_id,
            mask_pii=False,
            cache=False,
        )
        result = await self.chat(request)
        return _transcript(result.text), result.model, result.usage


def _transcript(text: object) -> str:
    """Silence, punctuation and malformed provider output are not usable transcripts."""
    if not isinstance(text, str) or not any(char.isalnum() for char in text):
        raise AiInvalidOutputError(["speech response contained no words"])
    return text.strip()


def _with_schema_hint(
    messages: list[dict[str, Any]], schema: dict[str, Any]
) -> list[dict[str, Any]]:
    hint = (
        "\n\nRespond with a single JSON object and nothing else. It must validate against this "
        f"JSON Schema:\n{json.dumps(schema, ensure_ascii=False)}"
    )
    out = [dict(m) for m in messages]
    for message in out:
        if message.get("role") == "system" and isinstance(message.get("content"), str):
            message["content"] += hint
            return out
    return [{"role": "system", "content": hint.strip()}, *out]


def _unmask_message(message: dict[str, Any], masker: Masker) -> dict[str, Any]:
    if not masker.mapping:
        return message
    out = dict(message)
    if isinstance(out.get("content"), str):
        out["content"] = masker.unmask_text(out["content"])
    calls = []
    for call in out.get("tool_calls") or []:
        fn = dict(call.get("function") or {})
        if isinstance(fn.get("arguments"), str):
            fn["arguments"] = masker.unmask_json_text(fn["arguments"])
        calls.append({**call, "function": fn})
    if calls:
        out["tool_calls"] = calls
    return out


def _mask_message(message: dict[str, Any], masker: Masker) -> dict[str, Any]:
    if not masker.mapping:
        return message
    reverse = sorted(masker.mapping.items(), key=lambda kv: -len(kv[1]))

    def hide(text: str) -> str:
        for token, value in reverse:
            text = text.replace(value, token)
        return text

    out = dict(message)
    if isinstance(out.get("content"), str):
        out["content"] = hide(out["content"])
    calls = []
    for call in out.get("tool_calls") or []:
        fn = dict(call.get("function") or {})
        if isinstance(fn.get("arguments"), str):
            fn["arguments"] = hide(fn["arguments"])
        calls.append({**call, "function": fn})
    if calls:
        out["tool_calls"] = calls
    return out


def _parsed(message: dict[str, Any], request: ChatRequest) -> dict[str, Any] | None:
    if not request.wants_json or message.get("tool_calls"):
        return None
    value, errors = parse_json_answer(str(message.get("content") or ""), request.schema)
    return value if not errors else None


async def _sse_chunks(response: httpx.Response) -> AsyncIterator[dict[str, Any]]:
    buffer: list[str] = []
    async for line in response.aiter_lines():
        if line.startswith(":"):
            continue
        if not line.strip():
            if buffer:
                data = "\n".join(buffer)
                buffer = []
                if data.strip() == "[DONE]":
                    return
                try:
                    yield json.loads(data)
                except json.JSONDecodeError:
                    continue
            continue
        if line.startswith("data:"):
            buffer.append(line[5:].lstrip())
    if buffer:
        data = "\n".join(buffer)
        if data.strip() != "[DONE]":
            try:
                yield json.loads(data)
            except json.JSONDecodeError:
                return


def static_models(providers: list[Any], embedding: Any | None) -> list[ModelInfo]:
    """Self-hosted or other OpenAI-compatible providers from ``CORE_LLM_PROVIDERS``.

    OpenRouter entries there are ignored: OpenRouter models come from the catalog by route, so
    retired ids pinned in old configuration can no longer break routing.
    """
    out: list[ModelInfo] = []
    for provider in providers:
        if "openrouter.ai" in provider.base_url or getattr(provider, "kind", "openai") != "openai":
            continue
        for model in provider.models:
            params = {"tools", "temperature", "max_tokens"}
            if model.structured == "json_schema":
                params |= {"structured_outputs", "response_format"}
            elif model.structured == "json_object":
                params.add("response_format")
            out.append(
                ModelInfo(
                    id=model.id,
                    name=model.id,
                    provider=provider.name,
                    context_length=32_768,
                    prompt_price=model.input_cost_per_mtok / 1e6,
                    completion_price=model.output_cost_per_mtok / 1e6,
                    parameters=frozenset(params),
                    region="global" if provider.external else "local",
                    external=provider.external,
                    base_url=provider.base_url,
                    api_key_env=provider.api_key_env,
                )
            )
    if embedding is not None and "openrouter.ai" not in embedding.base_url:
        out.extend(
            ModelInfo(
                id=model_id,
                name=model_id,
                kind="embedding",
                provider=embedding.name,
                context_length=8192,
                region="global" if embedding.external else "local",
                external=embedding.external,
                base_url=embedding.base_url,
                api_key_env=embedding.api_key_env,
            )
            for model_id in embedding.models
        )
    return out


def rerank_lexical(query: str, documents: list[str]) -> list[tuple[int, float]]:
    """BM25 ranking: the rule-based fallback of ``/ai/rerank`` when no embedding model answers."""
    from resana_core.services.ai import _tokens

    docs = [_tokens(d) for d in documents]
    terms = _tokens(query)
    if not docs or not terms:
        return [(i, 0.0) for i in range(len(documents))]
    avg = sum(len(d) for d in docs) / len(docs) or 1.0
    scores: list[tuple[int, float]] = []
    for index, doc in enumerate(docs):
        score = 0.0
        for term in terms:
            df = sum(1 for d in docs if term in d)
            if term not in doc:
                continue
            idf = math.log(1 + (len(docs) - df + 0.5) / (df + 0.5))
            score += idf * (2.2) / (1 + 1.2 * (0.25 + 0.75 * len(doc) / avg))
        scores.append((index, round(score, 4)))
    top = max((s for _, s in scores), default=0.0) or 1.0
    return sorted(((i, round(s / top, 4)) for i, s in scores), key=lambda x: -x[1])
