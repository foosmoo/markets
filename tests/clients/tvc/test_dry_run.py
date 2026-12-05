"""``--dry-run``: show what would be sent, without spending a call."""

from __future__ import annotations

import json
from pathlib import Path

from tests.clients.tvc.fakes import FakeKeyring, closed_port


def _dead_url() -> str:
    # Nothing is listening, so an actual call would fail: a clean exit proves
    # nothing was dispatched.
    return f"http://127.0.0.1:{closed_port()}/mcp"


def test_dry_run_makes_no_request(
    run, keyring: FakeKeyring, state: Path, capsys
) -> None:
    assert (
        run(_dead_url(), "--dry-run", "ohlcv", "NASDAQ:AAPL", "--interval", "1D") == 0
    )
    out = capsys.readouterr().out
    assert "mcp-tv-get-ohlcv" in out
    assert "NASDAQ:AAPL" in out
    assert not (state / "usage.json").exists()


def test_dry_run_generic_call(run, keyring: FakeKeyring, state: Path, capsys) -> None:
    code = run(
        _dead_url(),
        "--dry-run",
        "call",
        "mcp-tv-get-economic-symbols",
        "--args",
        '{"country": "US"}',
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "mcp-tv-get-economic-symbols" in out
    assert '"country"' in out
    assert not (state / "usage.json").exists()


def test_dry_run_json(run, keyring: FakeKeyring, state: Path, capsys) -> None:
    assert run(_dead_url(), "--dry-run", "--json", "ohlcv", "NASDAQ:AAPL") == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["tool"] == "mcp-tv-get-ohlcv"
    assert payload["arguments"]["symbol"] == "NASDAQ:AAPL"
    assert not (state / "usage.json").exists()


def test_dry_run_needs_no_tokens(
    run, keyring: FakeKeyring, state: Path, capsys
) -> None:
    assert run("https://example.invalid/mcp", "--dry-run", "search", "apple") == 0
    assert "mcp-tv-search-symbols" in capsys.readouterr().out
