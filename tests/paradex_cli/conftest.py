"""Shared doubles for the paradex-cli integration tests.

These drive the **real** ``paradex_py`` client through ``httpx.MockTransport``
instead of a hand-written fake client, so the tests pin the actual request
shapes (paths, params, headers, order bodies) rather than our own stubs. Nothing
here touches the network, and no production code is changed: the CLI's client
factories are monkeypatched to return real clients wired to a mock transport.

The throwaway L2 key/address below are fixed test constants; they are not the
user's credentials and never leave the process.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

import paradex_cli.cli as cli
from paradex_cli import client as pc
from paradex_cli import credentials as creds
from paradex_cli.credentials import Credential
from paradex_py import ParadexL2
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
AUTH_TOKEN = "test.jwt.token"

RAW_CONFIG: dict = {
    "starknet_fullnode_rpc_url": "http://rpc.invalid",
    "starknet_fullnode_rpc_base_url": "http://rpc.invalid",
    "starknet_chain_id": STARKNET_CHAIN_ID,
    "block_explorer_url": "http://explorer.invalid",
    "paraclear_address": "0x1111111111111111111111111111111111111111111111111111111111111111",
    "paraclear_decimals": 8,
    "paraclear_account_proxy_hash": "0x2222222222222222222222222222222222222222222222222222222222222222",
    "paraclear_account_hash": "0x3333333333333333333333333333333333333333333333333333333333333333",
    "oracle_address": "0x4444444444444444444444444444444444444444444444444444444444444444",
    "bridged_tokens": [
        {
            "name": "USD Coin",
            "symbol": "USDC",
            "decimals": 6,
            "l1_token_address": "0x5555555555555555555555555555555555555555",
            "l1_bridge_address": "0x6666666666666666666666666666666666666666",
            "l2_token_address": "0x7777777777777777777777777777777777777777777777777777777777777777",
            "l2_bridge_address": "0x8888888888888888888888888888888888888888888888888888888888888888",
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
}
SUMMARY_RAW = {
    "symbol": "BTC-USD-PERP",
    "mark_price": "50000",
    "bid": "43000",
    "ask": "48000",
    "volume_24h": "123",
    "open_interest": "10",
    "funding_rate": "0.0001",
    "price_change_24h": "0.01",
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
BALANCES_RAW = {"results": [{"token": "USDC", "size": "1000"}]}
ONBOARDING_RAW = {"address": THROWAWAY_L2_ADDRESS, "exists": True}

PUBLIC_ROUTES: dict[tuple[str, str], dict] = {
    ("GET", "markets"): {"results": [MARKET_RAW]},
    ("GET", "markets/summary"): {"results": [SUMMARY_RAW]},
    ("GET", "bbo/BTC-USD-PERP"): {
        "market": "BTC-USD-PERP",
        "bid": "43000",
        "ask": "48000",
    },
    ("GET", "orderbook/BTC-USD-PERP"): {
        "market": "BTC-USD-PERP",
        "bids": [["43000", "1"]],
        "asks": [["48000", "1"]],
    },
    ("GET", "markets/klines"): {"results": []},
    ("GET", "system/state"): {"status": "ok"},
    ("GET", "system/time"): {"server_time": 1_700_000_000_000},
    ("GET", "system/config"): RAW_CONFIG,
}

AUTH_ROUTES: dict[tuple[str, str], dict] = {
    ("GET", "account"): ACCOUNT_RAW,
    ("GET", "balance"): BALANCES_RAW,
    ("GET", "positions"): {"results": []},
    ("GET", "orders"): {"results": []},
    ("GET", "fills"): {"results": []},
    ("GET", "transfers"): {"results": []},
    ("GET", "onboarding"): ONBOARDING_RAW,
}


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
        path = _relative_path(request.url.path)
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
        if (request.method, path) in self.overrides:
            return self.overrides[(request.method, path)]
        if request.method == "POST" and path == "orders":
            return httpx.Response(200, json={"id": "ord-1", "status": "OPEN"})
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


def _relative_path(path: str) -> str:
    for prefix in ("/v1/", "/v2/"):
        if prefix in path:
            return path.split(prefix, 1)[1]
    return path.lstrip("/")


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


def make_authed_l2(fake: FakeParadex, env: str = TESTNET) -> ParadexL2:
    return ParadexL2(
        env=pc.sdk_env(env),
        l2_private_key=THROWAWAY_L2_KEY,
        l2_address=THROWAWAY_L2_ADDRESS,
        ws_enabled=False,
        config=make_system_config(),
        http_client=pc._JsonGuardClient(transport=fake.transport),
    )


@pytest.fixture
def paradex() -> FakeParadex:
    return FakeParadex()


@pytest.fixture
def sdk(
    paradex: FakeParadex, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> SimpleNamespace:
    """Wire the CLI's factories to real SDK clients over the mock transport."""

    monkeypatch.setattr(
        cli, "make_public_client", lambda env, timeout: make_public_api(paradex, env)
    )
    monkeypatch.setattr(
        cli,
        "make_authenticated_client",
        lambda env, credential, timeout: make_authed_l2(paradex, env),
    )
    path = tmp_path / "credentials.json"
    creds.save_credential(
        path, TESTNET, Credential(THROWAWAY_L2_ADDRESS, THROWAWAY_L2_KEY)
    )
    return SimpleNamespace(paradex=paradex, credentials=path)


@pytest.fixture
def run(sdk: SimpleNamespace):
    """Invoke the CLI in-process against the mocked transport."""

    def _run(*args: str, env: str = TESTNET) -> int:
        return cli.main(["--env", env, "--credentials", str(sdk.credentials), *args])

    return _run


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
        from paradex_cli.l1 import TOPIC_LOG_MESSAGE_TO_L2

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


@pytest.fixture
def l1(monkeypatch: pytest.MonkeyPatch) -> FakeL1:
    """Point the CLI's EthRpc at the JSON-RPC double."""
    from paradex_cli.l1 import EthRpc

    fake = FakeL1()
    monkeypatch.setattr(
        cli,
        "EthRpc",
        lambda url, timeout: EthRpc(
            url, timeout, http_client=httpx.Client(transport=fake.transport)
        ),
    )
    return fake


def l1_receipt(nonce: int, block: int) -> dict:
    data = "0x" + _word(0x60) + _word(nonce) + _word(200_000_000_000_000) + _word(0)
    from paradex_cli.l1 import TOPIC_LOG_MESSAGE_TO_L2

    return {
        "blockNumber": hex(block),
        "logs": [{"topics": [TOPIC_LOG_MESSAGE_TO_L2], "data": data}],
    }
