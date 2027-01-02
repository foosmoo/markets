"""Tests for the public recent trades command (`trades`)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from paradex import cli

ROOT = Path(__file__).resolve().parents[2]


class StubTradesApi:
    def __init__(
        self,
        pages: list[dict[str, Any]] | None = None,
        error: Exception | None = None,
    ):
        self.pages = pages or [{"results": [], "next": None}]
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def fetch_trades(self, params: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(dict(params))
        if self.error is not None:
            raise self.error
        index = min(len(self.calls) - 1, len(self.pages) - 1)
        return self.pages[index]


def test_trades_table_and_json(monkeypatch, capsys):
    """tr-1: omits start_at/end_at by default and renders table and JSON output."""
    stub = StubTradesApi(
        pages=[
            {
                "results": [
                    {
                        "created_at": 1_700_000_000_000,
                        "id": "trade-1",
                        "market": "BTC-USD-PERP",
                        "side": "BUY",
                        "price": "42500.5",
                        "size": "0.125",
                        "trade_type": "FILL",
                    }
                ],
                "next": None,
            }
        ]
    )
    monkeypatch.setattr(cli, "make_public_client", lambda env, timeout: stub)

    exit_code = cli.main(["trades", "BTC-USD-PERP"])
    assert exit_code == 0
    out = capsys.readouterr().out
    for heading in ("TIME", "ID", "MARKET", "SIDE", "PRICE", "SIZE", "TYPE"):
        assert heading in out
    assert "trade-1" in out
    assert "BTC-USD-PERP" in out
    assert "BUY" in out
    assert "42,500.50" in out
    assert "0.125" in out
    assert "FILL" in out
    assert stub.calls == [{"market": "BTC-USD-PERP", "page_size": 50}]

    exit_code = cli.main(
        [
            "--json",
            "trades",
            "BTC-USD-PERP",
            "--start",
            "1699900000000",
            "--end",
            "1700100000000",
        ]
    )
    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["results"][0]["id"] == "trade-1"
    assert stub.calls[1] == {
        "market": "BTC-USD-PERP",
        "start_at": 1_699_900_000_000,
        "end_at": 1_700_100_000_000,
        "page_size": 50,
    }


def test_trades_days_lookback(monkeypatch, capsys):
    """tr-1: computes start_at from --days and --end when --start is omitted."""
    stub = StubTradesApi(pages=[{"results": [], "next": None}])
    monkeypatch.setattr(cli, "make_public_client", lambda env, timeout: stub)

    exit_code = cli.main(
        ["trades", "BTC-USD-PERP", "--days", "2", "--end", "1700172800000"]
    )
    assert exit_code == 0
    capsys.readouterr()
    assert stub.calls == [
        {
            "market": "BTC-USD-PERP",
            "start_at": 1_700_172_800_000 - 2 * 86_400_000,
            "end_at": 1_700_172_800_000,
            "page_size": 50,
        }
    ]


def test_trades_paginates_with_limit(monkeypatch, capsys):
    """tr-1: follows cursor pagination up to --limit."""
    stub = StubTradesApi(
        pages=[
            {
                "results": [
                    {
                        "created_at": 1_700_000_000_000,
                        "id": "t1",
                        "market": "BTC-USD-PERP",
                        "side": "BUY",
                        "price": "42000",
                        "size": "0.1",
                        "trade_type": "FILL",
                    },
                    {
                        "created_at": 1_700_000_001_000,
                        "id": "t2",
                        "market": "BTC-USD-PERP",
                        "side": "SELL",
                        "price": "42001",
                        "size": "0.2",
                        "trade_type": "RPI",
                    },
                ],
                "next": "cursor-2",
            },
            {
                "results": [
                    {
                        "created_at": 1_700_000_002_000,
                        "id": "t3",
                        "market": "BTC-USD-PERP",
                        "side": "BUY",
                        "price": "42002",
                        "size": "0.3",
                        "trade_type": "LIQUIDATION",
                    },
                    {
                        "created_at": 1_700_000_003_000,
                        "id": "t4",
                        "market": "BTC-USD-PERP",
                        "side": "SELL",
                        "price": "42003",
                        "size": "0.4",
                        "trade_type": "FILL",
                    },
                ],
                "next": "cursor-3",
            },
        ]
    )
    monkeypatch.setattr(cli, "make_public_client", lambda env, timeout: stub)

    exit_code = cli.main(["--json", "trades", "BTC-USD-PERP", "--limit", "3"])
    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert [r["id"] for r in payload["results"]] == ["t1", "t2", "t3"]
    assert stub.calls[0]["page_size"] == 3
    assert stub.calls[1]["cursor"] == "cursor-2"
    assert stub.calls[1]["page_size"] == 1


@pytest.mark.parametrize(
    "argv",
    [
        [
            "trades",
            "BTC-USD-PERP",
            "--start",
            "1700100000000",
            "--end",
            "1700000000000",
        ],
        [
            "trades",
            "BTC-USD-PERP",
            "--start",
            "1700000000000",
            "--end",
            "1700000000000",
        ],
        ["trades", "BTC-USD-PERP", "--limit", "0"],
        ["trades", "BTC-USD-PERP", "--limit", "-5"],
        ["trades", "BTC-USD-PERP", "--days", "0"],
        ["trades", "BTC-USD-PERP", "--days", "-1"],
        [
            "trades",
            "BTC-USD-PERP",
            "--start",
            "1699900000000",
            "--days",
            "1",
        ],
    ],
)
def test_trades_rejects_invalid_args(monkeypatch, capsys, argv):
    """tr-2: rejects invalid range, --days, and --limit before API call."""
    stub = StubTradesApi()
    monkeypatch.setattr(cli, "make_public_client", lambda env, timeout: stub)

    exit_code = cli.main(argv)
    assert exit_code != 0
    assert stub.calls == []
    assert capsys.readouterr().err.strip()


@pytest.mark.parametrize("command", ["trades", "funding-data"])
@pytest.mark.parametrize("days", ["inf", "nan", "-inf"])
def test_nonfinite_days_rejected_before_request(monkeypatch, capsys, command, days):
    stub = StubTradesApi()
    monkeypatch.setattr(cli, "make_public_client", lambda env, timeout: stub)

    assert cli.main([command, "BTC-USD-PERP", f"--days={days}"]) == 1
    assert stub.calls == []
    assert "--days must be" in capsys.readouterr().err


def test_trades_empty_results(monkeypatch, capsys):
    """tr-3: empty results return exit code 0 cleanly."""
    stub = StubTradesApi(pages=[{"results": [], "next": None}])
    monkeypatch.setattr(cli, "make_public_client", lambda env, timeout: stub)

    exit_code = cli.main(["trades", "BTC-USD-PERP"])
    assert exit_code == 0
    assert stub.calls[0]["market"] == "BTC-USD-PERP"
    assert "No results." in capsys.readouterr().out


def test_trades_degraded_error(monkeypatch, capsys):
    """tr-3: API errors fail loudly with exit 1 and no fallback."""
    stub = StubTradesApi(error=httpx.HTTPError("502 Bad Gateway: non-JSON response"))
    monkeypatch.setattr(cli, "make_public_client", lambda env, timeout: stub)

    exit_code = cli.main(["trades", "BTC-USD-PERP"])
    assert exit_code == 1
    assert "502 Bad Gateway" in capsys.readouterr().err


def test_trades_spec_has_no_em_dashes():
    """suite-1: spec follows quasi-STE with zero em-dashes."""
    spec = (ROOT / "docs" / "specs" / "paradex" / "trades.md").read_text(
        encoding="utf-8"
    )
    assert "\u2014" not in spec
