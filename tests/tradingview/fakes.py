"""Test doubles for the tradingview client.

- :class:`FakeKeyring` — an in-memory stand-in for the ``keyring`` module, and
  :class:`UnavailableKeyring` for the no-backend path.
- :class:`FakeAuthServer` — a loopback OAuth 2.1 authorization server (discovery,
  dynamic client registration, authorize, token) plus a bearer-protected
  resource, so the real SDK OAuth flow runs end to end against loopback.
- :class:`FakeMcpServer` — the SDK's own ``MCPServer`` with canned tools served
  over loopback HTTP, so the client speaks the actual MCP protocol.
- :class:`StatusServer` / :func:`closed_port` — for the rate-limit and
  transport-failure paths.

Nothing here reaches the network beyond ``127.0.0.1``.
"""

from __future__ import annotations

import http.server
import json
import socket
import threading
import time
import uvicorn
from urllib.parse import parse_qs, urlparse

from keyring.backends import fail as _fail_backend
from mcp.server import MCPServer

ACCESS_TOKEN = "test-access-token"
STALE_TOKEN = "stale-access-token"  # rejected by /mcp, so a refresh must replace it
REFRESH_TOKEN = "test-refresh-token"
AUTH_CODE = "test-auth-code"
CLIENT_ID = "test-client-id"


class FakeKeyring:
    """An in-memory ``keyring`` module: same four functions, no OS backend."""

    def __init__(self) -> None:
        self.store: dict[tuple[str, str], str] = {}
        self.set_calls: list[tuple[str, str]] = []

    def get_keyring(self) -> FakeKeyring:
        return self

    def get_password(self, service: str, username: str) -> str | None:
        return self.store.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self.set_calls.append((service, username))
        self.store[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        if (service, username) not in self.store:
            raise KeyError(username)
        del self.store[(service, username)]

    def token_blobs(self) -> list[str]:
        return [
            value
            for (service, username), value in self.store.items()
            if username.endswith(":tokens")
        ]


class UnavailableKeyring:
    """A ``keyring`` module with no usable backend (as on a headless host)."""

    def get_keyring(self) -> _fail_backend.Keyring:
        return _fail_backend.Keyring()

    def get_password(self, service: str, username: str) -> str | None:
        raise RuntimeError("no keyring backend")

    def set_password(self, service: str, username: str, password: str) -> None:
        raise RuntimeError("no keyring backend")

    def delete_password(self, service: str, username: str) -> None:
        raise RuntimeError("no keyring backend")


class FakeAuthServer:
    """A loopback OAuth 2.1 authorization server and a protected resource.

    The protected resource is ``/mcp``: bearer-protected, returning 401 with a
    ``WWW-Authenticate`` that points at the discovery document, so the SDK's
    ``OAuthClientProvider`` runs its full flow.
    """

    def __init__(self) -> None:
        self.register_requests: list[dict] = []
        self.token_requests: list[dict] = []
        self.authorize_requests: list[dict] = []
        self.resource_requests: list[str] = []
        self.user_agents: list[str | None] = []
        self.discovery_requests: list[str] = []
        self._httpd: http.server.ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def __enter__(self) -> FakeAuthServer:
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def _json(
                self, status: int, payload: dict, headers: dict | None = None
            ) -> None:
                body = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                for key, value in (headers or {}).items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(body)

            def _read_body(self) -> str:
                length = int(self.headers.get("content-length") or 0)
                return self.rfile.read(length).decode() if length else ""

            def _record_agent(self) -> bool:
                """Mirror TradingView's edge: a request with no User-Agent is 403."""
                outer.user_agents.append(self.headers.get("user-agent"))
                if not self.headers.get("user-agent"):
                    self._json(403, {"detail": "user agent required"})
                    return False
                return True

            def do_GET(self) -> None:  # noqa: N802 - http.server API
                parsed = urlparse(self.path)
                if not self._record_agent():
                    return
                query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
                if parsed.path.startswith("/.well-known"):
                    outer.discovery_requests.append(parsed.path)
                if parsed.path == "/.well-known/oauth-protected-resource":
                    return self._json(
                        200,
                        {
                            "authorization_servers": [outer.base_url],
                            "scopes_supported": ["mcp:read", "mcp:tools"],
                            "bearer_methods_supported": ["header"],
                        },
                    )
                if parsed.path == "/.well-known/oauth-authorization-server":
                    return self._json(
                        200,
                        {
                            "issuer": outer.base_url,
                            "authorization_endpoint": f"{outer.base_url}/authorize",
                            "token_endpoint": f"{outer.base_url}/token",
                            "registration_endpoint": f"{outer.base_url}/register",
                            "response_types_supported": ["code"],
                            "grant_types_supported": [
                                "authorization_code",
                                "refresh_token",
                            ],
                            "code_challenge_methods_supported": ["S256"],
                            "token_endpoint_auth_methods_supported": ["none"],
                        },
                    )
                if parsed.path == "/authorize":
                    outer.authorize_requests.append(query)
                    redirect = query.get("redirect_uri", "")
                    location = (
                        f"{redirect}?code={AUTH_CODE}&state={query.get('state', '')}"
                    )
                    location += f"&iss={outer.base_url}"
                    self.send_response(302)
                    self.send_header("location", location)
                    self.send_header("content-length", "0")
                    self.end_headers()
                    return
                if parsed.path == "/mcp":
                    return self._mcp()
                return self._json(404, {"error": "not_found"})

            def _mcp(self) -> None:
                auth = self.headers.get("authorization") or ""
                outer.resource_requests.append(auth)
                if auth != f"Bearer {ACCESS_TOKEN}":
                    return self._json(
                        401,
                        {"error": "unauthorized"},
                        headers={
                            "www-authenticate": (
                                "Bearer resource_metadata="
                                f'"{outer.base_url}/.well-known/oauth-protected-resource"'
                            )
                        },
                    )
                # Mirror the real endpoint: an authenticated bare GET is not a
                # valid MCP request (it wants a JSON-RPC POST), so it is a 405.
                if self.command == "GET":
                    return self._json(405, {"detail": "Method Not Allowed"})
                return self._json(200, {"ok": True})

            def do_POST(self) -> None:  # noqa: N802 - http.server API
                parsed = urlparse(self.path)
                if not self._record_agent():
                    return
                body = self._read_body()
                if parsed.path == "/mcp":
                    return self._mcp()
                if parsed.path == "/register":
                    outer.register_requests.append(json.loads(body) if body else {})
                    return self._json(
                        200,
                        {
                            "client_id": CLIENT_ID,
                            "redirect_uris": json.loads(body).get("redirect_uris", []),
                            "grant_types": ["authorization_code", "refresh_token"],
                            "response_types": ["code"],
                            "token_endpoint_auth_method": "none",
                        },
                    )
                if parsed.path == "/token":
                    form = {k: v[0] for k, v in parse_qs(body).items()}
                    outer.token_requests.append(form)
                    return self._json(
                        200,
                        {
                            "access_token": ACCESS_TOKEN,
                            "token_type": "Bearer",
                            "expires_in": 3600,
                            "refresh_token": REFRESH_TOKEN,
                            "scope": "mcp:read mcp:tools",
                        },
                    )
                return self._json(404, {"error": "not_found"})

            def log_message(self, *args: object) -> None:
                return

        self._httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        assert self._httpd is not None and self._thread is not None
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join()

    @property
    def base_url(self) -> str:
        assert self._httpd is not None
        host, port = self._httpd.server_address[:2]
        return f"http://{host}:{port}"

    @property
    def resource_url(self) -> str:
        return f"{self.base_url}/mcp"


class FakeMcpServer:
    """The SDK's ``MCPServer`` with canned tools, served over loopback HTTP."""

    def __init__(self) -> None:
        self.server = MCPServer("FakeTradingView")
        self._register_tools()
        self._uv: uvicorn.Server | None = None
        self._thread: threading.Thread | None = None
        self._port = 0

    def _register_tools(self) -> None:
        from mcp.server.mcpserver.exceptions import ToolError

        # The canned payloads mirror the real server's envelope:
        # {"data": ..., "success": true}, or {"error": ..., "success": false}.
        @self.server.tool(name="mcp-tv-search-symbols", description="Resolve a ticker")
        def search_symbols(query: str, type_filter: str | None = None) -> dict:
            return {
                "success": True,
                "data": {
                    "count": 1,
                    "symbols": [
                        {
                            "symbol": "NASDAQ:AAPL",
                            "description": "Apple Inc.",
                            "exchange": "NASDAQ",
                            "type": "stock",
                        }
                    ],
                },
            }

        @self.server.tool(name="mcp-tv-get-ohlcv", description="Historical bars")
        def get_ohlcv(symbol: str, interval: str = "1D", count: int = 300) -> dict:
            return {
                "success": True,
                "symbol": symbol,
                "currency": "USD",
                "bars": [{"t": 1, "o": 1.0, "h": 2.0, "l": 0.5, "c": 1.5, "v": 10.0}],
            }

        @self.server.tool(
            name="mcp-tv-get-technicals-rating", description="Indicator snapshot"
        )
        def get_technicals_rating(symbol: str, interval: str = "1D") -> dict:
            return {
                "success": True,
                "data": {
                    "symbol": symbol,
                    "interval": interval,
                    "price": 1.5,
                    "change": 0.01,
                    "summary": {"recommendation": "BUY"},
                },
            }

        @self.server.tool(name="mcp-tv-run-screener", description="Run the screener")
        def run_screener(
            market: str = "america", limit: int = 100, filters: dict | None = None
        ) -> dict:
            if not filters:
                return {
                    "success": False,
                    "error": "REJECTED: no filters provided. You must specify at "
                    "least one filter, filter_preset or symbolset",
                }
            return {
                "success": True,
                "data": {"rows": [{"name": "Apple", "close": 1.5}], "totalCount": 1},
            }

        @self.server.tool(name="mcp-tv-get-news", description="Latest headlines")
        def get_news(symbol: str, limit: int = 25) -> dict:
            return {
                "success": True,
                "data": {
                    "count": 1,
                    "headlines": [{"id": "n1", "title": "Hello", "published": 1}],
                },
            }

        @self.server.tool(name="mcp-tv-get-symbol-data", description="Screener columns")
        def get_symbol_data(symbol: str, columns: list[str] | None = None) -> dict:
            return {
                "success": True,
                "data": {"close": 1.5, "change": 0.01, "volume": 10},
            }

        @self.server.tool(name="explode", description="Always fails")
        def explode() -> dict:
            raise ToolError("boom")

    def __enter__(self) -> FakeMcpServer:
        app = self.server.streamable_http_app()
        self._port = _free_port()
        config = uvicorn.Config(
            app, host="127.0.0.1", port=self._port, log_level="error"
        )
        self._uv = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._uv.run, daemon=True)
        self._thread.start()
        deadline = time.monotonic() + 10
        while not self._uv.started and time.monotonic() < deadline:
            time.sleep(0.02)
        return self

    def __exit__(self, *exc: object) -> None:
        assert self._uv is not None and self._thread is not None
        self._uv.should_exit = True
        self._thread.join(timeout=10)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._port}/mcp"


class StatusServer:
    """A loopback server that answers every request with a fixed JSON-RPC error.

    The MCP transport collapses a non-2xx status into a JSON-RPC error, so the
    status is only observable through the error message — which is why the
    message mirrors what a rate-limiting gateway would send.
    """

    def __init__(self, status: int, message: str = "429 Too Many Requests") -> None:
        self.status = status
        self.message = message
        self._httpd: http.server.ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def __enter__(self) -> StatusServer:
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def _respond(self) -> None:
                body = json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": None,
                        "error": {"code": -32000, "message": outer.message},
                    }
                ).encode()
                self.send_response(outer.status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:  # noqa: N802 - http.server API
                self._respond()

            def do_POST(self) -> None:  # noqa: N802 - http.server API
                self._respond()

            def log_message(self, *args: object) -> None:
                return

        self._httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        assert self._httpd is not None and self._thread is not None
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join()

    @property
    def url(self) -> str:
        assert self._httpd is not None
        host, port = self._httpd.server_address[:2]
        return f"http://{host}:{port}/mcp"


def seed_tokens(storage, *, access_token: str = ACCESS_TOKEN, expires_in: int = 3600):
    """Put a valid-looking token pair *and* client registration into storage.

    A real login stores both; without the registration the provider cannot
    refresh, so the pair alone is not a realistic logged-in state.
    """
    import asyncio

    from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

    token = OAuthToken(
        access_token=access_token,
        token_type="Bearer",
        expires_in=expires_in,
        refresh_token=REFRESH_TOKEN,
        scope="mcp:read mcp:tools",
    )
    client = OAuthClientInformationFull(
        client_id=CLIENT_ID,
        redirect_uris=["http://127.0.0.1/callback"],
        token_endpoint_auth_method="none",
    )
    asyncio.run(storage.set_tokens(token))
    asyncio.run(storage.set_client_info(client))


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def closed_port() -> int:
    """A port with nothing listening, for the connection-failure path."""
    return _free_port()
