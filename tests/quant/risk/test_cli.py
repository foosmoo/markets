"""The risk-metric CLI: parsing, source dispatch, output, exit codes."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from quant.risk import cli
from quant.risk.candles import Bar

FIXTURES = Path(__file__).parent / "fixtures"


def _bars(count: int = 80) -> list[Bar]:
    return [
        Bar(
            t=1_500_000_000 + i * 604_800,
            open=100.0 + i,
            high=100.0 + i,
            low=100.0 + i,
            close=100.0 + i,
            volume=0.0,
        )
        for i in range(count)
    ]


class _FakeSource:
    name = "fake"

    def candles(self, symbol, *, interval, count):
        return _bars()


def test_parser_defaults_match_v507() -> None:
    args = cli.build_parser().parse_args([])
    assert args.source == "tvc"
    assert args.symbol == "INDEX:BTCUSD"
    assert args.smoothing == "none"
    assert args.smoothing_length == 4
    assert args.entry_threshold == pytest.approx(0.24)
    assert args.exit_threshold == pytest.approx(0.76)
    assert "2016-04-04" in args.anchors
    assert "auto" in args.anchors


def test_parser_accepts_anchors_thresholds_and_smoothing() -> None:
    args = cli.build_parser().parse_args(
        [
            "--anchors",
            "2016-04-04,auto,static",
            "--smoothing",
            "ema",
            "--smoothing-length",
            "5",
            "--entry-threshold",
            "0.20",
            "--exit-threshold",
            "0.80",
        ]
    )
    assert args.anchors == "2016-04-04,auto,static"
    assert args.smoothing == "ema"
    assert args.smoothing_length == 5
    assert args.entry_threshold == pytest.approx(0.20)
    assert args.exit_threshold == pytest.approx(0.80)


def test_run_dispatches_to_the_chosen_source(monkeypatch, capsys) -> None:
    seen: dict = {}

    class FakeSource(_FakeSource):
        def candles(self, symbol, *, interval, count):
            seen.update(symbol=symbol, interval=interval, count=count)
            return _bars()

    def build(name, **kwargs):
        seen.update(source=name, **kwargs)
        return FakeSource()

    monkeypatch.setattr(cli, "build_source", build)
    assert (
        cli.run(
            source="binance",
            symbol="X",
            interval="1D",
            count=5,
            anchors=["2016-04-04"],
            smoothing="ema",
            entry_threshold=0.22,
            exit_threshold=0.78,
        )
        == 0
    )
    assert seen["source"] == "binance"
    assert seen["symbol"] == "X" and seen["interval"] == "1D" and seen["count"] == 5
    assert "anchor" in capsys.readouterr().out


def test_run_json_output(monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli, "build_source", lambda name, **kw: _FakeSource())
    assert cli.run(symbol="X", anchors=["2016-04-04"], as_json=True) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["symbol"] == "X" and payload["bars"] == 80
    assert "signals" in payload


def test_run_writes_a_plot(monkeypatch, tmp_path) -> None:
    pytest.importorskip("matplotlib")
    monkeypatch.setattr(cli, "build_source", lambda name, **kw: _FakeSource())
    out = tmp_path / "r.png"
    assert cli.run(symbol="X", anchors=["2016-04-04"], plot=str(out)) == 0
    assert out.exists()


def test_run_with_the_csv_source_offline(capsys) -> None:
    assert (
        cli.run(
            source="csv", csv_path=str(FIXTURES / "btc_weekly.csv"), anchors=["static"]
        )
        == 0
    )
    assert "anchor" in capsys.readouterr().out


def test_main_reads_the_mcp_url_env(monkeypatch) -> None:
    seen: dict = {}
    monkeypatch.setenv("TRADINGVIEW_MCP_URL", "http://example/mcp")
    monkeypatch.setattr(cli, "run", lambda **kwargs: seen.update(kwargs) or 0)
    assert cli.main(["--source", "tvc"]) == 0
    assert seen["url"] == "http://example/mcp"


def test_main_parses_anchors(monkeypatch) -> None:
    seen: dict = {}
    monkeypatch.setattr(cli, "run", lambda **kwargs: seen.update(kwargs) or 0)
    assert cli.main(["--anchors", "2016-04-04, auto , static ,chart-start"]) == 0
    assert seen["anchors"] == ["2016-04-04", "auto", "static", "chart-start"]
