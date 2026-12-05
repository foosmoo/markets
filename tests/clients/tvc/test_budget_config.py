"""``budget config``: interactive and flag-driven configuration."""

from __future__ import annotations

import io
import json
from pathlib import Path


def _config(state: Path) -> dict | None:
    path = state / "budget.json"
    return json.loads(path.read_text()) if path.exists() else None


def test_config_writes_plan_and_cap(run, state: Path) -> None:
    assert (
        run("https://example.invalid/mcp", "budget", "config", "--plan", "premium") == 0
    )
    config = _config(state)
    assert config is not None
    assert config["plan"] == "premium"
    assert config["daily_cap"] == 50
    assert config["configured_at"]


def test_addon_raises_the_cap(run, state: Path) -> None:
    code = run(
        "https://example.invalid/mcp", "budget", "config", "--plan", "premium", "--ai"
    )
    assert code == 0
    config = _config(state)
    assert config is not None
    assert config["ai_addon"] is True
    assert config["daily_cap"] == 500


def test_interactive_prompts(run, state: Path, answers) -> None:
    answers("plus", "n", "25")
    assert run("https://example.invalid/mcp", "budget", "config") == 0
    config = _config(state)
    assert config is not None
    assert config["plan"] == "plus"
    assert config["daily_cap"] == 25


def test_no_tty_and_no_flags_is_an_error(run, state: Path, monkeypatch, capsys) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO())
    assert run("https://example.invalid/mcp", "budget", "config") == 1
    assert not (state / "budget.json").exists()
    assert "--plan" in capsys.readouterr().err


def test_unknown_plan_is_rejected(run, state: Path, capsys) -> None:
    assert run("https://example.invalid/mcp", "budget", "config", "--plan", "gold") == 1
    assert not (state / "budget.json").exists()
    assert "gold" in capsys.readouterr().err


def test_cap_below_one_is_rejected(run, state: Path, capsys) -> None:
    code = run(
        "https://example.invalid/mcp",
        "budget",
        "config",
        "--plan",
        "plus",
        "--daily-cap",
        "0",
    )
    assert code == 1
    assert not (state / "budget.json").exists()
    assert "at least 1" in capsys.readouterr().err


def test_corrupt_config_falls_back(run, state: Path, capsys) -> None:
    state.mkdir(parents=True, exist_ok=True)
    (state / "budget.json").write_text("{not json")
    assert run("https://example.invalid/mcp", "budget", "show") == 0
    captured = capsys.readouterr()
    assert "50" in captured.out
    assert "warning:" in captured.err
