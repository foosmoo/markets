"""Packaging and tooling: the entry points run and the wiring is declared."""

from __future__ import annotations

import subprocess
import sys
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parents[2]
PROJECT = HERE / "src" / "tradingview"


def make_print(target: str, *, project: Path) -> str:
    result = subprocess.run(
        ["make", "-C", str(project), "-n", target],
        cwd=HERE,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout + result.stderr


def test_module_and_script_entrypoints() -> None:
    module = subprocess.run(
        [sys.executable, "-m", "tradingview", "--help"],
        cwd=HERE,
        capture_output=True,
        text=True,
    )
    assert module.returncode == 0
    assert "ohlcv" in module.stdout

    script = HERE / ".venv" / "bin" / "tradingview"
    assert script.exists(), "the console script was not installed"
    installed = subprocess.run(
        [str(script), "--help"], cwd=HERE, capture_output=True, text=True
    )
    assert installed.returncode == 0
    assert "ohlcv" in installed.stdout


def test_root_aggregates_tradingview() -> None:
    root = make_print("test", project=HERE)
    assert "for project in paradex_cli rebalance_arb ibp tradingview" in root

    package = make_print("test", project=PROJECT)
    assert "pytest tests/tradingview" in package


def test_packaging_declared() -> None:
    data = tomllib.loads((HERE / "pyproject.toml").read_text())
    assert data["project"]["scripts"]["tradingview"] == "tradingview.cli:main"
    assert "tradingview*" in data["tool"]["setuptools"]["packages"]["find"]["include"]
    assert data["tool"]["coverage"]["run"]["source"] == ["src"]
