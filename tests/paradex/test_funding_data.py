"""Tests for the public historical funding rate command (`funding-data`)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from paradex import cli

ROOT = Path(__file__).resolve().parents[2]


class StubFundingApi:
    def __init__(
        self, pages: list[dict[str, Any]] | None = None, error: Exception | None = None
    ):
        self.pages = pages or [{"results": [], "next": None}]
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def fetch_funding_data(
        self, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        self.calls.append(dict(params or {}))
        if self.error is not None:
            raise self.error
        index = min(len(self.calls) - 1, len(self.pages) - 1)
        return self.pages[index]


def test_funding_data_table_and_json(monkeypatch, capsys):
    """fd-1: renders table columns and raw JSON for FundingDataResult rows."""
    stub = StubFundingApi(
        pages=[
            {
                "results": [
                    {
                        "created_at": 1_700_000_000_000,
                        "market": "BTC-USD-PERP",
                        "funding_rate": "0.000125",
                        "funding_rate_8h": "0.0001",
                        "funding_premium": "0.00005",
                        "funding_index": "12.3456",
                        "funding_period_hours": 8.0,
                    }
                ],
                "next": None,
            }
        ]
    )
    monkeypatch.setattr(cli, "make_public_client", lambda env, timeout: stub)

    exit_code = cli.main(
        [
            "funding-data",
            "BTC-USD-PERP",
            "--start",
            "1699900000000",
            "--end",
            "1700100000000",
        ]
    )
    assert exit_code == 0
    out = capsys.readouterr().out
    for heading in (
        "TIME",
        "MARKET",
        "RATE",
        "RATE 8H",
        "PREMIUM",
        "INDEX",
        "PERIOD (H)",
    ):
        assert heading in out
    assert "BTC-USD-PERP" in out
    assert "0.0125%" in out
    assert "12.3456" in out
    assert stub.calls == [
        {
            "market": "BTC-USD-PERP",
            "start_at": 1_699_900_000_000,
            "end_at": 1_700_100_000_000,
            "page_size": 50,
        }
    ]

    exit_code = cli.main(
        [
            "--json",
            "funding-data",
            "BTC-USD-PERP",
            "--start",
            "1699900000000",
            "--end",
            "1700100000000",
        ]
    )
    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["results"][0]["market"] == "BTC-USD-PERP"
    assert payload["results"][0]["funding_rate"] == "0.000125"


def test_funding_data_paginates_with_limit(monkeypatch, capsys):
    """fd-1: follows cursor pagination up to --limit."""
    stub = StubFundingApi(
        pages=[
            {
                "results": [
                    {
                        "created_at": 1_700_000_000_000,
                        "market": "BTC-USD-PERP",
                        "funding_rate": "0.0001",
                        "funding_rate_8h": "0.0001",
                        "funding_premium": "0.00001",
                        "funding_index": "1.0",
                        "funding_period_hours": 8.0,
                    },
                    {
                        "created_at": 1_700_003_600_000,
                        "market": "BTC-USD-PERP",
                        "funding_rate": "0.0002",
                        "funding_rate_8h": "0.0002",
                        "funding_premium": "0.00002",
                        "funding_index": "1.1",
                        "funding_period_hours": 8.0,
                    },
                ],
                "next": "cursor-2",
            },
            {
                "results": [
                    {
                        "created_at": 1_700_007_200_000,
                        "market": "BTC-USD-PERP",
                        "funding_rate": "0.0003",
                        "funding_rate_8h": "0.0003",
                        "funding_premium": "0.00003",
                        "funding_index": "1.2",
                        "funding_period_hours": 8.0,
                    },
                    {
                        "created_at": 1_700_010_800_000,
                        "market": "BTC-USD-PERP",
                        "funding_rate": "0.0004",
                        "funding_rate_8h": "0.0004",
                        "funding_premium": "0.00004",
                        "funding_index": "1.3",
                        "funding_period_hours": 8.0,
                    },
                ],
                "next": "cursor-3",
            },
        ]
    )
    monkeypatch.setattr(cli, "make_public_client", lambda env, timeout: stub)

    exit_code = cli.main(["--json", "funding-data", "BTC-USD-PERP", "--limit", "3"])
    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert len(payload["results"]) == 3
    assert [r["funding_rate"] for r in payload["results"]] == [
        "0.0001",
        "0.0002",
        "0.0003",
    ]
    assert stub.calls[0]["page_size"] == 3
    assert stub.calls[1]["cursor"] == "cursor-2"
    assert stub.calls[1]["page_size"] == 1


@pytest.mark.parametrize(
    "argv",
    [
        [
            "funding-data",
            "BTC-USD-PERP",
            "--start",
            "1700100000000",
            "--end",
            "1700000000000",
        ],
        [
            "funding-data",
            "BTC-USD-PERP",
            "--start",
            "1700000000000",
            "--end",
            "1700000000000",
        ],
        ["funding-data", "BTC-USD-PERP", "--limit", "0"],
        ["funding-data", "BTC-USD-PERP", "--limit", "-5"],
        ["funding-data", "BTC-USD-PERP", "--days", "0"],
    ],
)
def test_funding_data_rejects_invalid_range_and_limit(monkeypatch, capsys, argv):
    """fd-2: rejects --start >= --end and non-positive --limit before API call."""
    stub = StubFundingApi()
    monkeypatch.setattr(cli, "make_public_client", lambda env, timeout: stub)

    exit_code = cli.main(argv)
    assert exit_code != 0
    assert stub.calls == []
    assert capsys.readouterr().err.strip()


def test_funding_data_empty_results(monkeypatch, capsys):
    """fd-3: empty results return exit code 0 cleanly."""
    stub = StubFundingApi(pages=[{"results": [], "next": None}])
    monkeypatch.setattr(cli, "make_public_client", lambda env, timeout: stub)

    exit_code = cli.main(["funding-data", "BTC-USD-PERP"])
    assert exit_code == 0
    assert stub.calls[0]["market"] == "BTC-USD-PERP"
    assert "No results." in capsys.readouterr().out


def test_funding_data_degraded_error(monkeypatch, capsys):
    """fd-3: API errors fail loudly with exit 1 and no fallback."""
    stub = StubFundingApi(error=httpx.HTTPError("502 Bad Gateway: non-JSON response"))
    monkeypatch.setattr(cli, "make_public_client", lambda env, timeout: stub)

    exit_code = cli.main(["funding-data", "BTC-USD-PERP"])
    assert exit_code == 1
    assert "502 Bad Gateway" in capsys.readouterr().err


def test_funding_data_spec_has_no_em_dashes():
    """suite-1: spec follows quasi-STE with zero em-dashes."""
    spec = (ROOT / "docs" / "specs" / "paradex" / "funding-data.md").read_text(
        encoding="utf-8"
    )
    assert "\u2014" not in spec
