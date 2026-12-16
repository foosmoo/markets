"""Fixtures for the paradex-cli integration tests.

The doubles live in :mod:`tests.paradex_cli.fakes`; this module only wires them
into pytest: it monkeypatches the CLI's client factories to return real SDK
clients over the mock transport, and points ``EthRpc`` at the JSON-RPC double.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

import paradex_cli.cli as cli
from paradex_cli import credentials as creds
from paradex_cli.credentials import Credential
from paradex_cli.l1 import EthRpc
from tests.paradex_cli.fakes import (
    TESTNET,
    THROWAWAY_L2_ADDRESS,
    THROWAWAY_L2_KEY,
    FakeKeyring,
    FakeL1,
    FakeParadex,
    make_authed_l2,
    make_public_api,
)


@pytest.fixture(autouse=True)
def fake_keyring(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> FakeKeyring | None:
    """Isolate offline tests from the host OS keyring."""
    if request.node.get_closest_marker("e2e") is not None:
        return None
    ring = FakeKeyring()
    monkeypatch.setattr(creds, "keyring", ring, raising=False)
    return ring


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
        lambda env, credential, timeout: make_authed_l2(paradex, env, credential),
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


@pytest.fixture
def l1(monkeypatch: pytest.MonkeyPatch) -> FakeL1:
    """Point the CLI's EthRpc at the JSON-RPC double."""

    fake = FakeL1()
    monkeypatch.setattr(
        cli,
        "EthRpc",
        lambda url, timeout: EthRpc(
            url, timeout, http_client=httpx.Client(transport=fake.transport)
        ),
    )
    return fake
