"""A failing source or a bad anchor is surfaced, and never substituted."""

from __future__ import annotations

from pathlib import Path

import pytest

from quant.risk import cli
from quant.risk.candles import Bar
from quant.risk.errors import RiskMetricError
from quant.risk.sources.binance import BinanceSource
from quant.risk.sources.csv import CsvSource
from quant.risk.sources.tvc import TvcSource
from quant.risk.sources.yahoo import YahooSource

FIXTURES = Path(__file__).parent / "fixtures"


def _bars(count: int = 60) -> list[Bar]:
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


def test_csv_missing_file() -> None:
    with pytest.raises(RiskMetricError, match="no file"):
        CsvSource(FIXTURES / "nope.csv").candles("x")


def test_csv_missing_columns(tmp_path) -> None:
    path = tmp_path / "bad.csv"
    path.write_text("foo,bar\n1,2\n")
    with pytest.raises(RiskMetricError, match="date column"):
        CsvSource(path).candles("x")


def test_csv_has_no_rows(tmp_path) -> None:
    path = tmp_path / "empty.csv"
    path.write_text("date,close\n")
    with pytest.raises(RiskMetricError, match="no usable rows"):
        CsvSource(path).candles("x")


def test_binance_unsupported_interval() -> None:
    with pytest.raises(RiskMetricError, match="unsupported interval"):
        BinanceSource(fetch=lambda url, params: []).candles("BTCUSDT", interval="3D")


def test_binance_empty_payload() -> None:
    with pytest.raises(RiskMetricError, match="no bars"):
        BinanceSource(fetch=lambda url, params: []).candles("BTCUSDT")


def test_yahoo_empty_history() -> None:
    class Empty:
        def history(self, *, period, interval):
            import pandas as pd

            return pd.DataFrame()

    with pytest.raises(RiskMetricError, match="no bars"):
        YahooSource(ticker=lambda symbol: Empty()).candles("BTC-USD")


def test_tvc_error_envelope() -> None:
    with pytest.raises(RiskMetricError, match="REJECTED"):
        TvcSource(
            call=lambda tool, args: {"success": False, "error": "REJECTED: nope"}
        ).candles("X")


def test_tvc_non_mapping_payload() -> None:
    with pytest.raises(RiskMetricError, match="unexpected payload"):
        TvcSource(call=lambda tool, args: "oops").candles("X")


def test_tvc_empty_bars() -> None:
    with pytest.raises(RiskMetricError, match="no bars"):
        TvcSource(call=lambda tool, args: {"success": True, "bars": []}).candles("X")


def test_run_surfaces_a_source_failure_without_falling_back(
    monkeypatch, capsys
) -> None:
    def boom(name, **kwargs):
        raise RiskMetricError("binance source: boom")

    monkeypatch.setattr(cli, "build_source", boom)
    assert cli.run(source="binance") == 1
    assert "error: binance source: boom" in capsys.readouterr().err


def test_run_rejects_a_bad_anchor(monkeypatch, capsys) -> None:
    class FakeSource:
        name = "fake"

        def candles(self, symbol, *, interval, count):
            return _bars()

    monkeypatch.setattr(cli, "build_source", lambda name, **kw: FakeSource())
    assert cli.run(symbol="X", anchors=["not-a-date"]) == 1
    assert "invalid anchor" in capsys.readouterr().err
