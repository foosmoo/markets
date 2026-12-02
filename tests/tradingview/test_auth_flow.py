"""The OAuth flow itself: discovery, registration, PKCE, and the logged-in path."""

from __future__ import annotations

import asyncio
import time

import pytest

from tradingview.auth import DiscoveryFailed, KeyringTokenStorage, login
from tradingview.client import list_tools
from tests.tradingview.fakes import (
    ACCESS_TOKEN,
    STALE_TOKEN,
    FakeAuthServer,
    FakeKeyring,
    FakeMcpServer,
    StatusServer,
    seed_tokens,
)


def _auto_authorize(url: str) -> None:
    import httpx

    httpx.get(url, follow_redirects=True, timeout=10)


def test_login_runs_the_full_flow(keyring: FakeKeyring) -> None:
    with FakeAuthServer() as server:
        login(
            server.resource_url,
            storage=KeyringTokenStorage(server.resource_url),
            open_url=_auto_authorize,
            timeout=10,
        )
    # Discovery, registration, authorization and the token exchange all ran.
    assert server.register_requests, "dynamic client registration was skipped"
    assert server.authorize_requests, "the authorization endpoint was never hit"
    assert server.token_requests, "the token endpoint was never hit"
    assert server.token_requests[0]["grant_type"] == "authorization_code"
    assert keyring.token_blobs(), "tokens were not persisted"


def test_valid_tokens_do_not_open_a_browser(keyring: FakeKeyring) -> None:
    with FakeAuthServer() as server:
        storage = KeyringTokenStorage(server.resource_url)
        seed_tokens(storage)
        opened: list[str] = []
        login(server.resource_url, storage=storage, open_url=opened.append, timeout=5)
    assert opened == [], "the browser was opened even though tokens were valid"
    assert server.register_requests == [], (
        "the client re-registered despite valid tokens"
    )


def test_oauth_requests_carry_a_user_agent(keyring: FakeKeyring) -> None:
    """TradingView's edge answers 403 to UA-less requests, which the SDK's own
    discovery and registration requests are; ours must carry one."""
    with FakeAuthServer() as server:
        login(
            server.resource_url,
            storage=KeyringTokenStorage(server.resource_url),
            open_url=_auto_authorize,
            timeout=10,
        )
    assert server.user_agents, "the fake saw no requests"
    assert all(server.user_agents), f"a request had no User-Agent: {server.user_agents}"
    assert any("markets-tradingview" in (ua or "") for ua in server.user_agents)


def test_login_tolerates_a_405_on_the_post_auth_probe(keyring: FakeKeyring) -> None:
    """The real MCP endpoint answers 405 to an authenticated bare GET; that is
    not a login failure, so login judges success by the stored tokens."""
    with FakeAuthServer() as server:
        login(
            server.resource_url,
            storage=KeyringTokenStorage(server.resource_url),
            open_url=_auto_authorize,
            timeout=10,
        )
    assert any(
        bearer == f"Bearer {ACCESS_TOKEN}" for bearer in server.resource_requests
    ), "the authenticated GET was never retried"
    assert keyring.token_blobs(), "the 405 stopped the tokens being stored"


def test_an_expired_token_is_refreshed_not_re_authorized(keyring: FakeKeyring) -> None:
    """A stale access token takes the refresh path, not a full re-login.

    The SDK's provider does not restore the token's expiry from storage, so
    without the fix the stale token is sent, the request 401s, and a full
    authorization (here: the browser) is started instead.
    """
    with FakeAuthServer() as server:
        storage = KeyringTokenStorage(server.resource_url)
        # The stale token is rejected by the fake's /mcp, so only a real refresh
        # (which returns ACCESS_TOKEN) can make the request succeed.
        seed_tokens(storage, access_token=STALE_TOKEN, expires_in=1)
        keyring.set_password(
            "markets.tradingview",
            f"{server.resource_url}:tokens_issued_at",
            str(time.time() - 3600),
        )
        login(
            server.resource_url,
            storage=storage,
            open_url=lambda url: pytest.fail(f"browser opened for {url}"),
            timeout=5,
        )
    assert server.authorize_requests == [], "a full re-authorization was started"
    assert server.token_requests, "the token endpoint was never called"
    assert server.token_requests[0]["grant_type"] == "refresh_token"


def _expire_tokens(keyring: FakeKeyring, url: str) -> None:
    keyring.set_password(
        "markets.tradingview", f"{url}:tokens_issued_at", str(time.time() - 3600)
    )


def _seed_metadata(storage: KeyringTokenStorage, server: FakeAuthServer) -> None:
    from mcp.shared.auth import OAuthMetadata

    storage.save_metadata(
        OAuthMetadata(
            issuer=server.base_url,
            authorization_endpoint=f"{server.base_url}/authorize",
            token_endpoint=f"{server.base_url}/token",
            registration_endpoint=f"{server.base_url}/register",
        )
    )


def test_login_persists_the_metadata_for_later_refreshes(keyring: FakeKeyring) -> None:
    """The endpoints learned at login are kept, so a refresh needs no discovery."""
    with FakeAuthServer() as server:
        storage = KeyringTokenStorage(server.resource_url)
        login(
            server.resource_url,
            storage=storage,
            open_url=_auto_authorize,
            timeout=10,
        )
        assert storage.load_metadata() is not None


def test_refresh_uses_the_stored_metadata_without_discovery(
    keyring: FakeKeyring,
) -> None:
    with FakeAuthServer() as server:
        storage = KeyringTokenStorage(server.resource_url)
        seed_tokens(storage, access_token=STALE_TOKEN, expires_in=1)
        _expire_tokens(keyring, server.resource_url)
        _seed_metadata(storage, server)
        login(
            server.resource_url,
            storage=storage,
            open_url=lambda url: pytest.fail(f"browser opened for {url}"),
            timeout=5,
        )
        assert server.discovery_requests == [], "discovery ran despite stored metadata"
    assert server.token_requests[0]["grant_type"] == "refresh_token"


def test_discovery_failure_is_named_not_reported_as_logged_out(
    keyring: FakeKeyring,
) -> None:
    """A discovery failure must not masquerade as 'not logged in'."""
    with StatusServer(404) as server:
        storage = KeyringTokenStorage(server.url)
        seed_tokens(storage, access_token=STALE_TOKEN, expires_in=1)
        _expire_tokens(keyring, server.url)
        with pytest.raises(DiscoveryFailed) as caught:
            asyncio.run(list_tools(server.url, storage=storage))
    assert "discover" in str(caught.value).lower()


def test_call_tool_uses_stored_tokens_without_a_browser(keyring: FakeKeyring) -> None:
    with FakeMcpServer() as server:
        storage = KeyringTokenStorage(server.url)
        seed_tokens(storage)
        tools = asyncio.run(list_tools(server.url, storage=storage))
    assert "mcp-tv-get-ohlcv" in [t.name for t in tools]
