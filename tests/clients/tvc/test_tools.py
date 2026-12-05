"""The typed read-only wrappers render the payloads a user expects."""

from __future__ import annotations

import json

import pytest

from clients.tvc.auth import KeyringTokenStorage
from tests.clients.tvc.fakes import FakeKeyring, FakeMcpServer, seed_tokens


def _authed(url: str) -> None:
    seed_tokens(KeyringTokenStorage(url))


def test_ohlcv_table_and_json(
    run, keyring: FakeKeyring, capsys: pytest.CaptureFixture[str]
) -> None:
    with FakeMcpServer() as server:
        _authed(server.url)
        assert run(server.url, "ohlcv", "NASDAQ:AAPL") == 0
        table_out = capsys.readouterr().out
        assert "1.5" in table_out, "the close value is not in the table"
        assert run(server.url, "--json", "ohlcv", "NASDAQ:AAPL") == 0
        payload = json.loads(capsys.readouterr().out)
    assert payload["bars"][0]["c"] == 1.5


def test_search_prints_symbols(
    run, keyring: FakeKeyring, capsys: pytest.CaptureFixture[str]
) -> None:
    with FakeMcpServer() as server:
        _authed(server.url)
        assert run(server.url, "search", "apple") == 0
    out = capsys.readouterr().out
    assert "NASDAQ:AAPL" in out
    assert "Apple Inc." in out


def test_technicals_prints_ratings(
    run, keyring: FakeKeyring, capsys: pytest.CaptureFixture[str]
) -> None:
    with FakeMcpServer() as server:
        _authed(server.url)
        assert run(server.url, "technicals", "NASDAQ:AAPL") == 0
    assert "recommendation: BUY" in capsys.readouterr().out


def test_screener_prints_rows(
    run, keyring: FakeKeyring, capsys: pytest.CaptureFixture[str]
) -> None:
    with FakeMcpServer() as server:
        _authed(server.url)
        assert (
            run(
                server.url,
                "screener",
                "--filters",
                '{"index": "S&P 500"}',
                "--limit",
                "5",
            )
            == 0
        )
    out = capsys.readouterr().out
    assert "total: 1" in out
    assert "Apple" in out


def test_news_prints_headlines(
    run, keyring: FakeKeyring, capsys: pytest.CaptureFixture[str]
) -> None:
    with FakeMcpServer() as server:
        _authed(server.url)
        assert run(server.url, "news", "NASDAQ:AAPL") == 0
    assert "Hello" in capsys.readouterr().out
