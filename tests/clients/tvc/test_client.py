"""Client-session behaviour: listing tools and the degraded paths."""

from __future__ import annotations

import asyncio

import pytest

from clients.tvc.auth import KeyringTokenStorage
from clients.tvc.client import RateLimitError, TransportError, list_tools
from tests.clients.tvc.fakes import (
    FakeKeyring,
    FakeMcpServer,
    StatusServer,
    closed_port,
    seed_tokens,
)


def _authed(url: str) -> None:
    seed_tokens(KeyringTokenStorage(url))


def test_session_lists_tools_from_the_fake_server(keyring: FakeKeyring) -> None:
    with FakeMcpServer() as server:
        _authed(server.url)
        names = [tool.name for tool in asyncio.run(list_tools(server.url))]
    assert "mcp-tv-get-ohlcv" in names
    assert "mcp-tv-search-symbols" in names


def test_rate_limit_is_reported(keyring: FakeKeyring) -> None:
    with StatusServer(429, "429 Too Many Requests: rate limit reached") as server:
        _authed(server.url)
        with pytest.raises(RateLimitError):
            asyncio.run(list_tools(server.url))


def test_transport_failure_is_surfaced(keyring: FakeKeyring) -> None:
    url = f"http://127.0.0.1:{closed_port()}/mcp"
    _authed(url)
    with pytest.raises(TransportError):
        asyncio.run(list_tools(url))
