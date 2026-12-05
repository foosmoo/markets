"""The ``usage`` subcommand."""

from __future__ import annotations

import json
import time
from pathlib import Path

from clients.tvc import budget


def _write(state: Path, calls: list[dict]) -> None:
    path = state / "usage.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"calls": calls}))


def _entry(age_days: float = 0, tool: str = "mcp-tv-get-ohlcv") -> dict:
    return {"t": time.time() - age_days * 86400, "tool": tool, "outcome": "ok"}


def test_usage_reports_today(run, state: Path, capsys) -> None:
    _write(state, [_entry(), _entry(), _entry()])
    assert run("https://example.invalid/mcp", "budget", "usage") == 0
    assert "3 of 50" in capsys.readouterr().out


def test_usage_excludes_previous_days(run, state: Path, capsys) -> None:
    _write(state, [_entry(), _entry(2)])
    assert run("https://example.invalid/mcp", "budget", "usage") == 0
    assert "1 of 50" in capsys.readouterr().out


def test_usage_without_a_ledger(run, state: Path, capsys) -> None:
    assert run("https://example.invalid/mcp", "budget", "usage") == 0
    assert "0 of 50" in capsys.readouterr().out


def test_usage_json(run, state: Path, capsys) -> None:
    _write(state, [_entry()])
    assert run("https://example.invalid/mcp", "--json", "budget", "usage") == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["used"] == 1
    assert payload["cap"] == 50
    assert payload["remaining"] == 49
    assert payload["day"] == budget.utc_day()


def test_usage_flags_its_scope(run, state: Path, capsys) -> None:
    assert run("https://example.invalid/mcp", "--json", "budget", "usage") == 0
    payload = json.loads(capsys.readouterr().out)
    assert "this package" in payload["scope"]


def test_cap_override(run, state: Path, monkeypatch, capsys) -> None:
    assert (
        run("https://example.invalid/mcp", "--daily-cap", "7", "budget", "usage") == 0
    )
    assert "0 of 7" in capsys.readouterr().out

    monkeypatch.setenv("TRADINGVIEW_DAILY_LIMIT", "12")
    assert run("https://example.invalid/mcp", "budget", "usage") == 0
    assert "0 of 12" in capsys.readouterr().out
