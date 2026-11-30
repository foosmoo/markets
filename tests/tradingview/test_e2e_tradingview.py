"""Opt-in live test against the real TradingView MCP server.

Requires ``MARKETS_E2E=1`` and a prior ``tradingview auth login`` (the tokens
live in the OS keyring). Read-only, and only a couple of calls.
"""

from __future__ import annotations

import asyncio

import pytest

from tests.e2e_gate import LIVE
from tradingview import auth
from tradingview.client import call_tool, list_tools

pytestmark = LIVE


@pytest.fixture(scope="module")
def server_url() -> str:
    url = auth.DEFAULT_SERVER_URL
    try:
        logged_in = auth.has_tokens(url)
    except Exception:
        logged_in = False
    if not logged_in:
        pytest.skip("not logged in; run `tradingview auth login` first")
    return url


def test_live_readonly_calls(server_url: str) -> None:
    tools = asyncio.run(list_tools(server_url))
    assert tools, "the server reported no tools"
    names = {tool.name for tool in tools}
    assert "mcp-tv-search-symbols" in names

    result = asyncio.run(
        call_tool(server_url, "mcp-tv-search-symbols", {"query": "apple"})
    )
    assert not result.is_error
    assert result.structured_content or result.content
