"""Read-only live checks against Paradex testnet.

These talk to the real API using the stored testnet credential. They are
skipped unless ``MARKETS_E2E=1`` (or ``PARADEX_E2E=1``) and when no testnet
credential is stored. Nothing here signs or submits.
"""

from __future__ import annotations

import pytest

import paradex_cli.cli as cli
from paradex_cli import credentials as creds
from tests.e2e_gate import LIVE


def _has_testnet_credential() -> bool:
    try:
        creds.load_credential(creds.default_credentials_path(), "testnet")
    except Exception:
        return False
    return True


pytestmark = [
    *LIVE,
    pytest.mark.skipif(
        not _has_testnet_credential(), reason="no stored testnet credential"
    ),
]


def _run(*args: str) -> int:
    return cli.main(["--env", "testnet", *args])


def test_system_live():
    """live-2."""
    assert _run("system") == 0


def test_markets_live(capsys):
    """live-2."""
    assert _run("markets", "--market", "BTC-USD-PERP") == 0
    assert "BTC-USD-PERP" in capsys.readouterr().out


def test_options_list_live():
    """live-2."""
    assert _run("options", "list", "--underlying", "BTC", "--limit", "5") == 0


def test_account_live():
    """live-2."""
    assert _run("account") == 0


def test_deposit_check_and_plan_are_readonly_live(capsys):
    """live-3: open or a named reason is fine; nothing is signed."""
    assert _run("deposit", "check") in (0, 1)
    assert "bridge" in capsys.readouterr().out.lower()

    # A plan may legitimately be BLOCKED (e.g. too little ETH); either is fine.
    assert _run("deposit", "plan", "--amount", "1", "--asset", "eth") in (0, 1)
    assert "asset" in capsys.readouterr().out.lower()
