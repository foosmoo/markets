"""Each price source, exercised through its network seam (no live calls)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from quant.risk.candles import Source
from quant.risk.errors import RiskMetricError
from quant.risk.sources import NAMES, build_source
from quant.risk.sources.binance import BinanceSource
from quant.risk.sources.tvc import TvcSource
from quant.risk.sources.yahoo import YahooSource

HERE = Path(__file__).resolve().parents[3]
FIXTURES = Path(__file__).parent / "fixtures"


def test_names_are_the_documented_four() -> None:
    assert NAMES == ("tvc", "binance", "yahoo", "csv")


def test_each_name_builds_its_source() -> None:
    for name in NAMES:
        assert build_source(name, csv_path="x").name == name


def test_unknown_name_is_an_error() -> None:
    with pytest.raises(RiskMetricError, match="unknown source"):
        build_source("nope")


def test_csv_source_reads_full_ohlcv() -> None:
    source = build_source("csv", csv_path=str(FIXTURES / "btc_weekly.csv"))
    assert isinstance(source, Source)
    bars = source.candles("ignored")
    assert len(bars) == 5
    assert bars[0].close == 43000.0
    assert bars[-1].date == "2024-01-29"


def test_csv_source_accepts_date_and_close_aliases() -> None:
    bars = build_source("csv", csv_path=str(FIXTURES / "close_only.csv")).candles("x")
    assert [bar.close for bar in bars] == [43000.0, 44000.0, 45000.0]
    assert bars[0].open == 43000.0  # falls back to the close


def test_binance_source_maps_klines() -> None:
    captured: dict = {}

    def fetch(url, params):
        captured.update(url=url, params=params)
        return [[1_700_000_000_000, "1.0", "2.0", "0.5", "1.5", "10.0"]]

    bars = BinanceSource(fetch=fetch).candles("BTCUSDT", interval="1W", count=500)
    assert bars[0].close == 1.5
    assert bars[0].t == 1_700_000_000
    assert captured["params"]["interval"] == "1w"
    assert captured["params"]["limit"] == 500


def test_yahoo_source_maps_history() -> None:
    class FakeTicker:
        def history(self, *, period, interval):
            import pandas as pd

            index = pd.to_datetime(["2024-01-01", "2024-01-08"], utc=True)
            return pd.DataFrame(
                {
                    "Open": [1.0, 2.0],
                    "High": [1.1, 2.1],
                    "Low": [0.9, 1.9],
                    "Close": [1.0, 2.0],
                    "Volume": [10, 20],
                },
                index=index,
            )

    bars = YahooSource(ticker=lambda symbol: FakeTicker()).candles(
        "BTC-USD", interval="1W"
    )
    assert [bar.close for bar in bars] == [1.0, 2.0]
    assert bars[0].date == "2024-01-01"


def test_tvc_source_maps_bars_and_normalises_milliseconds() -> None:
    source = TvcSource(
        call=lambda tool, args: {
            "success": True,
            "bars": [{"t": 1_700_000_000_000, "o": 1, "h": 2, "l": 0.5, "c": 1.5}],
        }
    )
    bars = source.candles("INDEX:BTCUSD")
    assert bars[0].close == 1.5
    assert bars[0].t == 1_700_000_000


def test_selecting_a_non_tvc_source_does_not_import_clients() -> None:
    code = (
        "import sys; import quant.risk.cli, quant.risk.sources; "
        "from quant.risk.sources import build_source; "
        "build_source('csv', csv_path='x'); "
        "assert 'clients.tvc' not in sys.modules, "
        "[m for m in sys.modules if m.startswith('clients')]; print('ok')"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=HERE, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "ok"
