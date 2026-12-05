"""Process-level e2e: the console entries against a local fake server.

The child process is redirected by a test-only ``sitecustomize`` on
``PYTHONPATH`` (``tests/support``), so no base-URL override is added to the CLI
itself. Offline: the fake server binds loopback and records what it serves.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from paradex_cli import credentials as creds
from paradex_cli.credentials import Credential
from tests.paradex_cli.fakes import (
    THROWAWAY_L2_ADDRESS,
    THROWAWAY_L2_KEY,
    FakeServer,
)

HERE = Path(__file__).resolve()
SUPPORT = HERE.parents[1] / "support"
CONSOLE_SCRIPT = Path(sys.executable).with_name("paradex-cli")


def _store(tmp_path: Path) -> Path:
    path = tmp_path / "credentials.json"
    creds.save_credential(
        path, "testnet", Credential(THROWAWAY_L2_ADDRESS, THROWAWAY_L2_KEY)
    )
    return path


def _child_env(server: FakeServer) -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        filter(None, [str(SUPPORT), env.get("PYTHONPATH", "")])
    )
    env["PARADEX_TEST_API_URL"] = server.url
    return env


def _run(
    server: FakeServer,
    path: Path,
    *args: str,
    command: list[str] | None = None,
) -> subprocess.CompletedProcess:
    cmd = list(command or [sys.executable, "-m", "paradex_cli"])
    cmd += ["--env", "testnet", "--credentials", str(path), *args]
    return subprocess.run(
        cmd, env=_child_env(server), capture_output=True, text=True, timeout=60
    )


def test_module_entry_reaches_the_fake_server(tmp_path):
    """sub-1: `python -m paradex_cli` runs end to end against the fake."""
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
