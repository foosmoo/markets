"""The rebalance Makefile's targets are executable logic; run them with -n.

Mirrors the Paradex check: the default is help, and every target the root
aggregator may call exists.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parents[3]
PROJECT = HERE / "src" / "quant" / "rebalance_arb"


def make_echo(target: str | None = None) -> str:
    command = ["make", "-C", str(PROJECT), "-n"]
    if target is not None:
        command.append(target)
    result = subprocess.run(
        command, cwd=HERE, capture_output=True, text=True, check=True
    )
    return result.stdout + result.stderr


def test_default_target_is_help():
    printed = make_echo()

    assert "Rebalance-arb targets" in printed
    assert "test" in printed and "coverage" in printed


def test_expected_targets_exist():
    """check=True means a missing target fails here."""
    for target in ("test", "coverage", "coverage-html", "run"):
        assert make_echo(target)


def test_run_uses_the_package():
    printed = make_echo("run")

    assert "-m quant.rebalance_arb" in printed
