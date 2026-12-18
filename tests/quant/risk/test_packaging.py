"""Packaging and tooling for quant.risk."""

from __future__ import annotations

import subprocess
import sys
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parents[3]
PROJECT = HERE / "src" / "quant" / "risk"


def _make_print(target: str, project: Path) -> str:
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
        [sys.executable, "-m", "quant.risk", "--help"],
        cwd=HERE,
        capture_output=True,
        text=True,
    )
    assert module.returncode == 0
    assert "--source" in module.stdout

    script = HERE / ".venv" / "bin" / "risk-metric"
    assert script.exists(), "the console script was not installed"
    installed = subprocess.run(
        [str(script), "--help"], cwd=HERE, capture_output=True, text=True
    )
    assert installed.returncode == 0
    assert "--source" in installed.stdout


def test_root_aggregates_risk() -> None:
    root = _make_print("test", HERE)
    assert (
        "for project in paradex_cli clients/tvc clients/slack_bot quant/ibp "
        "quant/rebalance_arb quant/risk" in root
    )

    package = _make_print("test", PROJECT)
    assert "pytest tests/quant/risk" in package


def test_packaging_declared() -> None:
    data = tomllib.loads((HERE / "pyproject.toml").read_text())
    assert data["project"]["scripts"]["risk-metric"] == "quant.risk.cli:main"
    assert "quant*" in data["tool"]["setuptools"]["packages"]["find"]["include"]
    assert data["tool"]["coverage"]["run"]["source"] == ["src"]
