"""Packaging and isolation contract tests for agents.paradex."""

from __future__ import annotations

import subprocess
import sys
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parents[3]
PROJECT = HERE / "src" / "agents" / "paradex"


def _make_print(target: str, *, project: Path) -> str:
    result = subprocess.run(
        ["make", "-C", str(project), "-n", target],
        cwd=HERE,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout + result.stderr


def test_module_and_script_entrypoints() -> None:
    """pkg-1: python -m agents.paradex and paradex-agent console script both work."""
    module = subprocess.run(
        [sys.executable, "-m", "agents.paradex", "--help"],
        cwd=HERE,
        capture_output=True,
        text=True,
    )
    assert module.returncode == 0, module.stderr
    for token in ("auth", "ask", "chat", "--plan-only", "--allow-mainnet"):
        assert token in module.stdout

    script = HERE / ".venv" / "bin" / "paradex-agent"
    assert script.exists(), "paradex-agent console script was not installed"
    installed = subprocess.run(
        [str(script), "--help"], cwd=HERE, capture_output=True, text=True
    )
    assert installed.returncode == 0, installed.stderr
    for token in ("auth", "ask", "chat", "--plan-only", "--allow-mainnet"):
        assert token in installed.stdout


def test_root_aggregates_paradex_agent_and_declares_metadata() -> None:
    """pkg-1: root Makefile, package Makefile, and pyproject.toml wire agents/paradex."""
    root = _make_print("test", project=HERE)
    assert "agents/paradex" in root

    for target, expected in (
        ("test", "pytest tests/agents/paradex"),
        ("coverage", "--cov=src/agents/paradex"),
        ("run", "-m agents.paradex --help"),
        ("e2e", "MARKETS_E2E=1"),
    ):
        assert expected in _make_print(target, project=PROJECT)

    data = tomllib.loads((HERE / "pyproject.toml").read_text(encoding="utf-8"))
    assert data["project"]["scripts"]["paradex-agent"] == "agents.paradex.cli:main"
    assert "agents*" in data["tool"]["setuptools"]["packages"]["find"]["include"]


def test_paradex_import_stays_isolated_from_agent_deps() -> None:
    """pkg-1: importing paradex never imports pydantic_ai or agents."""
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import paradex, sys; "
                "assert 'pydantic_ai' not in sys.modules; "
                "assert 'agents' not in sys.modules"
            ),
        ],
        cwd=HERE,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
