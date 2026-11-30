"""``budget show``: the effective cap, where it came from, and drift hints."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path


def _write_config(state: Path, configured_at: str) -> None:
    state.mkdir(parents=True, exist_ok=True)
    (state / "budget.json").write_text(
        json.dumps(
            {
                "plan": "premium",
                "ai_addon": False,
                "daily_cap": 50,
                "configured_at": configured_at,
            }
        )
    )


def test_show_reports_the_source(run, state: Path, monkeypatch, capsys) -> None:
    assert run("https://example.invalid/mcp", "budget", "show") == 0
    assert "from default" in capsys.readouterr().out

    run("https://example.invalid/mcp", "budget", "config", "--plan", "plus")
    assert run("https://example.invalid/mcp", "budget", "show") == 0
    assert "from config" in capsys.readouterr().out

    monkeypatch.setenv("TRADINGVIEW_DAILY_LIMIT", "9")
    assert run("https://example.invalid/mcp", "budget", "show") == 0
    assert "from env" in capsys.readouterr().out

    assert run("https://example.invalid/mcp", "--daily-cap", "3", "budget", "show") == 0
    assert "from flag" in capsys.readouterr().out


def test_show_json(run, state: Path, capsys) -> None:
    run("https://example.invalid/mcp", "budget", "config", "--plan", "premium")
    capsys.readouterr()  # drop the config confirmation
    assert run("https://example.invalid/mcp", "--json", "budget", "show") == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["plan"] == "premium"
    assert payload["ai_addon"] is False
    assert payload["cap"] == 50
    assert payload["configured_at"]


def test_stale_config_is_flagged(run, state: Path, capsys) -> None:
    old = datetime.now(timezone.utc) - timedelta(days=91)
    _write_config(state, old.strftime("%Y-%m-%dT%H:%M:%SZ"))
    assert run("https://example.invalid/mcp", "budget", "show") == 0
    assert "re-run" in capsys.readouterr().err


def test_fresh_config_is_not_flagged(run, state: Path, capsys) -> None:
    run("https://example.invalid/mcp", "budget", "config", "--plan", "premium")
    assert run("https://example.invalid/mcp", "budget", "show") == 0
    assert "re-run" not in capsys.readouterr().err
