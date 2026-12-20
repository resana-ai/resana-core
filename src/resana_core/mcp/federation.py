"""Talking to products' MCP servers with the official MCP client over streamable HTTP.

Every request carries a delegated token for that product (see :mod:`resana_core.mcp.tokens`), so a
connection is opened per request. Tool lists are the same for every caller of a product; they are
kept for ``CORE_MCP_TOOLS_CACHE_SECONDS`` per process.
"""

import hashlib
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx2
import structlog
from mcp import Client, MCPError
from mcp.client.streamable_http import streamable_http_client
from mcp.types import CONNECTION_CLOSED, REQUEST_TIMEOUT, CallToolResult, Tool

from resana_core.ai import metrics
from resana_core.ai.config import AiLayerSettings

log = structlog.get_logger(__name__)

REFUSED_PAUSE = 5.0  # seconds; see Federation._silent


class ProductUnavailableError(Exception):
    """The product's MCP server could not be reached or refused Core's token."""


class ResultUnknownError(ProductUnavailableError):
    """The call was sent and no answer came: the product may have done it, or still be at it."""


def _cause(exc: BaseException) -> BaseException:
    """The error itself: the MCP client reports it inside a group that says nothing."""
    while isinstance(exc, BaseExceptionGroup):
        exc = exc.exceptions[0]
    return exc


def _text(exc: BaseException) -> str:
    return (str(exc) or type(exc).__name__)[:300]


def _unanswered(cause: BaseException) -> bool:
    """Whether a call that was sent ended without the product's word on it."""
    if isinstance(cause, MCPError):
        return cause.code in (REQUEST_TIMEOUT, CONNECTION_CLOSED)
    if isinstance(cause, httpx2.HTTPStatusError):
        return cause.response.status_code >= 500
    return True


@dataclass(frozen=True, slots=True)
class RemoteTool:
    product: str
    name: str
    description: str
    input_schema: dict[str, Any]
    annotations: dict[str, Any]
    output_schema: dict[str, Any] | None = None
    title: str | None = None
    scope: str | None = None  # the product's scope the tool needs, where the product states it

    @property
    def full_name(self) -> str:
        return f"{self.product}.{self.name}"

    @property
    def mark(self) -> str:
        """Changes when the server says something else about what the tool does."""
        told = json.dumps([self.title, self.description, self.annotations], sort_keys=True)
        return hashlib.sha256(told.encode()).hexdigest()[:16]


# A tool's ``_meta`` key: the call and its approval are for the person alone, never an employer's.
SUBJECT_ONLY = "ai.resana/subject-only"
# The one scope of the product a tool needs. The gateway leaves a tool out of the list of a token that
# lacks it; the product itself still decides at every call.
SCOPE = "ai.resana/scope"


def _annotations(tool: Tool) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if (tool.meta or {}).get(SUBJECT_ONLY) is True:
        out["subjectOnly"] = True
    if tool.annotations is None:
        return out
    hints = tool.annotations
    if hints.read_only_hint is not None:
        out["readOnlyHint"] = hints.read_only_hint
    if hints.destructive_hint is not None:
        out["destructiveHint"] = hints.destructive_hint
    if hints.idempotent_hint is not None:
        out["idempotentHint"] = hints.idempotent_hint
    if hints.open_world_hint is not None:
        out["openWorldHint"] = hints.open_world_hint
    return out


def _scope(tool: Tool) -> str | None:
    said = (tool.meta or {}).get(SCOPE)
    return said if isinstance(said, str) and said else None


def _remote(product: str, tool: Tool) -> RemoteTool:
    return RemoteTool(
        product=product,
        name=tool.name,
        title=tool.title,
        description=tool.description or "",
        input_schema=dict(tool.input_schema or {"type": "object"}),
        output_schema=dict(tool.output_schema) if tool.output_schema else None,
        annotations=_annotations(tool),
        scope=_scope(tool),
    )


@dataclass(slots=True)
class Federation:
    settings: AiLayerSettings
    # told a product's tools when it answered, None when it did not
    saw: Callable[[str, list[RemoteTool] | None], Awaitable[None]] | None = None
    _tools: dict[str, tuple[float, list[RemoteTool]]] = field(default_factory=dict)
    _down: dict[str, float] = field(default_factory=dict)

    def _client(
        self, url: str, token: str, key: str | None = None, *, slow_read: bool = False
    ) -> Client:
        # Masir waits 95 seconds for Core to draft the cards. Allow five more for
        # the product to validate the quoted passages and send the result back.
        ordinary = self.settings.mcp_product_timeout_seconds
        read = max(ordinary, 100.0) if slow_read else ordinary
        headers = {"Authorization": f"Bearer {token}"}
        if key:
            headers["Idempotency-Key"] = key
        http = httpx2.AsyncClient(
            headers=headers,
            timeout=httpx2.Timeout(ordinary, read=read),
        )
        return Client(
            streamable_http_client(url, http_client=http),
            cache=None,
            read_timeout_seconds=read,
        )

    def cached(self, product: str) -> list[RemoteTool] | None:
        hit = self._tools.get(product)
        if hit is None or hit[0] < time.monotonic():
            return None
        return hit[1]

    def down(self, product: str) -> bool:
        """A product that did not answer is not asked again for a little while."""
        until = self._down.get(product)
        return until is not None and until > time.monotonic()

    def forget(self, product: str | None = None) -> None:
        if product is None:
            self._tools.clear()
        else:
            self._tools.pop(product, None)

    async def list_tools(self, product: str, url: str, token: str) -> list[RemoteTool]:
        cached = self.cached(product)
        if cached is not None:
            return cached
        if self.down(product):
            raise ProductUnavailableError(f"{product} did not answer a moment ago")
        tools: list[RemoteTool] = []
        try:
            async with self._client(url, token) as client:
                cursor: str | None = None
                for _ in range(20):
                    page = await client.list_tools(cursor=cursor)
                    tools.extend(_remote(product, tool) for tool in page.tools)
                    cursor = page.next_cursor
                    if not cursor:
                        break
        except Exception as exc:
            log.warning("mcp.product_list_failed", product=product, error=_text(_cause(exc)))
            await self._silent(product, refused=isinstance(_cause(exc), httpx2.ConnectError))
            raise ProductUnavailableError(
                f"{product} did not answer: {_text(_cause(exc))}"
            ) from exc
        self._down.pop(product, None)
        metrics.MCP_PRODUCT_UP.labels(product).set(1)
        metrics.MCP_OBSERVED.labels(product, "availability").set_to_current_time()
        if self.saw:
            await self.saw(product, tools)
        self._tools[product] = (time.monotonic() + self.settings.mcp_tools_cache_seconds, tools)
        return tools

    async def call_tool(
        self,
        product: str,
        url: str,
        token: str,
        tool: str,
        arguments: dict[str, Any],
        *,
        key: str | None = None,
    ) -> CallToolResult:
        """Send the call once. It is never sent again from here, because a product that was too
        slow to answer may have done it; ``key`` lets the product recognise a second attempt."""
        opened = False
        try:
            draft = product == "masir" and tool == "draft_cards"
            async with self._client(url, token, key, slow_read=draft) as client:
                opened = True
                return await client.call_tool(tool, arguments)
        except Exception as exc:
            cause = _cause(exc)
            log.warning("mcp.product_call_failed", product=product, tool=tool, error=_text(cause))
            if not opened and isinstance(cause, httpx2.ConnectError):  # the call never left
                self.forget(product)
                await self._silent(product, refused=True)
                raise ProductUnavailableError(
                    f"{product} cannot be reached right now; nothing was done"
                ) from exc
            if opened and _unanswered(cause):
                raise ResultUnknownError(f"{product}.{tool}: {_text(cause)}") from exc
            raise ProductUnavailableError(f"{product}.{tool} failed: {_text(cause)}") from exc

    async def _silent(self, product: str, *, refused: bool = False) -> None:
        """A product that keeps Core waiting is left alone for a while. One that refuses the
        connection at once costs nothing to ask again, and is most likely just starting."""
        pause = self.settings.mcp_product_retry_seconds
        self._down[product] = time.monotonic() + (min(pause, REFUSED_PAUSE) if refused else pause)
        metrics.MCP_PRODUCT_UP.labels(product).set(0)
        metrics.MCP_OBSERVED.labels(product, "availability").set_to_current_time()
        if self.saw:
            await self.saw(product, None)
