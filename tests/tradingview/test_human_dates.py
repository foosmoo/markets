"""``-H|--human``: epoch seconds rendered as UTC dates.

Exercised against the payloads captured from the live server, so the rendering
is tested with real timestamps.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tradingview import tools
from tradingview.auth import KeyringTokenStorage
from tests.tradingview.fakes import FakeKeyring, FakeMcpServer, seed_tokens

FIXTURES = json.loads(
    (Path(__file__).parent / "fixtures" / "live_payloads.json").read_text()
)


def _first_bar(interval: str | None) -> list[str]:
    out = tools.format_ohlcv(
        tools.unwrap(FIXTURES["ohlcv"]), human=True, interval=interval
    )
    return out.splitlines()[2].split()


@pytest.mark.parametrize("interval", ["1D", "1W", "M", None])
def test_daily_and_longer_intervals_print_a_date_only(interval: str | None) -> None:
    cells = _first_bar(interval)
    assert cells[0] == "2026-11-20"
    assert len(cells) == 6  # t o h l c v — no time column


@pytest.mark.parametrize("interval", ["1m", "15m", "1h", "4h"])
def test_intraday_intervals_print_the_time(interval: str) -> None:
    cells = _first_bar(interval)
    assert cells[:2] == ["2026-11-20", "14:30"]


def test_news_always_shows_the_time() -> None:
    out = tools.format_news(tools.unwrap(FIXTURES["news"]), human=True)
    assert "2026-11-30 01:48" in out


def test_without_the_flag_the_epochs_are_untouched() -> None:
    out = tools.format_ohlcv(tools.unwrap(FIXTURES["ohlcv"]))
    assert "1795185000" in out
    assert "2026-11-20" not in out


def test_the_human_flag_renders_dates(
    run, keyring: FakeKeyring, state: Path, capsys
) -> None:
    with FakeMcpServer() as server:
        seed_tokens(KeyringTokenStorage(server.url))
        assert run(server.url, "-H", "ohlcv", "NASDAQ:AAPL") == 0
    assert "1970-01-01" in capsys.readouterr().out


def test_the_human_flag_works_after_the_subcommand(
    run, keyring: FakeKeyring, state: Path, capsys
) -> None:
    with FakeMcpServer() as server:
        seed_tokens(KeyringTokenStorage(server.url))
        assert run(server.url, "ohlcv", "NASDAQ:AAPL", "--human") == 0
    assert "1970-01-01" in capsys.readouterr().out
