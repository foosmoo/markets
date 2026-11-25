"""Thin wrappers around the official Paradex SDK.

Keeping construction here makes the CLI easy to test: tests can monkeypatch the
two factory functions instead of reaching the network.
"""

from __future__ import annotations

from dataclasses import asdict, is_dataclass
from typing import Any, cast

import httpx
from paradex_py import ParadexL2
from paradex_py.api.api_client import ParadexApiClient
from paradex_py.environment import Environment

from paradex_credentials import Credential

DEFAULT_TIMEOUT: float = 30.0


def sdk_env(env: str) -> Environment:
    """Translate this tool's environment name into the SDK's literal.

    The SDK accepts only ``prod``/``testnet``/``nightly``, and Paradex's own
    hostnames say ``prod``, but the L1 side is Ethereum, which says mainnet. The
    tool settles on ``mainnet`` and this function is the only place the SDK's
    vocabulary appears.
    """
    if env == "mainnet":
        return "prod"
    return cast(Environment, env)


def _http_client(timeout: float) -> httpx.Client:
    return httpx.Client(timeout=timeout, follow_redirects=True)


def make_public_client(env: str, timeout: float = DEFAULT_TIMEOUT) -> ParadexApiClient:
    """Build a client for public market-data endpoints (no credentials needed)."""
    return ParadexApiClient(env=sdk_env(env), http_client=_http_client(timeout))


def make_authenticated_client(
    env: str,
    credential: Credential,
    timeout: float = DEFAULT_TIMEOUT,
) -> ParadexL2:
    """Build an L2-key client with a REST connection and no websocket machinery."""
    return ParadexL2(
        env=sdk_env(env),
        l2_private_key=credential.l2_private_key,
        l2_address=credential.l2_address,
        ws_enabled=False,
        http_client=_http_client(timeout),
    )


def jsonable(value: Any) -> Any:
    """Convert SDK dataclasses and containers into plain JSON-serialisable values."""
    if is_dataclass(value) and not isinstance(value, type):
        return asdict(value)
    if isinstance(value, dict):
        return {key: jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(item) for item in value]
    return value
