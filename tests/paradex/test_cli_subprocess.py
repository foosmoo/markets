"""Process-level e2e: the console entries against a local fake server.

The child process is redirected by a test-only ``sitecustomize`` on
``PYTHONPATH`` (``tests/support``), so no base-URL override is added to the CLI
itself. Offline: the fake server binds loopback and records what it serves.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from paradex import credentials as creds
from paradex.credentials import Credential
from tests.paradex.fakes import (
    THROWAWAY_L2_ADDRESS,
    THROWAWAY_L2_KEY,
    FakeServer,
)

HERE = Path(__file__).resolve()
SUPPORT = HERE.parents[1] / "support"
CONSOLE_SCRIPT = Path(sys.executable).with_name("paradex")


class _FileKeyring:
    """File-backed test keyring matching tests/support/sitecustomize.py."""

    def __init__(self, store_path: Path) -> None:
        self._path = store_path

    def get_keyring(self) -> _FileKeyring:
        return self

    def _load(self) -> dict[str, str]:
        if not self._path.exists():
            return {}
        return json.loads(self._path.read_text(encoding="utf-8"))

    def get_password(self, service: str, username: str) -> str | None:
        return self._load().get(f"{service}\0{username}")

    def set_password(self, service: str, username: str, password: str) -> None:
        data = self._load()
        data[f"{service}\0{username}"] = password
        self._path.write_text(json.dumps(data), encoding="utf-8")

    def delete_password(self, service: str, username: str) -> None:
        data = self._load()
        key = f"{service}\0{username}"
        if key not in data:
            raise KeyError(username)
        del data[key]
        self._path.write_text(json.dumps(data), encoding="utf-8")


def _store(tmp_path: Path) -> Path:
    path = tmp_path / "credentials.json"
    keyring_path = tmp_path / "keyring.json"
    previous = creds.keyring
    creds.keyring = _FileKeyring(keyring_path)
    try:
        creds.save_credential(
            path, "testnet", Credential(THROWAWAY_L2_ADDRESS, THROWAWAY_L2_KEY)
        )
    finally:
        creds.keyring = previous
    assert "l2_private_key" not in path.read_text(encoding="utf-8")
    return path


def _child_env(server: FakeServer, path: Path) -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        filter(None, [str(SUPPORT), env.get("PYTHONPATH", "")])
    )
    env["PARADEX_TEST_API_URL"] = server.url
    env["PARADEX_TEST_KEYRING_FILE"] = str(path.with_name("keyring.json"))
    return env


def _run(
    server: FakeServer,
    path: Path,
    *args: str,
    command: list[str] | None = None,
) -> subprocess.CompletedProcess:
    cmd = list(command or [sys.executable, "-m", "paradex"])
    cmd += ["--env", "testnet", "--credentials", str(path), *args]
    return subprocess.run(
        cmd, env=_child_env(server, path), capture_output=True, text=True, timeout=60
    )


def test_module_entry_reaches_the_fake_server(tmp_path):
    """sub-1: `python -m paradex` runs end to end against the fake."""
    with FakeServer() as server:
        result = _run(server, _store(tmp_path), "markets")

    assert result.returncode == 0, result.stderr
    assert "BTC-USD-PERP" in result.stdout
    assert ("GET", "markets") in server.requests


def test_authenticated_command_performs_the_handshake(tmp_path):
    """sub-2: the child authenticates and reads an account."""
    with FakeServer() as server:
        result = _run(server, _store(tmp_path), "account")

    assert result.returncode == 0, result.stderr
    assert any(path.startswith("auth/") for _, path in server.requests)
    assert ("GET", "account") in server.requests


def test_order_plan_runs_without_submitting(tmp_path):
    """sub-3: a write-shaped command previews and posts no order."""
    with FakeServer() as server:
        result = _run(
            server,
            _store(tmp_path),
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.001",
            "--price",
            "50000",
        )

    assert result.returncode == 0, result.stderr
    assert "plan only" in result.stdout
    assert ("POST", "orders") not in server.requests


def test_console_script_entry_point(tmp_path):
    """sub-4: the installed console script works the same way."""
    if not CONSOLE_SCRIPT.exists():
        pytest.skip("console script not installed")

    with FakeServer() as server:
        result = _run(
            server, _store(tmp_path), "markets", command=[str(CONSOLE_SCRIPT)]
        )

    assert result.returncode == 0, result.stderr
    assert "BTC-USD-PERP" in result.stdout


def test_api_error_is_surfaced(tmp_path):
    """sub-5: a 5xx in the child fails non-zero with the error surfaced."""
    overrides = {
        ("GET", "markets"): (
            500,
            {"error": "BOOM", "message": "server exploded", "data": None},
        )
    }
    with FakeServer(overrides=overrides) as server:
        result = _run(server, _store(tmp_path), "markets")

    assert result.returncode != 0
    assert "error" in result.stderr.lower()


def test_help_uses_paradex_and_legacy_name_is_absent():
    """pkg-1 and pkg-2: help exposes paradex only; old script/import are gone."""
    for cmd in (
        [str(CONSOLE_SCRIPT), "--help"],
        [sys.executable, "-m", "paradex", "--help"],
    ):
        res = subprocess.run(cmd, capture_output=True, text=True, check=True)
        assert "usage: paradex" in res.stdout
        assert "paradex-cli" not in res.stdout

    stale_script = Path(sys.executable).with_name("paradex-cli")
    assert not stale_script.exists(), "stale paradex-cli console script remains in venv"

    old_import = subprocess.run(
        [sys.executable, "-c", "import paradex_cli"],
        capture_output=True,
        text=True,
    )
    assert old_import.returncode != 0
    assert "ModuleNotFoundError" in old_import.stderr


def test_subprocess_subkey_create_scrubs_main_and_clear_verbs(tmp_path):
    """cli-1: console script scrubs main by default and supports auth clear signer and env."""
    if not CONSOLE_SCRIPT.exists():
        pytest.skip("console script not installed")

    creds_path = _store(tmp_path)
    overrides = {("POST", "account/keys/subkeys"): (201, {})}
    with FakeServer(overrides=overrides) as server:
        created_res = _run(
            server,
            creds_path,
            "--json",
            "auth",
            "subkey",
            "create",
            "--name",
            "sub-proc",
            command=[str(CONSOLE_SCRIPT)],
        )
        assert created_res.returncode == 0, created_res.stderr
        created = json.loads(created_res.stdout)
        assert created["active"] is True
        assert created["main_key_scrubbed"] is True

        clear_signer_res = _run(
            server,
            creds_path,
            "--json",
            "auth",
            "clear",
            "signer",
            command=[str(CONSOLE_SCRIPT)],
        )
        assert clear_signer_res.returncode == 0, clear_signer_res.stderr
        assert json.loads(clear_signer_res.stdout)["cleared"] is False

        clear_env_res = _run(
            server,
            creds_path,
            "--json",
            "auth",
            "clear",
            "env",
            command=[str(CONSOLE_SCRIPT)],
        )
        assert clear_env_res.returncode == 0, clear_env_res.stderr
        assert json.loads(clear_env_res.stdout)["cleared"] is True
        assert not creds_path.exists()


def test_subprocess_fund_plan_and_submit_over_fake_server(tmp_path):
    """cli-1: console script executes withdraw plan, submit, and mainnet guard over FakeServer."""
    if not CONSOLE_SCRIPT.exists():
        pytest.skip("console script not installed")

    creds_path = _store(tmp_path)
    l1 = "0x0f2598f9ba9a44a5782ca23b6b15a2535c9cb218"
    with FakeServer() as server:
        plan_res = _run(
            server,
            creds_path,
            "--json",
            "withdraw",
            "plan",
            "--l1-address",
            l1,
            "--amount",
            "10",
            command=[str(CONSOLE_SCRIPT)],
        )
        assert plan_res.returncode == 0, plan_res.stderr
        plan = json.loads(plan_res.stdout)
        assert plan["blocked"] is None
        assert plan["submitted"] is False
        assert server.starknet_rpc.invoke_requests == []

        submit_res = _run(
            server,
            creds_path,
            "--json",
            "withdraw",
            "submit",
            "--l1-address",
            l1,
            "--amount",
            "10",
            command=[str(CONSOLE_SCRIPT)],
        )
        assert submit_res.returncode == 0, submit_res.stderr
        submitted = json.loads(submit_res.stdout)
        assert submitted["submitted"] is True
        assert submitted["tx_hash"] == "0xabc123"
        assert len(server.starknet_rpc.invoke_requests) == 1

        guard_res = subprocess.run(
            [
                str(CONSOLE_SCRIPT),
                "--env",
                "mainnet",
                "--credentials",
                str(creds_path),
                "withdraw",
                "submit",
                "--l1-address",
                l1,
                "--amount",
                "10",
            ],
            env=_child_env(server, creds_path),
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert guard_res.returncode == 1
        assert "allow-mainnet" in guard_res.stderr

        sweep_plan_res = _run(
            server,
            creds_path,
            "--json",
            "paraclear-deposit",
            "plan",
            "--all",
            command=[str(CONSOLE_SCRIPT)],
        )
        assert sweep_plan_res.returncode == 0, sweep_plan_res.stderr
        sweep_plan = json.loads(sweep_plan_res.stdout)
        assert sweep_plan["amount"] == "1000"
        assert sweep_plan["submitted"] is False
