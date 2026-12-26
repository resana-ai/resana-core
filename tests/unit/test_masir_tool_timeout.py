"""Only a read-only card proposal needs enough time for a second trip to Core."""

from unittest.mock import AsyncMock, patch

import pytest
from mcp.types import CallToolResult, ListToolsResult

from resana_core.ai.config import AiLayerSettings
from resana_core.mcp.federation import Federation, ResultUnknownError


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("product", "tool", "usual", "expected"),
    [
        ("masir", "draft_cards", 30, 100),
        ("masir", "draft_cards", 110, 110),
        ("masir", "add_card", 30, 30),
        ("masir", "draft_cards", 8, 100),
        ("masir", None, 8, 8),
        ("other", "draft_cards", 8, 8),
        ("masir", "list_due_cards", 8, 8),
    ],
)
async def test_only_card_draft_gets_the_long_read_budget(
    product: str, tool: str | None, usual: float, expected: float
) -> None:
    fed = Federation(AiLayerSettings(mcp_product_timeout_seconds=usual))
    url = "http://127.0.0.1:9350/mcp/"
    with (
        patch("resana_core.mcp.federation.Client") as client,
        patch("resana_core.mcp.federation.httpx2.AsyncClient") as http,
    ):
        session = client.return_value.__aenter__.return_value
        if tool is None:
            session.list_tools = AsyncMock(return_value=ListToolsResult(tools=[]))
            await fed.list_tools(product, url, "test")
        else:
            session.call_tool = AsyncMock(return_value=CallToolResult(content=[]))
            await fed.call_tool(product, url, "test", tool, {}, key="trial")
            session.call_tool.assert_awaited_once_with(tool, {})
            assert http.call_args.kwargs["headers"]["Idempotency-Key"] == "trial"
        timeout = http.call_args.kwargs["timeout"]
        assert timeout.connect == timeout.write == timeout.pool == usual
        assert timeout.read == client.call_args.kwargs["read_timeout_seconds"] == expected


@pytest.mark.anyio
async def test_unknown_draft_result_is_never_replayed() -> None:
    fed = Federation(AiLayerSettings())
    with (
        patch("resana_core.mcp.federation.Client") as client,
        patch("resana_core.mcp.federation.httpx2.AsyncClient"),
    ):
        session = client.return_value.__aenter__.return_value
        session.call_tool = AsyncMock(side_effect=TimeoutError())
        with pytest.raises(ResultUnknownError):
            await fed.call_tool("masir", "http://127.0.0.1:9350/mcp/", "test", "draft_cards", {})
        session.call_tool.assert_awaited_once()
