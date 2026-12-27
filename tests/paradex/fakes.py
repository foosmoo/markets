"""Test doubles for paradex, shared by the in-process and subprocess tests.

The in-process integration tests drive the **real** ``paradex_py`` client through
an ``httpx.MockTransport`` built from :class:`FakeParadex`. The subprocess tests
start :class:`FakeServer` (the same routes over stdlib ``http.server``) on
loopback and point a child process at it with a test-only ``sitecustomize``.

The throwaway L2 key/address are fixed test constants; they are not the user's
credentials and never leave the process.
"""

from __future__ import annotations

import base64
import gzip
import http.server
import json
import threading
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

import httpx
from keyring.backends import fail as _fail_backend
from starknet_py.hash.selector import get_selector_from_name

from paradex import client as pc
from paradex.credentials import Credential
from paradex_py import ParadexL2, ParadexSubkey
from paradex_py.account.utils import private_to_stark_key
from paradex_py.api.api_client import ParadexApiClient
from paradex_py.api.models import BridgedToken, SystemConfig

# A fixed, valid Starknet felt (63 hex digits, below the field prime) and a
# throwaway private key. Real signing, no real account.
THROWAWAY_L2_KEY = "0x1234"
THROWAWAY_L2_ADDRESS = (
    "0x0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcde"
)
STARKNET_CHAIN_ID = "PRIVATE_SN_POTC_SEPOLIA"

TESTNET = "testnet"


class FakeKeyring:
    """In-memory stand-in for the ``keyring`` module; never touches the OS backend."""

    def __init__(self) -> None:
        self.store: dict[tuple[str, str], str] = {}
        self.get_calls: list[tuple[str, str]] = []
        self.set_calls: list[tuple[str, str]] = []
        self.delete_calls: list[tuple[str, str]] = []

    def get_keyring(self) -> FakeKeyring:
        return self

    def get_password(self, service: str, username: str) -> str | None:
        self.get_calls.append((service, username))
        return self.store.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self.set_calls.append((service, username))
        self.store[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        self.delete_calls.append((service, username))
        if (service, username) not in self.store:
            raise KeyError(username)
        del self.store[(service, username)]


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


AUTH_TOKEN = "test.jwt.token"

RAW_CONFIG: dict = {
    "starknet_fullnode_rpc_url": "http://rpc.invalid",
    "starknet_fullnode_rpc_base_url": "http://rpc.invalid",
    "starknet_chain_id": STARKNET_CHAIN_ID,
    "block_explorer_url": "http://explorer.invalid",
    "paraclear_address": "0x0111111111111111111111111111111111111111111111111111111111111111",
    "paraclear_decimals": 8,
    "paraclear_account_proxy_hash": "0x0222222222222222222222222222222222222222222222222222222222222222",
    "paraclear_account_hash": "0x0333333333333333333333333333333333333333333333333333333333333333",
    "oracle_address": "0x0444444444444444444444444444444444444444444444444444444444444444",
    "bridged_tokens": [
        {
            "name": "USD Coin",
            "symbol": "USDC",
            "decimals": 6,
            "l1_token_address": "0x5555555555555555555555555555555555555555",
            "l1_bridge_address": "0x6666666666666666666666666666666666666666",
            "l2_token_address": "0x0777777777777777777777777777777777777777777777777777777777777777",
            "l2_bridge_address": "0x0688888888888888888888888888888888888888888888888888888888888888",
        }
    ],
    "l1_core_contract_address": "0x9999999999999999999999999999999999999999",
    "l1_operator_address": "0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "l1_chain_id": "11155111",
    "liquidation_fee": "0.1",
}

MARKET_RAW = {
    "symbol": "BTC-USD-PERP",
    "asset_kind": "PERP",
    "base_currency": "BTC",
    "quote_currency": "USD",
    "settlement_currency": "USDC",
    "market_kind": "cross",
    "trading_mode": "STANDARD",
    "order_size_increment": "0.001",
    "price_tick_size": "0.1",
    "min_notional": "10",
    "max_order_size": "100",
    "delta1_cross_margin_params": {
        "imf_base": "0.02",
        "imf_shift": "0",
        "imf_factor": "0",
        "mmf_factor": "0.5",
    },
    "fee_config": {
        "interactive_fee": {
            "maker_fee": {"fee": "0"},
            "taker_fee": {"fee": "0"},
        },
        "api_fee": {
            "maker_fee": {"fee": "0"},
            "taker_fee": {"fee": "0.0002"},
        },
        "rpi_fee": {
            "maker_fee": {"fee": "0"},
            "taker_fee": {"fee": "0.0002"},
        },
    },
}
SUMMARY_RAW = {
    "symbol": "BTC-USD-PERP",
    "mark_price": "50000",
    "underlying_price": "50000",
    "risk_free_rate": "0",
    "bid": "43000",
    "ask": "48000",
    "volume_24h": "123",
    "open_interest": "10",
    "funding_rate": "0.0001",
    "price_change_24h": "0.01",
}
PM_CONFIG_RAW = {
    "results": [
        {
            "base_asset": "BTC",
            "hedged_margin_factor": 0.01,
            "unhedged_margin_factor": 0.02,
            "mmf_factor": 0.5,
            "funding_provision_hour": 8,
            "vol_shock_params": {
                "dte_floor_days": 1.0,
                "vega_power_short_dte": 0.3,
                "vega_power_long_dte": 0.15,
                "min_vol_shock_up": 0.2,
            },
            "scenarios": [
                {"spot_shock": -0.15, "vol_shock": 0.25, "weight": 1.0},
                {"spot_shock": -0.15, "vol_shock": -0.25, "weight": 1.0},
                {"spot_shock": 0.15, "vol_shock": 0.25, "weight": 1.0},
                {"spot_shock": 0.15, "vol_shock": -0.25, "weight": 1.0},
            ],
        }
    ]
}
ACCOUNT_RAW = {
    "account": THROWAWAY_L2_ADDRESS,
    "initial_margin_requirement": "0",
    "maintenance_margin_requirement": "0",
    "account_value": "1000",
    "total_collateral": "1000",
    "free_collateral": "900",
    "margin_cushion": "0",
    "settlement_asset": "USDC",
    "updated_at": 0,
    "status": "ACTIVE",
    "seq_no": 1,
}
ACCOUNT_MARGIN_RAW = {
    "account": THROWAWAY_L2_ADDRESS,
    "margin_methodology": "cross_margin",
    "configs": [
        {
            "market": "BTC-USD-PERP",
            "leverage": 50,
            "margin_type": "CROSS",
            "isolated_margin_leverage": 10,
        }
    ],
}
ACCOUNT_INFO_RAW = {
    "results": [
        {
            "account": THROWAWAY_L2_ADDRESS,
            "kind": "main",
            "isolated_market": "",
            "fees": {
                "maker_rate": "0",
                "taker_rate": "0.0002",
                "dated_option_maker_rate": "-0.0001",
                "dated_option_taker_rate": "0.0003",
                "perp_option_maker_rate": "0.0001",
                "perp_option_taker_rate": "0.000175",
                "spot_maker_rate": "0",
                "spot_taker_rate": "0.0002",
            },
        }
    ]
}
BALANCES_RAW = {"results": [{"token": "USDC", "size": "1000"}]}
ONBOARDING_RAW = {"address": THROWAWAY_L2_ADDRESS, "exists": True}

PUBLIC_ROUTES: dict[tuple[str, str], dict] = {
    ("GET", "markets"): {"results": [MARKET_RAW]},
    ("GET", "markets/summary"): {"results": [SUMMARY_RAW]},
    ("GET", "system/portfolio-margin-config"): PM_CONFIG_RAW,
    ("GET", "bbo/BTC-USD-PERP"): {
        "market": "BTC-USD-PERP",
        "bid": "43000",
        "ask": "48000",
    },
    ("GET", "bbo/BTC-USD-PERP/interactive"): {
        "market": "BTC-USD-PERP",
        "bid": "43000",
        "ask": "48000",
    },
    ("GET", "orderbook/BTC-USD-PERP"): {
        "market": "BTC-USD-PERP",
        "bids": [["43000", "1"]],
        "asks": [["48000", "1"]],
    },
    ("GET", "orderbook/BTC-USD-PERP/interactive"): {
        "market": "BTC-USD-PERP",
        "bids": [["43000", "1"]],
        "asks": [["48000", "1"]],
        "best_bid_api": ["43000", "1"],
        "best_ask_api": ["48000", "1"],
    },
    ("GET", "markets/klines"): {"results": []},
    ("GET", "system/state"): {"status": "ok"},
    ("GET", "system/time"): {"server_time": 1_700_000_000_000},
    ("GET", "system/config"): RAW_CONFIG,
}

AUTH_ROUTES: dict[tuple[str, str], dict] = {
    ("GET", "account"): ACCOUNT_RAW,
    ("GET", "account/margin"): ACCOUNT_MARGIN_RAW,
    ("GET", "account/info"): ACCOUNT_INFO_RAW,
    ("GET", "balance"): BALANCES_RAW,
    ("GET", "positions"): {"results": []},
    ("GET", "orders"): {"results": []},
    ("GET", "orders-history"): {"results": []},
    ("GET", "fills"): {"results": []},
    ("GET", "funding/payments"): {"results": []},
    ("GET", "transfers"): {"results": []},
    ("GET", "onboarding"): ONBOARDING_RAW,
    ("GET", "account/keys/subkeys"): {"results": []},
}


def relative_path(path: str) -> str:
    for prefix in ("/v1/", "/v2/"):
        if prefix in path:
            return path.split(prefix, 1)[1]
    return path.lstrip("/")


def resolve(method: str, path: str) -> tuple[int, dict] | None:
    """The canned response for a request, or None when there is no route."""
    if path.startswith("auth/"):
        return 200, {"jwt_token": AUTH_TOKEN}
    if method == "POST" and path == "orders":
        return 200, {"id": "ord-1", "status": "OPEN"}
    payload = {**PUBLIC_ROUTES, **AUTH_ROUTES}.get((method, path))
    if payload is None:
        return None
    return 200, payload


@dataclass
class Recorded:
    method: str
    path: str
    params: dict
    headers: dict
    json: dict | None

    @property
    def bearer(self) -> str | None:
        value = self.headers.get("authorization")
        return value.removeprefix("Bearer ") if value else None


@dataclass
class FakeParadex:
    """Records requests and serves canned Paradex REST responses."""

    routes: dict[tuple[str, str], dict] = field(default_factory=dict)
    overrides: dict[tuple[str, str], httpx.Response] = field(default_factory=dict)
    requests: list[Recorded] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.routes = {**PUBLIC_ROUTES, **AUTH_ROUTES, **self.routes}

    def handle(self, request: httpx.Request) -> httpx.Response:
        body = request.content.decode() if request.content else None
        path = relative_path(request.url.path)
        self.requests.append(
            Recorded(
                method=request.method,
                path=path,
                params=dict(request.url.params),
                headers={k.lower(): v for k, v in request.headers.items()},
                json=json.loads(body) if body else None,
            )
        )
        if path.startswith("auth/"):
            return httpx.Response(200, json={"jwt_token": AUTH_TOKEN})
        override = self.overrides.get((request.method, path))
        if isinstance(override, Exception):
            raise override  # e.g. a timeout, to drive a transport failure
        if override is not None:
            return override
        if request.method == "POST" and path == "orders":
            return httpx.Response(201, json={"id": "ord-1", "status": "OPEN"})
        if (request.method, path) not in self.routes and path.startswith("orders/"):
            tail = path.removeprefix("orders/")
            body_json = json.loads(body) if body else {}
            if tail.startswith("by_client_id/"):
                cid = tail.removeprefix("by_client_id/")
                if request.method == "GET":
                    return httpx.Response(
                        200,
                        json={
                            "id": "ord-1",
                            "client_id": cid,
                            "market": "BTC-USD-PERP",
                            "side": "BUY",
                            "type": "LIMIT",
                            "size": "0.01",
                            "remaining_size": "0.01",
                            "price": "50000",
                            "status": "OPEN",
                            "instruction": "GTC",
                        },
                    )
                if request.method == "DELETE":
                    return httpx.Response(204, content=b"")
            elif "/" not in tail:
                if request.method == "GET":
                    return httpx.Response(
                        200,
                        json={
                            "id": tail,
                            "client_id": "c-open",
                            "market": "BTC-USD-PERP",
                            "side": "BUY",
                            "type": "LIMIT",
                            "size": "0.01",
                            "remaining_size": "0.01",
                            "price": "50000",
                            "status": "OPEN",
                            "instruction": "POST_ONLY",
                            "flags": ["REDUCE_ONLY"],
                        },
                    )
                if request.method == "PUT":
                    return httpx.Response(
                        200,
                        json={
                            "id": tail,
                            "status": "OPEN",
                            "market": body_json.get("market", "BTC-USD-PERP"),
                            "side": body_json.get("side", "BUY"),
                            "type": body_json.get("type", "LIMIT"),
                            "size": body_json.get("size", "0.01"),
                            "price": body_json.get("price", "50000"),
                            "instruction": body_json.get("instruction", "GTC"),
                        },
                    )
                if request.method == "DELETE":
                    return httpx.Response(204, content=b"")
        if (
            request.method == "POST"
            and path == "account/keys/subkeys"
            and ("POST", path) not in self.routes
        ):
            return httpx.Response(201, content=b"")
        if (request.method, path) not in self.routes and path.startswith(
            "account/keys/subkeys/"
        ):
            tail = path.removeprefix("account/keys/subkeys/")
            body_json = json.loads(body) if body else {}
            if request.method == "PUT" and tail.endswith("/allowed-cidrs"):
                pk = tail.removesuffix("/allowed-cidrs")
                return httpx.Response(
                    200,
                    json={
                        "id": 1,
                        "public_key": pk,
                        "name": "subkey",
                        "state": "active",
                        "allowed_cidrs": body_json.get("allowed_cidrs") or [],
                    },
                )
            if request.method == "GET" and "/" not in tail:
                return httpx.Response(
                    200,
                    json={
                        "id": 1,
                        "public_key": tail,
                        "name": "subkey",
                        "state": "active",
                        "allowed_cidrs": [],
                        "created_at": 1_700_000_000_000_000_000,
                    },
                )
            if request.method == "PUT" and "/" not in tail:
                return httpx.Response(
                    200,
                    json={
                        "id": 1,
                        "public_key": tail,
                        "name": body_json.get("name", "subkey"),
                        "state": "active",
                        "allowed_cidrs": [],
                    },
                )
            if request.method == "DELETE" and "/" not in tail:
                return httpx.Response(200, json={"public_key": tail})
        payload = self.routes.get((request.method, path))
        if payload is None:
            return httpx.Response(
                404,
                json={
                    "error": "NOT_FOUND",
                    "message": f"no route for {request.method} {path}",
                    "data": None,
                },
            )
        return httpx.Response(200, json=payload)

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def requests_for(self, method: str, path: str) -> list[Recorded]:
        return [r for r in self.requests if r.method == method and r.path == path]

    def paths(self) -> list[str]:
        return [r.path for r in self.requests]


class FakeServer:
    """``FakeParadex``'s routes over a loopback HTTP server, for subprocesses and RPC."""

    def __init__(
        self,
        overrides: dict[tuple[str, str], tuple[int, dict]] | None = None,
        starknet_rpc: FakeStarknetRpc | None = None,
    ) -> None:
        self.requests: list[tuple[str, str]] = []
        self.overrides = overrides or {}
        self.starknet_rpc = starknet_rpc or FakeStarknetRpc()
        self._httpd: http.server.ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def __enter__(self) -> FakeServer:
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def _send_json(self, status: int, payload: Any) -> None:
                body = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _send_raw(self, status: int, content_type: str, body: bytes) -> None:
                self.send_response(status)
                self.send_header("content-type", content_type)
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _read_body(self) -> bytes:
                length = int(self.headers.get("Content-Length") or "0")
                return self.rfile.read(length) if length > 0 else b""

            def _respond(self, method: str) -> None:
                path = relative_path(urlparse(self.path).path)
                outer.requests.append((method, path))
                if method == "POST" and (path == "rpc" or path.startswith("rpc/")):
                    raw_body = self._read_body()
                    rpc_payload = json.loads(raw_body.decode()) if raw_body else {}
                    hdrs = {k.lower(): v for k, v in self.headers.items()}
                    status, resp = outer.starknet_rpc.handle(rpc_payload, hdrs)
                    if isinstance(resp, bytes):
                        self._send_raw(status, "text/html", resp)
                    else:
                        self._send_json(status, resp)
                    return

                canned = outer.overrides.get((method, path))
                if canned is None and method == "GET" and path == "system/config":
                    cfg = dict(RAW_CONFIG)
                    cfg["starknet_fullnode_rpc_url"] = f"{outer.url}/rpc"
                    cfg["starknet_fullnode_rpc_base_url"] = outer.url
                    canned = (200, cfg)
                if canned is None:
                    canned = resolve(method, path)
                status, payload = (
                    canned
                    if canned
                    else (
                        404,
                        {
                            "error": "NOT_FOUND",
                            "message": f"no route for {method} {path}",
                            "data": None,
                        },
                    )
                )
                if isinstance(payload, bytes):
                    self._send_raw(status, "text/html", payload)
                else:
                    self._send_json(status, payload)

            def do_GET(self) -> None:  # noqa: N802 - http.server API
                self._respond("GET")

            def do_POST(self) -> None:  # noqa: N802 - http.server API
                self._respond("POST")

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
        return f"http://{host}:{port}"


def make_system_config() -> SystemConfig:
    token = BridgedToken(**RAW_CONFIG["bridged_tokens"][0])
    fields = {k: v for k, v in RAW_CONFIG.items() if k != "bridged_tokens"}
    return SystemConfig(bridged_tokens=[token], **fields)


def make_public_api(fake: FakeParadex, env: str = TESTNET) -> ParadexApiClient:
    return ParadexApiClient(
        env=pc.sdk_env(env),
        http_client=pc._JsonGuardClient(transport=fake.transport),
        retry_strategy=None,
    )


def make_authed_l2(
    fake: FakeParadex, env: str = TESTNET, credential: Credential | None = None
) -> ParadexL2:
    client_cls = (
        ParadexSubkey if credential is not None and credential.is_subkey else ParadexL2
    )
    auth_mode = (
        getattr(credential, "auth_mode", "interactive") if credential else "interactive"
    )
    auth_params_fn = getattr(pc, "auth_params_for_mode", None)
    build_fn = getattr(pc, "_build_l2_client", None)
    if callable(auth_params_fn) and callable(build_fn):
        return build_fn(
            client_cls,
            env=pc.sdk_env(env),
            l2_private_key=(
                credential.l2_private_key
                if credential is not None
                else THROWAWAY_L2_KEY
            ),
            l2_address=(
                credential.l2_address
                if credential is not None
                else THROWAWAY_L2_ADDRESS
            ),
            http_client=pc._JsonGuardClient(transport=fake.transport),
            auth_params=auth_params_fn(auth_mode),
            config=make_system_config(),
        )
    return client_cls(
        env=pc.sdk_env(env),
        l2_private_key=(
            credential.l2_private_key if credential is not None else THROWAWAY_L2_KEY
        ),
        l2_address=(
            credential.l2_address if credential is not None else THROWAWAY_L2_ADDRESS
        ),
        ws_enabled=False,
        config=make_system_config(),
        http_client=pc._JsonGuardClient(transport=fake.transport),
    )


# --- L1 (Ethereum JSON-RPC) double ------------------------------------------

L1_ADDRESS = "0x0f2598f9ba9a44a5782ca23b6b15a2535c9cb218"
L1_CHAIN_ID = 0xAA36A7  # Sepolia


class FakeL1:
    """Serves the JSON-RPC calls the deposit planner and status make."""

    def __init__(
        self,
        head: int = 1000,
        eth_balance_wei: int = 10**19,
        token_balance: int = 1_000_000_000,
        allowance: int = 1_000_000_000,
        receipts: dict | None = None,
    ) -> None:
        self.head = head
        self.eth_balance_wei = eth_balance_wei
        self.token_balance = token_balance
        self.allowance = allowance
        self.receipts = receipts or {}
        self.calls: list[tuple[str, list]] = []
        from paradex.l1 import TOPIC_LOG_MESSAGE_TO_L2

        self._topic = TOPIC_LOG_MESSAGE_TO_L2

    def _call_result(self, data: str) -> str:
        selector = data[:10]
        if selector == "0x70a08231":
            return hex(self.token_balance)
        if selector == "0xdd62ed3e":
            return hex(self.allowance)
        if selector == "0x313ce567":
            return hex(6)
        if selector == "0x95d89b41":
            return _abi_string("USDC")
        return "0x" + "0" * 64

    def handle(self, request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        method = payload["method"]
        params = payload.get("params") or []
        self.calls.append((method, params))
        result: object
        if method == "eth_chainId":
            result = hex(L1_CHAIN_ID)
        elif method == "eth_blockNumber":
            result = hex(self.head)
        elif method == "eth_getBalance":
            result = hex(self.eth_balance_wei)
        elif method == "eth_getCode":
            result = "0x6000"
        elif method == "eth_estimateGas":
            result = "0x186a0"
        elif method == "eth_gasPrice":
            result = hex(20 * 10**9)
        elif method == "eth_maxPriorityFeePerGas":
            result = hex(1 * 10**9)
        elif method == "eth_getBlockByNumber":
            result = {"number": hex(self.head), "baseFeePerGas": hex(10 * 10**9)}
        elif method == "eth_call":
            result = self._call_result(params[0]["data"])
        elif method == "eth_getLogs":
            result = []
        elif method == "eth_getTransactionReceipt":
            result = self.receipts.get(params[0])
        else:
            result = None
        return httpx.Response(
            200, json={"jsonrpc": "2.0", "id": payload.get("id"), "result": result}
        )

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)


def _abi_string(value: str) -> str:
    raw = value.encode()
    padded = raw + b"\x00" * ((32 - len(raw) % 32) % 32)
    return "0x" + _word(32) + _word(len(raw)) + padded.hex()


def _word(value: int) -> str:
    return f"{value:064x}"


def l1_receipt(nonce: int, block: int) -> dict:
    data = "0x" + _word(0x60) + _word(nonce) + _word(200_000_000_000_000) + _word(0)
    from paradex.l1 import TOPIC_LOG_MESSAGE_TO_L2

    return {
        "blockNumber": hex(block),
        "logs": [{"topics": [TOPIC_LOG_MESSAGE_TO_L2], "data": data}],
    }


# --- Starknet JSON-RPC double ----------------------------------------------

_EMPTY_ENTRYPOINTS = {"CONSTRUCTOR": [], "EXTERNAL": [], "L1_HANDLER": []}
_EMPTY_CAIRO0_PROGRAM = base64.b64encode(gzip.compress(b"{}")).decode()


def _sierra_class(abi: list[dict[str, Any]]) -> dict[str, Any]:
    non_funcs = [item for item in abi if item.get("type") != "function"]
    funcs = [item for item in abi if item.get("type") == "function"]
    v2_abi = list(non_funcs)
    if funcs:
        v2_abi.append({"type": "interface", "name": "IFake", "items": funcs})
        v2_abi.append({"type": "impl", "name": "FakeImpl", "interface_name": "IFake"})
    return {
        "sierra_program": ["0x1"],
        "contract_class_version": "0.1.0",
        "entry_points_by_type": _EMPTY_ENTRYPOINTS,
        "abi": json.dumps(v2_abi),
    }


def _deprecated_class(abi: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "program": _EMPTY_CAIRO0_PROGRAM,
        "entry_points_by_type": _EMPTY_ENTRYPOINTS,
        "abi": abi,
    }


_U256_STRUCT = {
    "type": "struct",
    "name": "core::integer::u256",
    "members": [
        {"name": "low", "type": "core::integer::u128"},
        {"name": "high", "type": "core::integer::u128"},
    ],
}
_ETH_ADDR_STRUCT = {
    "type": "struct",
    "name": "core::starknet::eth_address::EthAddress",
    "members": [{"name": "address", "type": "core::felt252"}],
}
_ARGENT_VERSION_STRUCT = {
    "type": "struct",
    "name": "argent::account::Version",
    "members": [
        {"name": "major", "type": "core::integer::u8"},
        {"name": "minor", "type": "core::integer::u8"},
        {"name": "patch", "type": "core::integer::u8"},
    ],
}
_SIGNER_TYPE_ENUM = {
    "type": "enum",
    "name": "argent::signer::signer_signature::SignerType",
    "variants": [
        {"name": "Starknet", "type": "()"},
        {"name": "Secp256k1", "type": "()"},
        {"name": "Secp256r1", "type": "()"},
        {"name": "Eip191", "type": "()"},
        {"name": "Webauthn", "type": "()"},
    ],
}

_CAIRO1_MULTIOWNER_ABI = [
    _ARGENT_VERSION_STRUCT,
    _SIGNER_TYPE_ENUM,
    {
        "type": "function",
        "name": "get_version",
        "inputs": [],
        "outputs": [{"type": "argent::account::Version"}],
        "state_mutability": "view",
    },
    {
        "type": "function",
        "name": "get_owner_type",
        "inputs": [],
        "outputs": [{"type": "argent::signer::signer_signature::SignerType"}],
        "state_mutability": "view",
    },
    {
        "type": "function",
        "name": "get_owner",
        "inputs": [],
        "outputs": [{"type": "core::felt252"}],
        "state_mutability": "view",
    },
    {
        "type": "function",
        "name": "get_guardian",
        "inputs": [],
        "outputs": [{"type": "core::felt252"}],
        "state_mutability": "view",
    },
    {
        "type": "function",
        "name": "get_guardians_guids",
        "inputs": [],
        "outputs": [{"type": "core::array::Array::<core::felt252>"}],
        "state_mutability": "view",
    },
    {
        "type": "function",
        "name": "change_guardians",
        "inputs": [
            {
                "name": "guardian_guids_to_remove",
                "type": "core::array::Array::<core::felt252>",
            },
        ],
        "outputs": [],
        "state_mutability": "external",
    },
    {
        "type": "function",
        "name": "__execute__",
        "inputs": [],
        "outputs": [],
        "state_mutability": "external",
    },
]

_CAIRO1_SINGLE_ABI = [
    _ARGENT_VERSION_STRUCT,
    _SIGNER_TYPE_ENUM,
    {
        "type": "function",
        "name": "get_version",
        "inputs": [],
        "outputs": [{"type": "argent::account::Version"}],
        "state_mutability": "view",
    },
    {
        "type": "function",
        "name": "get_owner_type",
        "inputs": [],
        "outputs": [{"type": "argent::signer::signer_signature::SignerType"}],
        "state_mutability": "view",
    },
    {
        "type": "function",
        "name": "get_owner",
        "inputs": [],
        "outputs": [{"type": "core::felt252"}],
        "state_mutability": "view",
    },
    {
        "type": "function",
        "name": "get_guardian",
        "inputs": [],
        "outputs": [{"type": "core::felt252"}],
        "state_mutability": "view",
    },
    {
        "type": "function",
        "name": "get_guardian_backup",
        "inputs": [],
        "outputs": [{"type": "core::felt252"}],
        "state_mutability": "view",
    },
    {
        "type": "function",
        "name": "__execute__",
        "inputs": [],
        "outputs": [],
        "state_mutability": "external",
    },
]

_CAIRO0_ACCOUNT_ABI = [
    {
        "type": "function",
        "name": "getSigner",
        "stateMutability": "view",
        "inputs": [],
        "outputs": [{"name": "signer", "type": "felt"}],
    },
    {
        "type": "function",
        "name": "getGuardian",
        "stateMutability": "view",
        "inputs": [],
        "outputs": [{"name": "guardian", "type": "felt"}],
    },
    {
        "type": "function",
        "name": "getGuardianBackup",
        "stateMutability": "view",
        "inputs": [],
        "outputs": [{"name": "guardianBackup", "type": "felt"}],
    },
    {"type": "function", "name": "__execute__", "inputs": [], "outputs": []},
]

_CAIRO0_PROXY_ABI = [
    {
        "type": "function",
        "name": "implementation",
        "stateMutability": "view",
        "inputs": [],
        "outputs": [{"name": "implementation", "type": "felt"}],
    },
]

_UNSUPPORTED_ABI = [
    {
        "type": "function",
        "name": "unrelated_entry",
        "inputs": [],
        "outputs": [],
        "state_mutability": "view",
    }
]

_PARACLEAR_ABI = [
    {
        "type": "function",
        "name": "get_token_asset_balance",
        "inputs": [
            {
                "name": "account",
                "type": "core::starknet::contract_address::ContractAddress",
            },
            {
                "name": "token_address",
                "type": "core::starknet::contract_address::ContractAddress",
            },
        ],
        "outputs": [{"type": "core::felt252"}],
        "state_mutability": "view",
    },
    {
        "type": "function",
        "name": "withdraw",
        "inputs": [
            {
                "name": "token_address",
                "type": "core::starknet::contract_address::ContractAddress",
            },
            {"name": "amount", "type": "core::felt252"},
        ],
        "outputs": [],
        "state_mutability": "external",
    },
    {
        "type": "function",
        "name": "transfer",
        "inputs": [
            {
                "name": "recipient",
                "type": "core::starknet::contract_address::ContractAddress",
            },
            {
                "name": "token_address",
                "type": "core::starknet::contract_address::ContractAddress",
            },
            {"name": "amount", "type": "core::felt252"},
        ],
        "outputs": [],
        "state_mutability": "external",
    },
    {
        "type": "function",
        "name": "deposit",
        "inputs": [
            {
                "name": "token_address",
                "type": "core::starknet::contract_address::ContractAddress",
            },
            {"name": "amount", "type": "core::felt252"},
        ],
        "outputs": [],
        "state_mutability": "external",
    },
]

_USDC_CAIRO1_ABI = [
    _U256_STRUCT,
    {
        "type": "function",
        "name": "balance_of",
        "inputs": [
            {
                "name": "account",
                "type": "core::starknet::contract_address::ContractAddress",
            }
        ],
        "outputs": [{"type": "core::integer::u256"}],
        "state_mutability": "view",
    },
    {
        "type": "function",
        "name": "increase_allowance",
        "inputs": [
            {
                "name": "spender",
                "type": "core::starknet::contract_address::ContractAddress",
            },
            {"name": "added_value", "type": "core::integer::u256"},
        ],
        "outputs": [],
        "state_mutability": "external",
    },
]

_USDC_CAIRO0_ABI = [
    {
        "type": "struct",
        "name": "Uint256",
        "size": 2,
        "members": [
            {"name": "low", "offset": 0, "type": "felt"},
            {"name": "high", "offset": 1, "type": "felt"},
        ],
    },
    {
        "type": "function",
        "name": "balanceOf",
        "stateMutability": "view",
        "inputs": [{"name": "account", "type": "felt"}],
        "outputs": [{"name": "balance", "type": "Uint256"}],
    },
    {
        "type": "function",
        "name": "increaseAllowance",
        "inputs": [
            {"name": "spender", "type": "felt"},
            {"name": "addedValue", "type": "Uint256"},
        ],
        "outputs": [],
    },
]

_BRIDGE_ABI = [
    _U256_STRUCT,
    _ETH_ADDR_STRUCT,
    {
        "type": "function",
        "name": "get_version",
        "inputs": [],
        "outputs": [{"type": "core::felt252"}],
        "state_mutability": "view",
    },
    {
        "type": "function",
        "name": "initiate_token_withdraw",
        "inputs": [
            {"name": "l1_token", "type": "core::starknet::eth_address::EthAddress"},
            {
                "name": "l1_recipient",
                "type": "core::starknet::eth_address::EthAddress",
            },
            {"name": "amount", "type": "core::integer::u256"},
        ],
        "outputs": [],
        "state_mutability": "external",
    },
    {
        "type": "function",
        "name": "initiate_withdraw",
        "inputs": [
            {
                "name": "l1_recipient",
                "type": "core::starknet::eth_address::EthAddress",
            },
            {"name": "amount", "type": "core::integer::u256"},
        ],
        "outputs": [],
        "state_mutability": "external",
    },
]


@dataclass
class FakeStarknetRpc:
    """In-memory Starknet JSON-RPC double supporting Cairo 0, Cairo 1, and fund calls."""

    account_address: str = THROWAWAY_L2_ADDRESS
    paraclear_address: str = RAW_CONFIG["paraclear_address"]
    usdc_address: str = RAW_CONFIG["bridged_tokens"][0]["l2_token_address"]
    bridge_address: str = RAW_CONFIG["bridged_tokens"][0]["l2_bridge_address"]
    account_family: str = "cairo1_multiowner"
    account_use_proxy: bool = False
    owner_type_variant: int = 0
    owner_pubkey: int = field(
        default_factory=lambda: private_to_stark_key(int(THROWAWAY_L2_KEY, 16))
    )
    guardian: int = 0
    guardian_backup: int = 0
    guardian_guids: list[int] = field(default_factory=list)
    paraclear_balance: int = 1000 * 10**8
    wallet_usdc_balance: int = 1000 * 10**6
    bridge_version: int = 2
    usdc_cairo0: bool = False
    proxy_method_not_allowed: bool = True
    nonce: int = 1
    tx_hash: str = "0xabc123"
    status_queue: list[dict[str, Any]] = field(default_factory=list)
    overrides: dict[str, Any] = field(default_factory=dict)
    calls: list[dict[str, Any]] = field(default_factory=list)
    contract_calls: list[tuple[int, int, list[int]]] = field(default_factory=list)
    estimate_fee_requests: list[dict[str, Any]] = field(default_factory=list)
    invoke_requests: list[dict[str, Any]] = field(default_factory=list)
    fee_estimate: dict[str, str] = field(
        default_factory=lambda: {
            "l1_gas_consumed": hex(1000),
            "l1_gas_price": hex(1_500_000_000),
            "l2_gas_consumed": hex(15_000_000),
            "l2_gas_price": hex(37_500),
            "l1_data_gas_consumed": hex(672),
            "l1_data_gas_price": hex(150_000),
            "overall_fee": hex(2_062_600_800_000),
            "unit": "FRI",
        }
    )

    def _class_for_address(self, addr: int) -> dict[str, Any]:
        if addr == int(self.paraclear_address, 16):
            return _sierra_class(_PARACLEAR_ABI)
        if addr == int(self.usdc_address, 16):
            return (
                _deprecated_class(_USDC_CAIRO0_ABI)
                if self.usdc_cairo0
                else _sierra_class(_USDC_CAIRO1_ABI)
            )
        if addr == int(self.bridge_address, 16):
            return _sierra_class(_BRIDGE_ABI)
        if addr == int(self.account_address, 16):
            if self.account_family == "cairo0":
                if self.account_use_proxy:
                    return _deprecated_class(_CAIRO0_PROXY_ABI)
                return _deprecated_class(_CAIRO0_ACCOUNT_ABI)
            if self.account_family == "cairo1":
                return _sierra_class(_CAIRO1_SINGLE_ABI)
            if self.account_family == "unsupported":
                return _sierra_class(_UNSUPPORTED_ABI)
            return _sierra_class(_CAIRO1_MULTIOWNER_ABI)
        return _sierra_class(_UNSUPPORTED_ABI)

    def _class_hash_for_address(self, addr: int) -> int:
        if addr == int(self.paraclear_address, 16):
            return 0xBEEF01
        if addr == int(self.usdc_address, 16):
            return 0xBEEF02
        if addr == int(self.bridge_address, 16):
            return 0xBEEF03
        if addr == int(self.account_address, 16):
            if self.account_family == "cairo0" and self.account_use_proxy:
                return 0xCAFE01
            return 0xBEEF04
        return 0xBEEF99

    def _call_contract(
        self, addr: int, selector: int, calldata: list[int]
    ) -> list[str] | None:
        self.contract_calls.append((addr, selector, calldata))
        sel = get_selector_from_name
        if addr == int(self.account_address, 16):
            if selector == sel("implementation"):
                if self.account_family == "cairo0" and self.account_use_proxy:
                    return [hex(0xCAFE02)]
                return None
            if selector == sel("get_version"):
                minor = 5 if self.account_family == "cairo1_multiowner" else 4
                return ["0x0", hex(minor), "0x0"]
            if selector == sel("get_owner_type"):
                return [hex(self.owner_type_variant)]
            if selector in (sel("get_owner"), sel("getSigner")):
                return [hex(self.owner_pubkey)]
            if selector in (sel("get_guardian"), sel("getGuardian")):
                return [hex(self.guardian)]
            if selector in (sel("get_guardian_backup"), sel("getGuardianBackup")):
                return [hex(self.guardian_backup)]
            if selector == sel("get_guardians_guids"):
                return [
                    hex(len(self.guardian_guids)),
                    *[hex(g) for g in self.guardian_guids],
                ]
        if addr == int(self.paraclear_address, 16):
            if selector == sel("get_token_asset_balance"):
                return [hex(self.paraclear_balance)]
        if addr == int(self.usdc_address, 16):
            if selector in (sel("balance_of"), sel("balanceOf")):
                low = self.wallet_usdc_balance & ((1 << 128) - 1)
                high = self.wallet_usdc_balance >> 128
                return [hex(low), hex(high)]
        if addr == int(self.bridge_address, 16):
            if selector == sel("get_version"):
                return [hex(self.bridge_version)]
        return None

    def handle(
        self, payload: dict[str, Any], headers: dict[str, str] | None = None
    ) -> tuple[int, dict[str, Any] | bytes]:
        method = str(payload.get("method", ""))
        params = payload.get("params")
        req_id = payload.get("id", 0)
        hdrs = dict(headers or {})
        self.calls.append({"method": method, "params": params, "headers": hdrs})

        if method in self.overrides:
            override = self.overrides[method]
            if callable(override):
                return override(payload, hdrs)
            if isinstance(override, tuple):
                return override
            return 200, {"jsonrpc": "2.0", "id": req_id, "error": override}

        if method == "starknet_specVersion":
            return 200, {"jsonrpc": "2.0", "id": req_id, "result": "0.8.1"}
        if method == "starknet_getStorageAt":
            if self.proxy_method_not_allowed:
                return 200, {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32000, "message": "method not allowed"},
                }
            return 200, {"jsonrpc": "2.0", "id": req_id, "result": "0x0"}
        if method == "starknet_getClassHashAt":
            addr = int(params["contract_address"], 16)
            return 200, {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": hex(self._class_hash_for_address(addr)),
            }
        if method == "starknet_getClass":
            cls_hash = int(params["class_hash"], 16)
            if cls_hash == 0xCAFE02:
                return 200, {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": _deprecated_class(_CAIRO0_ACCOUNT_ABI),
                }
            if cls_hash == 0xCAFE01:
                return 200, {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": _deprecated_class(_CAIRO0_PROXY_ABI),
                }
            for candidate_hex in (
                self.paraclear_address,
                self.usdc_address,
                self.bridge_address,
                self.account_address,
            ):
                candidate = int(candidate_hex, 16)
                if self._class_hash_for_address(candidate) == cls_hash:
                    return 200, {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": self._class_for_address(candidate),
                    }
            return 200, {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": 28, "message": "Class hash not found"},
            }
        if method == "starknet_getClassAt":
            addr = int(params["contract_address"], 16)
            return 200, {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": self._class_for_address(addr),
            }
        if method == "starknet_call":
            req = params["request"]
            addr = int(req["contract_address"], 16)
            selector = int(req["entry_point_selector"], 16)
            calldata = [int(x, 16) for x in req.get("calldata") or []]
            if (
                addr == int(self.account_address, 16)
                and selector == get_selector_from_name("implementation")
                and not (self.account_family == "cairo0" and self.account_use_proxy)
                and self.proxy_method_not_allowed
            ):
                return 200, {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32000, "message": "method not allowed"},
                }
            res = self._call_contract(addr, selector, calldata)
            if res is None:
                return 200, {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {
                        "code": 40,
                        "message": f"Entry point {hex(selector)} not found in contract",
                    },
                }
            return 200, {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": res,
            }
        if method == "starknet_getNonce":
            return 200, {"jsonrpc": "2.0", "id": req_id, "result": hex(self.nonce)}
        if method == "starknet_estimateFee":
            self.estimate_fee_requests.append(params)
            return 200, {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": [dict(self.fee_estimate)],
            }
        if method == "starknet_addInvokeTransaction":
            self.invoke_requests.append(params)
            return 200, {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"transaction_hash": self.tx_hash},
            }
        if method == "starknet_getTransactionStatus":
            if self.status_queue:
                nxt = self.status_queue.pop(0)
                if "error" in nxt:
                    return 200, {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": nxt["error"],
                    }
                return 200, {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": nxt["result"],
                }
            return 200, {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "finality_status": "ACCEPTED_ON_L2",
                    "execution_status": "SUCCEEDED",
                },
            }
        return 200, {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }
