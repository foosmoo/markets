"""Opt-in live check: quant.risk matches the v507 Pine script's four series and Auto-Vol.

Requires ``MARKETS_E2E=1`` and a prior ``tvc auth login``. Read-only; three calls
(one OHLCV fetch through the tvc source, one BTC-preset indicator run with
EMA(4) smoothing on, and one Auto (Volatility) indicator run). Pins the raw
metric, baseline, smoothed line, and threshold-excess entry/exit weights.
"""

from __future__ import annotations

import asyncio

import pytest

from quant.risk import report
from quant.risk.metric import (
    AUTO_ANCHOR,
    DEFAULT_ANCHOR,
    baseline_risk_metric,
    entry_exit_series,
    relative_risk_metric,
    smoothed_risk_metric,
)
from quant.risk.sources.tvc import TvcSource
from tests.e2e_gate import LIVE

pytestmark = LIVE

SMOOTHING_LEN = 4


def test_reimplementation_matches_the_script() -> None:
    from clients.tvc import auth
    from clients.tvc.client import call_tool, structured_content

    url = auth.DEFAULT_SERVER_URL
    try:
        logged_in = auth.has_tokens(url)
    except Exception:
        logged_in = False
    if not logged_in:
        pytest.skip("not logged in; run `tvc auth login` first")

    bars = TvcSource(url=url, limit=500).candles(
        "INDEX:BTCUSD", interval="1W", count=1000
    )
    times = [bar.t for bar in bars]
    closes = [bar.close for bar in bars]
    index = {bar.t: i for i, bar in enumerate(bars)}

    def assert_series_matches(
        stamps,
        pine_series,
        mine,
        *,
        min_bar: int = 0,
        check_nones: bool = False,
    ) -> int:
        count = 0
        for stamp, value in zip(stamps, pine_series):
            i = index.get(int(stamp))
            # Skip the last, still-forming bar: it moves between calls.
            if i is None or i == len(bars) - 1 or i < min_bar:
                continue
            if check_nones and (mine[i] is None or value is None):
                assert mine[i] is None and value is None
                continue
            if mine[i] is None or value is None:
                continue
            assert mine[i] == pytest.approx(value, abs=1e-6)
            count += 1
        return count

    # 1. Default BTC (4 Apr 2016) mode with EMA(4) smoothing enabled
    raw = relative_risk_metric(closes, times, anchor=DEFAULT_ANCHOR)
    baseline = baseline_risk_metric(times, anchor=DEFAULT_ANCHOR)
    smoothed = smoothed_risk_metric(raw, smoothing_len=SMOOTHING_LEN, ma="EMA")
    weights = entry_exit_series(raw)

    btc_res = asyncio.run(
        call_tool(
            url,
            "mcp-tv-run-pine-indicator",
            {
                "script_id": report.SCRIPT_ID,
                "symbol": "INDEX:BTCUSD",
                "timeframe": "1W",
                "calc_bars_count": 1000,
                "return_bars": 1000,
                "format": "columns",
                "inputs": {
                    "in_10": True,
                    "in_11": "EMA",
                    "in_12": SMOOTHING_LEN,
                },
            },
            limit=500,
        )
    )
    btc_payload = structured_content(btc_res)
    assert not btc_res.is_error, btc_payload

    stamps = btc_payload["values"]["t"]
    plots = btc_payload["values"]["plots"]
    assert assert_series_matches(stamps, plots["plot_0"], raw) >= 500
    assert assert_series_matches(stamps, plots["plot_6"], baseline) >= 500
    # EMA seeds converge within ~30 bars of the 52-bar SMA warm-up
    assert assert_series_matches(stamps, plots["plot_2"], smoothed, min_bar=90) >= 500
    assert (
        assert_series_matches(
            stamps, plots["plot_4"], weights, min_bar=52, check_nones=True
        )
        >= 20
    )

    # 2. Auto (Volatility) mode parity
    auto_raw = relative_risk_metric(closes, times, anchor=AUTO_ANCHOR)
    auto_base = baseline_risk_metric(times, anchor=AUTO_ANCHOR)
    auto_weights = entry_exit_series(auto_raw)

    auto_res = asyncio.run(
        call_tool(
            url,
            "mcp-tv-run-pine-indicator",
            {
                "script_id": report.SCRIPT_ID,
                "symbol": "INDEX:BTCUSD",
                "timeframe": "1W",
                "calc_bars_count": 1000,
                "return_bars": 1000,
                "format": "columns",
                "inputs": {"in_1": "Auto (Volatility)"},
            },
            limit=500,
        )
    )
    auto_payload = structured_content(auto_res)
    assert not auto_res.is_error, auto_payload

    a_stamps = auto_payload["values"]["t"]
    a_plots = auto_payload["values"]["plots"]
    assert assert_series_matches(a_stamps, a_plots["plot_0"], auto_raw) >= 500
    assert assert_series_matches(a_stamps, a_plots["plot_6"], auto_base) >= 500
    assert (
        assert_series_matches(
            a_stamps, a_plots["plot_4"], auto_weights, min_bar=105, check_nones=True
        )
        >= 10
    )
