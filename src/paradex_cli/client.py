"""Thin wrappers around the official Paradex SDK.

Keeping construction here makes the CLI easy to test: tests can monkeypatch the
two factory functions instead of reaching the network.
"""

from __future__ import annotations

from dataclasses import asdict, is_dataclass
from typing import Any, cast

import httpx
from paradex_py import ParadexL2, ParadexSubkey
from paradex_py.account.utils import private_to_stark_key
from paradex_py.api.api_client import ParadexApiClient
from paradex_py.environment import Environment

from paradex_cli.credentials import Credential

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


class ApiResponseError(ValueError):
    """A successful HTTP response whose body was not JSON.

    ``paradex_py`` logs and returns ``None`` for such a response, which makes
    commands that expect a payload fail with an unhelpful ``AttributeError`` (or
    a schema error inside the SDK). Raising here, before the SDK parses the
    body, turns it into a normal CLI error.
    """


class _JsonGuardClient(httpx.Client):
    """An ``httpx.Client`` that refuses a successful body it cannot parse.

    Only 2xx is inspected, so a 4xx/5xx keeps the SDK's own error message. 204
    and 205 legitimately carry no body.
    """

    def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        response = super().request(method, url, **kwargs)
        if response.status_code == 201 and not response.content:
            # Paradex returns an empty 201 on subkey creation; normalizing to
            # JSON null keeps paradex_py from logging a false-positive warning.
            return httpx.Response(
                status_code=response.status_code,
                headers=response.headers,
                content=b"null",
                request=response.request,
            )
        if response.is_success and response.status_code not in (204, 205):
            try:
                response.json()
            except ValueError as exc:
                raise ApiResponseError(
                    f"the API returned a non-JSON response from {url} "
                    f"(HTTP {response.status_code})"
                ) from exc
        return response


def _http_client(timeout: float) -> httpx.Client:
    return _JsonGuardClient(timeout=timeout, follow_redirects=True)


def make_public_client(env: str, timeout: float = DEFAULT_TIMEOUT) -> ParadexApiClient:
    """Build a client for public market-data endpoints (no credentials needed)."""
    return ParadexApiClient(env=sdk_env(env), http_client=_http_client(timeout))


def make_authenticated_client(
    env: str,
    credential: Credential,
    timeout: float = DEFAULT_TIMEOUT,
) -> ParadexL2:
    """Build an L2-key client with a REST connection and no websocket machinery."""
    client_cls = ParadexSubkey if credential.is_subkey else ParadexL2
    return client_cls(
        env=sdk_env(env),
        l2_private_key=credential.l2_private_key,
        l2_address=credential.l2_address,
        ws_enabled=False,
        http_client=_http_client(timeout),
    )


def key_kind(client: Any, credential: Credential) -> str:
    """Classify the stored L2 key against the account: ``main``, ``subkey`` or ``unknown``.

    A main signer's public key resolves on ``GET /onboarding`` to the account's own
    address; a registered subkey resolves elsewhere (see ``ParadexL2``: for a
    subkey the address is the main account's, the key is not). Best-effort: a
    lookup failure yields ``unknown`` rather than blocking a write, and no key
    material is ever printed.
    """
    if credential.is_subkey or isinstance(client, ParadexSubkey):
        return "subkey"
    try:
        public_key = private_to_stark_key(int(credential.l2_private_key, 16))
        api = getattr(client, "api_client", client)
        info = api.fetch_onboarding(
            {"account_signer_type": "starknet", "public_key": hex(public_key)}
        )
        address = info.get("address") if isinstance(info, dict) else None
        if not isinstance(address, str) or not address:
            return "unknown"
        return (
            "main" if int(address, 16) == int(credential.l2_address, 16) else "subkey"
        )
    except Exception:
        return "unknown"


def jsonable(value: Any) -> Any:
    """Convert SDK dataclasses and containers into plain JSON-serialisable values."""
    if is_dataclass(value) and not isinstance(value, type):
        return asdict(value)
    if isinstance(value, dict):
        return {key: jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(item) for item in value]
    return value
