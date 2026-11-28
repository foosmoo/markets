"""The make wrappers are executable logic, so run them, don't just read them.

`make -n` prints the command a target would run without touching the network or
the CLI. Asserting on that keeps the cheatsheet honest when a command changes.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent


def make_echo(target: str, **variables: str) -> str:
    command = ["make", "-f", "commands.mk", "-n", target]
    command.extend(f"{name}={value}" for name, value in variables.items())
    result = subprocess.run(command, cwd=HERE, capture_output=True, text=True, check=True)
    return result.stdout + result.stderr


def test_make_order_plan_echoes_the_command():
    """mk-1."""
    printed = make_echo("order-plan", MARKET="BTC-USD-PERP", SIDE="buy", SIZE="0.01")

    assert "order plan" in printed
    assert "--market BTC-USD-PERP" in printed
    assert "--side buy" in printed
    assert "--size 0.01" in printed


def test_make_order_place_passes_allow_mainnet():
    """mk-2."""
    with_flag = make_echo(
        "order-place", MARKET="BTC-USD-PERP", SIDE="buy", SIZE="0.01", ALLOW_MAINNET="1"
    )
    without = make_echo("order-place", MARKET="BTC-USD-PERP", SIDE="buy", SIZE="0.01")

    assert "--allow-mainnet" in with_flag
    assert "--allow-mainnet" not in without


def test_make_order_wrappers_all_exist():
    printed = make_echo("help-commands")

    for target in ("order-plan", "order-place", "order-show", "order-cancel", "order-cancel-all", "order-modify"):
        assert target in printed
