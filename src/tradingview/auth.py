"""OAuth 2.1 login for the TradingView MCP server, with tokens in the OS keyring.

The protocol flow — protected-resource and authorization-server discovery,
dynamic client registration, PKCE and refresh — is implemented by the MCP SDK's
``OAuthClientProvider``. This module contributes the two pieces it does not: a
keyring-backed :class:`TokenStorage` (so no token ever touches the disk) and a
loopback redirect handler that captures the browser consent redirect.
"""

from __future__ import annotations

import time
import webbrowser
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread
from urllib.parse import parse_qs, urlparse

import anyio
import httpx2
import keyring
from keyring.backends import fail as _fail_backend
from mcp.client.auth import OAuthClientProvider, TokenStorage
from mcp.client.auth.utils import (
    build_oauth_authorization_server_metadata_discovery_urls,
    build_protected_resource_metadata_discovery_urls,
    create_oauth_metadata_request,
    handle_auth_metadata_response,
    handle_protected_resource_response,
)
from mcp.shared.auth import (
    AuthorizationCodeResult,
    OAuthClientInformationFull,
    OAuthClientMetadata,
    OAuthMetadata,
    OAuthToken,
)
from mcp.shared.auth_utils import check_resource_allowed, resource_url_from_server_url

DEFAULT_SERVER_URL = "https://mcp.tradingview.com/mcp"
SERVICE = "markets.tradingview"
CALLBACK_PATH = "/callback"

# TradingView's edge (CloudFront) answers 403 to HTTP requests that carry no
# User-Agent. The SDK builds the OAuth discovery and registration requests from
# scratch, so they arrive without one; a request hook fills it in for every
# request, including those the auth flow yields.
USER_AGENT = "markets-tradingview/0.1 (+https://github.com/foosmoo/markets)"


class KeyringUnavailable(RuntimeError):
    """No OS keyring backend is available to hold the tokens."""


class AuthRequired(RuntimeError):
    """No usable tokens are stored; the user must log in first."""


class DiscoveryFailed(RuntimeError):
    """The authorization server could not be discovered, so a token could not be
    refreshed. Distinct from :class:`AuthRequired` so the message can name the
    real problem instead of telling the user to log in again for no reason."""


def keyring_available() -> bool:
    """Whether ``keyring`` has a real backend (not its "fail" stub)."""
    try:
        backend = keyring.get_keyring()
    except Exception:  # pragma: no cover - defensive against odd backends
        return False
    return not isinstance(backend, _fail_backend.Keyring)


class KeyringTokenStorage(TokenStorage):
    """Store the OAuth tokens and client registration in the OS keyring."""

    def __init__(
        self, server_url: str = DEFAULT_SERVER_URL, *, service: str = SERVICE
    ) -> None:
        self.server_url = server_url
        self.service = service
        if not keyring_available():
            raise KeyringUnavailable(
                "no OS keyring backend is available; enable one (e.g. gnome-keyring "
                "or a Secret Service provider) — tokens are never stored in plaintext"
            )

    def _key(self, kind: str) -> str:
        return f"{self.server_url}:{kind}"

    def _read(self, kind: str) -> str | None:
        try:
            return keyring.get_password(self.service, self._key(kind))
        except Exception as exc:  # keyring can fail at call time (locked, etc.)
            raise KeyringUnavailable(str(exc)) from exc

    def _write(self, kind: str, value: str) -> None:
        try:
            keyring.set_password(self.service, self._key(kind), value)
        except Exception as exc:
            raise KeyringUnavailable(str(exc)) from exc

    def _delete(self, kind: str) -> None:
        try:
            keyring.delete_password(self.service, self._key(kind))
        except Exception:
            return

    async def get_tokens(self) -> OAuthToken | None:
        raw = self._read("tokens")
        if not raw:
            return None
        token = OAuthToken.model_validate_json(raw)
        # The provider treats a loaded token as freshly issued, so report the
        # *remaining* lifetime rather than the original one; otherwise a token
        # that expired hours ago still looks valid and the refresh never fires.
        issued = self._read("tokens_issued_at")
        if token.expires_in is not None and issued is not None:
            try:
                elapsed = time.time() - float(issued)
            except ValueError:
                elapsed = 0.0
            token.expires_in = max(0, int(token.expires_in - elapsed))
        return token

    async def set_tokens(self, tokens: OAuthToken) -> None:
        self._write("tokens", tokens.model_dump_json())
        self._write("tokens_issued_at", str(time.time()))

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        raw = self._read("client_info")
        return OAuthClientInformationFull.model_validate_json(raw) if raw else None

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        self._write("client_info", client_info.model_dump_json())

    def load_metadata(self) -> OAuthMetadata | None:
        """The authorization-server metadata learned at login, if it was stored.

        Persisting it means a refresh needs no discovery round trip — and cannot
        be broken by one failing.
        """
        raw = self._read("oauth_metadata")
        return OAuthMetadata.model_validate_json(raw) if raw else None

    def save_metadata(self, metadata: OAuthMetadata) -> None:
        self._write("oauth_metadata", metadata.model_dump_json())

    def clear(self) -> None:
        for kind in ("tokens", "tokens_issued_at", "client_info", "oauth_metadata"):
            self._delete(kind)

    def describe(self) -> dict:
        """A presence/lifetime summary that carries no token material."""
        raw = self._read("tokens")
        if not raw:
            return {"authenticated": False}
        token = OAuthToken.model_validate_json(raw)
        issued = self._read("tokens_issued_at")
        expires_in: int | None = None
        if token.expires_in is not None and issued is not None:
            elapsed = time.time() - float(issued)
            expires_in = max(0, int(token.expires_in - elapsed))
        return {
            "authenticated": True,
            "server": self.server_url,
            "scope": token.scope,
            "expires_in": expires_in,
            "refresh_token": bool(token.refresh_token),
        }


class LoopbackCallback:
    """Serve the OAuth redirect on ``127.0.0.1`` and capture the code."""

    def __init__(
        self, *, open_url: Callable[[str], None] | None = None, timeout: float = 300.0
    ) -> None:
        self.open_url = open_url
        self.timeout = timeout
        self._result: AuthorizationCodeResult | None = None
        self._done = Event()
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: Thread | None = None

    def __enter__(self) -> LoopbackCallback:
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802 - http.server API
                parsed = urlparse(self.path)
                if parsed.path != CALLBACK_PATH:
                    self.send_error(404)
                    return
                query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
                outer._result = AuthorizationCodeResult(
                    code=query.get("code"),
                    state=query.get("state"),
                    iss=query.get("iss"),
                )
                body = b"Login complete. You can close this tab."
                self.send_response(200)
                self.send_header("content-type", "text/plain")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                outer._done.set()

            def log_message(self, *args: object) -> None:
                return

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        assert self._httpd is not None and self._thread is not None
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join()

    @property
    def redirect_uri(self) -> str:
        assert self._httpd is not None
        host, port = self._httpd.server_address[:2]
        return f"http://{host}:{port}{CALLBACK_PATH}"

    async def on_redirect(self, url: str) -> None:
        if self.open_url is not None:
            self.open_url(url)
            return
        print(f"Open this URL to authorize the client:\n  {url}", flush=True)
        webbrowser.open(url)

    async def on_callback(self) -> AuthorizationCodeResult:
        completed = await anyio.to_thread.run_sync(self._done.wait, self.timeout)
        if not completed:
            raise TimeoutError("timed out waiting for the browser authorization")
        assert self._result is not None
        return self._result


def _load_metadata(storage: TokenStorage) -> OAuthMetadata | None:
    """Metadata the storage kept from login, when the storage offers it."""
    loader = getattr(storage, "load_metadata", None)
    return loader() if callable(loader) else None


def _save_metadata(storage: TokenStorage, metadata: OAuthMetadata) -> None:
    saver = getattr(storage, "save_metadata", None)
    if callable(saver):
        saver(metadata)


class ExpiryAwareProvider(OAuthClientProvider):
    """An ``OAuthClientProvider`` that can refresh *before* its first request.

    Two SDK gaps make a stored session unusable once its access token lapses:

    1. ``_initialize`` never sets ``token_expiry_time``, and ``is_token_valid()``
       reads a ``None`` expiry as "valid forever" — so the stale token is sent
       and the request 401s into a full re-authorization instead of a refresh.
    2. ``_refresh_token`` builds its URL from ``oauth_metadata``, which the SDK
       only discovers *inside* the 401 branch. Without it, it guesses
       ``<server-origin>/token`` — wrong when the authorization server lives on
       another host, as TradingView's does (it answered 404).

    So this restores the expiry on load (paired with
    :meth:`KeyringTokenStorage.get_tokens`, which reports the *remaining*
    lifetime) and discovers the metadata when a refresh is actually needed.
    """

    async def _initialize(self) -> None:
        await super()._initialize()
        tokens = self.context.current_tokens
        if tokens is None:
            return
        self.context.update_token_expiry(tokens)
        if self.context.oauth_metadata is not None:
            return
        # Prefer what login already learned: a refresh then needs no round trip
        # and cannot be broken by discovery failing.
        stored = _load_metadata(self.context.storage)
        if stored is not None:
            self.context.oauth_metadata = stored
            return
        if self.context.is_token_valid():
            return
        await self._discover_metadata()
        if self.context.oauth_metadata is None:
            raise DiscoveryFailed(
                "could not discover the TradingView authorization server to refresh "
                "the stored token; run `tradingview auth login` to start a fresh session"
            )
        _save_metadata(self.context.storage, self.context.oauth_metadata)

    async def _discover_metadata(self) -> None:
        """The SDK's own discovery, run before a refresh rather than after a 401."""
        # The request hook matters: httpx's send() does not merge client-level
        # headers into a pre-built request, so a `headers=` argument would be
        # ignored and the edge would answer 403 to the UA-less request.
        async with httpx2.AsyncClient(
            event_hooks={"request": [_ensure_user_agent]}
        ) as client:
            for url in build_protected_resource_metadata_discovery_urls(
                None, self.context.server_url
            ):
                protected = await handle_protected_resource_response(
                    await client.send(create_oauth_metadata_request(url))
                )
                if protected is None:
                    continue
                if protected.resource and not check_resource_allowed(
                    requested_resource=resource_url_from_server_url(
                        self.context.server_url
                    ),
                    configured_resource=str(protected.resource),
                ):
                    return
                self.context.protected_resource_metadata = protected
                if protected.authorization_servers:
                    self.context.auth_server_url = str(
                        protected.authorization_servers[0]
                    )
                break

            for url in build_oauth_authorization_server_metadata_discovery_urls(
                self.context.auth_server_url, self.context.server_url
            ):
                ok, metadata = await handle_auth_metadata_response(
                    await client.send(create_oauth_metadata_request(url))
                )
                if not ok:
                    return
                if metadata is not None:
                    self.context.oauth_metadata = metadata
                    return


def build_provider(
    server_url: str, storage: TokenStorage, callback: LoopbackCallback | None = None
) -> OAuthClientProvider:
    """An ``OAuthClientProvider``; without a callback it never starts a browser."""
    redirect_uris = (
        [callback.redirect_uri]
        if callback is not None
        else [f"http://127.0.0.1{CALLBACK_PATH}"]
    )
    metadata = OAuthClientMetadata(
        client_name="markets tradingview",
        redirect_uris=redirect_uris,
        grant_types=["authorization_code", "refresh_token"],
        response_types=["code"],
        token_endpoint_auth_method="none",
    )
    return ExpiryAwareProvider(
        server_url,
        metadata,
        storage,
        redirect_handler=callback.on_redirect if callback is not None else None,
        callback_handler=callback.on_callback if callback is not None else None,
    )


async def _ensure_user_agent(request: httpx2.Request) -> None:
    """Fill in the User-Agent the SDK's own OAuth requests omit (see USER_AGENT)."""
    if "user-agent" not in request.headers:
        request.headers["user-agent"] = USER_AGENT


def _http_client(provider: OAuthClientProvider) -> httpx2.AsyncClient:
    return httpx2.AsyncClient(
        auth=provider, event_hooks={"request": [_ensure_user_agent]}
    )


def build_http_client(
    server_url: str, storage: TokenStorage, callback: LoopbackCallback | None = None
) -> httpx2.AsyncClient:
    return _http_client(build_provider(server_url, storage, callback))


async def _trigger_authorization(
    server_url: str, provider: OAuthClientProvider
) -> None:
    """One request to the protected resource, so the provider logs in on a 401.

    The response status is not a success signal: the MCP endpoint rejects a bare
    GET with 405 once authenticated (a real session is a JSON-RPC POST). Success
    is judged by the tokens the flow stored, not by this response.
    """
    async with _http_client(provider) as http:
        await http.get(server_url, follow_redirects=False)


def login(
    server_url: str = DEFAULT_SERVER_URL,
    *,
    storage: TokenStorage | None = None,
    open_url: Callable[[str], None] | None = None,
    timeout: float = 300.0,
) -> None:
    """Run the browser login and persist the tokens in the keyring."""
    if storage is None:
        storage = KeyringTokenStorage(server_url)
    with LoopbackCallback(open_url=open_url, timeout=timeout) as callback:
        provider = build_provider(server_url, storage, callback)
        anyio.run(_trigger_authorization, server_url, provider)
    tokens = anyio.run(storage.get_tokens)
    if tokens is None or not tokens.access_token:
        raise RuntimeError("authorization finished without storing a token")
    if provider.context.oauth_metadata is not None:
        # Keep the discovered endpoints, so later refreshes need no discovery.
        _save_metadata(storage, provider.context.oauth_metadata)


def logout(
    server_url: str = DEFAULT_SERVER_URL, *, storage: KeyringTokenStorage | None = None
) -> None:
    storage = storage or KeyringTokenStorage(server_url)
    storage.clear()


def has_tokens(server_url: str = DEFAULT_SERVER_URL, *, service: str = SERVICE) -> bool:
    if not keyring_available():
        return False
    return keyring.get_password(service, f"{server_url}:tokens") is not None
