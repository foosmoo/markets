"""A failing or empty source is surfaced, and never substituted."""

from __future__ import annotations

from pathlib import Path

import pytest

from quant.risk import cli
from quant.risk.errors import RiskMetricError
from quant.risk.sources.binance import BinanceSource
from quant.risk.sources.csv import CsvSource
from quant.risk.sources.tvc import TvcSource
from quant.risk.sources.yahoo import YahooSource

FIXTURES = Path(__file__).parent / "fixtures"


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


def test_tvc_unsupported_interval_is_still_an_error_from_the_server() -> None:
    def call(tool, args):
        return {"success": False, "error": "REJECTED: bad interval"}

    with pytest.raises(RiskMetricError, match="REJECTED"):
        TvcSource(call=call).candles("X")


def test_tvc_non_mapping_payload() -> None:
    with pytest.raises(RiskMetricError, match="unexpected payload"):
        TvcSource(call=lambda tool, args: "oops").candles("X")


def test_tvc_empty_bars() -> None:
    with pytest.raises(RiskMetricError, match="no bars"):
        TvcSource(call=lambda tool, args: {"success": True, "bars": []}).candles("X")


def test_run_surfaces_a_failure_without_falling_back(monkeypatch, capsys) -> None:
    def boom(name, **kwargs):
        raise RiskMetricError("binance source: boom")

    monkeypatch.setattr(cli, "build_source", boom)
    assert cli.run(source="binance") == 1
    assert "error: binance source: boom" in capsys.readouterr().err
