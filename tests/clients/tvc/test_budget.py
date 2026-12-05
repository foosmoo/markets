"""The call ledger: what gets recorded, what does not, and the warnings."""

from __future__ import annotations

import json
import time
from pathlib import Path

from clients.tvc import budget
from clients.tvc.auth import KeyringTokenStorage
from tests.clients.tvc.fakes import (
    ACCESS_TOKEN,
    FakeAuthServer,
    FakeKeyring,
    FakeMcpServer,
    closed_port,
    seed_tokens,
)


def _authed(url: str) -> None:
    seed_tokens(KeyringTokenStorage(url))


def _tools(state: Path) -> list[str]:
    path = state / "usage.json"
    if not path.exists():
        return []
    return [call["tool"] for call in json.loads(path.read_text())["calls"]]


def test_successful_call_is_recorded(run, keyring: FakeKeyring, state: Path) -> None:
    with FakeMcpServer() as server:
        _authed(server.url)
        assert run(server.url, "ohlcv", "NASDAQ:AAPL") == 0
    assert _tools(state) == ["mcp-tv-get-ohlcv"]


def test_rejected_call_is_recorded(run, keyring: FakeKeyring, state: Path) -> None:
    """A server-side rejection still spent a request."""
    with FakeMcpServer() as server:
        _authed(server.url)
        assert run(server.url, "call", "mcp-tv-run-screener", "--args", "{}") == 1
    assert _tools(state) == ["mcp-tv-run-screener"]


def test_failure_after_dispatch_is_recorded(
    run, keyring: FakeKeyring, state: Path
) -> None:
    url = f"http://127.0.0.1:{closed_port()}/mcp"
    _authed(url)
    assert run(url, "ohlcv", "NASDAQ:AAPL") == 1
    assert _tools(state) == ["mcp-tv-get-ohlcv"]


def test_call_without_tokens_is_not_recorded(
    run, keyring: FakeKeyring, state: Path
) -> None:
    with FakeAuthServer() as server:
        assert run(server.resource_url, "ohlcv", "NASDAQ:AAPL") == 1
    assert not (state / "usage.json").exists()


def test_unwritable_state_dir_does_not_break_the_call(
    run,
    keyring: FakeKeyring,
    monkeypatch,
    tmp_path: Path,
    capsys,
) -> None:
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("x")
    monkeypatch.setenv("TRADINGVIEW_STATE_DIR", str(blocker / "state"))
    with FakeMcpServer() as server:
        _authed(server.url)
        assert run(server.url, "ohlcv", "NASDAQ:AAPL") == 0
    assert capsys.readouterr().err.count("warning:") == 1


def test_old_entries_are_trimmed(state: Path) -> None:
    path = budget.ledger_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    stale = time.time() - 30 * 86400
    path.write_text(
        json.dumps({"calls": [{"t": stale, "tool": "gone", "outcome": "ok"}]})
    )
    budget.record("mcp-tv-get-ohlcv", "ok")
    assert _tools(state) == ["mcp-tv-get-ohlcv"]


def test_ledger_holds_no_secrets(run, keyring: FakeKeyring, state: Path) -> None:
    with FakeMcpServer() as server:
        _authed(server.url)
        assert run(server.url, "ohlcv", "NASDAQ:AAPL") == 0
    assert ACCESS_TOKEN not in (state / "usage.json").read_text()


def test_a_direct_call_is_recorded(keyring: FakeKeyring, state: Path) -> None:
    """Any caller is counted, not just the CLI — the gated e2e called the client
    directly and its calls were invisible to `budget usage`."""
    import asyncio

    from clients.tvc.client import call_tool

    with FakeMcpServer() as server:
        _authed(server.url)
        result = asyncio.run(
            call_tool(server.url, "mcp-tv-get-ohlcv", {"symbol": "NASDAQ:AAPL"})
        )
        assert not result.is_error
    assert _tools(state) == ["mcp-tv-get-ohlcv"]


def test_a_cli_call_is_recorded_exactly_once(
    run, keyring: FakeKeyring, state: Path
) -> None:
    with FakeMcpServer() as server:
        _authed(server.url)
        assert run(server.url, "ohlcv", "NASDAQ:AAPL") == 0
    assert _tools(state) == ["mcp-tv-get-ohlcv"]


def test_warns_once_at_eighty_percent(state: Path, capsys) -> None:
    for _ in range(7):
        budget.record("mcp-tv-get-ohlcv", "ok")
    budget.note_call("mcp-tv-get-ohlcv", "ok", limit=10)
    err = capsys.readouterr().err
    assert err.count("warning:") == 1
    assert "8 of 10" in err


def test_warns_at_the_cap(state: Path, capsys) -> None:
    for _ in range(9):
        budget.record("mcp-tv-get-ohlcv", "ok")
    budget.note_call("mcp-tv-get-ohlcv", "ok", limit=10)
    err = capsys.readouterr().err.lower()
    assert "cap" in err
    assert "10" in err


def test_warning_does_not_change_the_outcome(
    run, keyring: FakeKeyring, state: Path, capsys
) -> None:
    with FakeMcpServer() as server:
        _authed(server.url)
        for _ in range(9):
            budget.record("mcp-tv-get-ohlcv", "ok")
        assert run(server.url, "--daily-cap", "10", "ohlcv", "NASDAQ:AAPL") == 0
    assert "warning:" in capsys.readouterr().err
