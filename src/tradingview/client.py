"""MCP session helpers: bring up a session, list tools, and call them.

Every call goes through a fresh session with the OAuth provider attached, so a
stored token is used and refreshed transparently. Failures are translated into
the small vocabulary the CLI reports: :class:`AuthRequired`,
:class:`RateLimitError` and :class:`TransportError`.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

import httpx2
from mcp import Client
from mcp.client.auth.exceptions import OAuthFlowError
from mcp.client.streamable_http import StreamableHTTPError, streamable_http_client
from mcp.shared.exceptions import MCPError
from mcp.types import CallToolResult, TextContent, Tool

from tradingview import budget, tools
from tradingview.auth import (
    DEFAULT_SERVER_URL,
    AuthRequired,
    DiscoveryFailed,
    KeyringTokenStorage,
    LoopbackCallback,
    TokenStorage,
    build_http_client,
)

T = TypeVar("T")


class RateLimitError(RuntimeError):
    """The server or the caller's plan refused the call as over a limit."""


class TransportError(RuntimeError):
    """The server could not be reached, or answered with an unexpected status."""


def _rate_limited(text: str) -> bool:
    lowered = text.lower()
    return (
        "429" in lowered
        or "rate limit" in lowered
        or "too many requests" in lowered
        or "plan limit" in lowered
        or "quota" in lowered
    )


def _leaves(exc: BaseException):
    """Flatten an ``ExceptionGroup`` (anyio task groups) to its leaf exceptions."""
    if isinstance(exc, BaseExceptionGroup):
        for inner in exc.exceptions:
            yield from _leaves(inner)
    else:
        yield exc


def _translate(exc: BaseException) -> RuntimeError | None:
    """Map one exception to the CLI's vocabulary, or ``None`` if it is not ours."""
    if isinstance(exc, DiscoveryFailed):
        # Pass it through unchanged: it must not be flattened into "not logged in".
        return exc
    if isinstance(exc, OAuthFlowError):
        return AuthRequired("not logged in; run `tradingview auth login`")
    if isinstance(exc, httpx2.HTTPStatusError):
        if exc.response.status_code == 429:
            return RateLimitError(
                "the TradingView MCP rate or plan limit was reached; try later or "
                "raise your plan's limit"
            )
        return TransportError(f"HTTP {exc.response.status_code}")
    if isinstance(exc, httpx2.TransportError):
        return TransportError(str(exc))
    if isinstance(exc, (StreamableHTTPError, MCPError)):
        text = str(exc)
        if _rate_limited(text):
            return RateLimitError(text)
        return TransportError(text or "the MCP session failed")
    return None


def _storage(server_url: str, storage: TokenStorage | None) -> TokenStorage:
    return storage if storage is not None else KeyringTokenStorage(server_url)


async def _run(
    server_url: str,
    storage: TokenStorage,
    action: Callable[[Client], Awaitable[T]],
    *,
    callback: LoopbackCallback | None = None,
) -> T:
    http = build_http_client(server_url, storage, callback)
    transport = streamable_http_client(server_url, http_client=http)
    try:
        async with http, Client(transport) as client:
            return await action(client)
    except BaseException as exc:  # noqa: BLE001 - re-raised unless recognised
        translated = _translate(exc)
        if translated is None and isinstance(exc, BaseExceptionGroup):
            for leaf in _leaves(exc):
                translated = _translate(leaf)
                if translated is not None:
                    break
        if translated is None:
            raise
        raise translated from exc


async def list_tools(
    server_url: str = DEFAULT_SERVER_URL, *, storage: TokenStorage | None = None
) -> list[Tool]:
    async def _list(client: Client) -> list[Tool]:
        result = await client.list_tools()
        return list(result.tools)

    return await _run(server_url, _storage(server_url, storage), _list)


def structured_content(result: CallToolResult) -> Any:
    """The payload, parsed from JSON text when the server sends no structure.

    The TradingView tools publish no output schema, so their results arrive as a
    JSON string in the text content.
    """
    if result.structured_content is not None:
        return result.structured_content
    text = "\n".join(
        block.text for block in result.content if isinstance(block, TextContent)
    )
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def outcome(result: CallToolResult) -> str:
    """How the call ended, for the ledger: ok, rejected, or error."""
    if result.is_error:
        return "error"
    if tools.envelope_error(structured_content(result)) is not None:
        return "rejected"
    return "ok"


async def call_tool(
    server_url: str,
    name: str,
    arguments: dict[str, Any] | None = None,
    *,
    storage: TokenStorage | None = None,
    limit: int | None = None,
) -> CallToolResult:
    """Call one tool, recording it against the daily budget.

    Recording lives here rather than in the CLI so *every* caller is counted
    exactly once — the gated e2e calls this directly, and its calls were
    invisible to `budget usage`.
    """

    async def _call(client: Client) -> CallToolResult:
        return await client.call_tool(name, arguments or {})

    try:
        result = await _run(server_url, _storage(server_url, storage), _call)
    except AuthRequired:
        # No call was attempted, so nothing was spent.
        raise
    except RateLimitError, TransportError:
        budget.note_call(name, "error", limit=limit)
        raise
    budget.note_call(name, outcome(result), limit=limit)
    return result
