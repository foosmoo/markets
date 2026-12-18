"""Packaging and tooling: the entry points run and the wiring is declared."""

from __future__ import annotations

import subprocess
import sys
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parents[3]
PROJECT = HERE / "src" / "clients" / "tvc"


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
        [sys.executable, "-m", "clients.tvc", "--help"],
        cwd=HERE,
        capture_output=True,
        text=True,
    )
    assert module.returncode == 0
    assert "ohlcv" in module.stdout

    script = HERE / ".venv" / "bin" / "tvc"
    assert script.exists(), "the console script was not installed"
    installed = subprocess.run(
        [str(script), "--help"], cwd=HERE, capture_output=True, text=True
    )
    assert installed.returncode == 0
    assert "ohlcv" in installed.stdout


def test_root_aggregates_tvc() -> None:
    root = make_print("test", project=HERE)
    assert (
        "for project in paradex_cli clients/tvc clients/slack_bot quant/ibp "
        "quant/rebalance_arb quant/risk" in root
    )

    package = make_print("test", project=PROJECT)
    assert "pytest tests/clients/tvc" in package


def test_packaging_declared() -> None:
    data = tomllib.loads((HERE / "pyproject.toml").read_text())
    assert data["project"]["scripts"]["tvc"] == "clients.tvc.cli:main"
    assert "clients*" in data["tool"]["setuptools"]["packages"]["find"]["include"]
    assert data["tool"]["coverage"]["run"]["source"] == ["src"]
