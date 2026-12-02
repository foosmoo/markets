"""CLI behaviour: auth, output shape, exit codes, and failure surfacing."""

from __future__ import annotations

import json

import pytest

from tradingview.auth import KeyringTokenStorage
from tests.tradingview.fakes import (
    ACCESS_TOKEN,
    FakeAuthServer,
    FakeKeyring,
    FakeMcpServer,
    seed_tokens,
)


def _authed(url: str) -> None:
    seed_tokens(KeyringTokenStorage(url))


def test_data_command_without_tokens_points_at_login(
    run, keyring: FakeKeyring, capsys: pytest.CaptureFixture[str]
) -> None:
    with FakeAuthServer() as server:
        code = run(server.resource_url, "ohlcv", "NASDAQ:AAPL")
    assert code == 1
    assert "auth login" in capsys.readouterr().err


def test_auth_status_redacts_token_material(
    run, keyring: FakeKeyring, capsys: pytest.CaptureFixture[str]
) -> None:
    url = "https://mcp.tradingview.com/mcp"
    _authed(url)
    code = run(url, "auth", "status")
    out = capsys.readouterr().out
    assert code == 0
    assert "authenticated" in out
    assert ACCESS_TOKEN not in out


def test_unauthenticated_status_is_nonzero(
    run, keyring: FakeKeyring, capsys: pytest.CaptureFixture[str]
) -> None:
    code = run("https://mcp.tradingview.com/mcp", "auth", "status")
    assert code == 1
    assert "not authenticated" in capsys.readouterr().out


def test_generic_call_returns_structured_content(
    run, keyring: FakeKeyring, capsys: pytest.CaptureFixture[str]
) -> None:
    with FakeMcpServer() as server:
        _authed(server.url)
        code = run(
            server.url,
            "--json",
            "call",
            "mcp-tv-get-ohlcv",
            "--args",
            '{"symbol": "NASDAQ:AAPL"}',
        )
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["symbol"] == "NASDAQ:AAPL"


def test_tool_error_is_surfaced_nonzero(
    run, keyring: FakeKeyring, capsys: pytest.CaptureFixture[str]
) -> None:
    with FakeMcpServer() as server:
        _authed(server.url)
        code = run(server.url, "call", "explode")
    assert code == 1
    assert "boom" in capsys.readouterr().err


def test_unknown_tool_is_surfaced(
    run, keyring: FakeKeyring, capsys: pytest.CaptureFixture[str]
) -> None:
    with FakeMcpServer() as server:
        _authed(server.url)
        code = run(server.url, "call", "does_not_exist")
    assert code == 1
    assert "does_not_exist" in capsys.readouterr().err


def test_success_false_is_surfaced_nonzero(
    run, keyring: FakeKeyring, capsys: pytest.CaptureFixture[str]
) -> None:
    """The tools report failures inside a successful MCP result."""
    with FakeMcpServer() as server:
        _authed(server.url)
        code = run(server.url, "call", "mcp-tv-run-screener", "--args", "{}")
    assert code == 1
    assert "REJECTED" in capsys.readouterr().err


def test_screener_needs_a_filter_locally(
    run, keyring: FakeKeyring, capsys: pytest.CaptureFixture[str]
) -> None:
    """The server rejects a filterless screener call; catch it before spending one."""
    code = run("https://example.invalid/mcp", "screener")
    assert code == 1
    assert "--filters" in capsys.readouterr().err


def test_help_lists_subcommands(capsys: pytest.CaptureFixture[str]) -> None:
    import tradingview.cli as cli

    with pytest.raises(SystemExit) as excinfo:
        cli.main(["--help"])
    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    for name in (
        "auth",
        "tools",
        "budget",
        "call",
        "ohlcv",
        "search",
        "symbol",
        "technicals",
        "screener",
        "news",
    ):
        assert name in out
    with pytest.raises(SystemExit) as sub:
        cli.main(["ohlcv", "--help"])
    assert sub.value.code == 0


def test_json_output_is_parseable(
    run, keyring: FakeKeyring, capsys: pytest.CaptureFixture[str]
) -> None:
    with FakeMcpServer() as server:
        _authed(server.url)
        code = run(server.url, "--json", "search", "apple")
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["data"]["symbols"][0]["symbol"] == "NASDAQ:AAPL"


def test_exit_codes(run, keyring: FakeKeyring) -> None:
    with FakeMcpServer() as server:
        _authed(server.url)
        assert run(server.url, "ohlcv", "NASDAQ:AAPL") == 0
        assert run(server.url, "auth", "status") == 0
    with FakeAuthServer() as server:
        assert run(server.resource_url, "ohlcv", "NASDAQ:AAPL") == 1


def test_flags_are_accepted_after_the_subcommand(
    run, keyring: FakeKeyring, capsys: pytest.CaptureFixture[str]
) -> None:
    """Global flags work on either side of the subcommand."""
    url = "http://127.0.0.1:1/mcp"  # dead: a real call would fail
    assert run(url, "ohlcv", "NASDAQ:AAPL", "--dry-run", "--json") == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["tool"] == "mcp-tv-get-ohlcv"


def test_flags_before_the_subcommand_still_win(
    run, keyring: FakeKeyring, capsys: pytest.CaptureFixture[str]
) -> None:
    url = "http://127.0.0.1:1/mcp"
    assert run(url, "--json", "--dry-run", "search", "apple") == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["tool"] == "mcp-tv-search-symbols"


def test_auth_status_reports_an_expired_token(
    run, keyring: FakeKeyring, capsys: pytest.CaptureFixture[str]
) -> None:
    import time

    url = "https://mcp.tradingview.com/mcp"
    seed_tokens(KeyringTokenStorage(url), expires_in=1)
    keyring.set_password(
        "markets.tradingview", f"{url}:tokens_issued_at", str(time.time() - 3600)
    )
    assert run(url, "auth", "status") == 0
    out = capsys.readouterr().out
    assert "expired" in out
    assert "refresh token" in out
