"""Opt-in live check: quant.risk matches the v506 Pine script's three series.

Requires ``MARKETS_E2E=1`` and a prior ``tvc auth login``. Read-only; two calls
(one OHLCV fetch through the tvc source, one indicator run with smoothing on).
Pins the raw metric, the baseline and the SMA-smoothed line.
"""

from __future__ import annotations

import asyncio

import pytest

from tests.e2e_gate import LIVE
from quant.risk import report
from quant.risk.metric import (
    DEFAULT_ANCHOR,
    baseline_risk_metric,
    relative_risk_metric,
    smoothed_risk_metric,
)
from quant.risk.sources.tvc import TvcSource

pytestmark = LIVE

SMOOTHING_LEN = 10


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

    bars = TvcSource(url=url).candles("INDEX:BTCUSD", interval="1W", count=1000)
    times = [bar.t for bar in bars]
    closes = [bar.close for bar in bars]
    raw = relative_risk_metric(closes, times, anchor=DEFAULT_ANCHOR)
    baseline = baseline_risk_metric(times, anchor=DEFAULT_ANCHOR)
    smoothed = smoothed_risk_metric(raw, smoothing_len=SMOOTHING_LEN, ma="SMA")

    result = asyncio.run(
        call_tool(
            url,
            "mcp-tv-run-pine-indicator",
            {
                "script_id": report.SCRIPT_ID,
                "symbol": "INDEX:BTCUSD",
                "timeframe": "1W",
                "return_bars": 1000,
                "format": "columns",
                "inputs": {"in_11": True, "in_12": "SMA", "in_13": SMOOTHING_LEN},
            },
        )
    )
    payload = structured_content(result)
    assert not result.is_error, payload

    stamps = payload["values"]["t"]
    plots = payload["values"]["plots"]
    index = {bar.t: i for i, bar in enumerate(bars)}

    def matched(series, mine) -> int:
        count = 0
        for stamp, value in zip(stamps, series):
            i = index.get(int(stamp))
            # Skip the last, still-forming bar: it moves between the two calls.
            if i is None or i == len(bars) - 1 or mine[i] is None or value is None:
                continue
            assert mine[i] == pytest.approx(value, abs=1e-6)
            count += 1
        return count

    assert matched(plots["plot_0"], raw) >= 8, "raw metric did not match the script"
    assert matched(plots["plot_6"], baseline) >= 8, "baseline did not match the script"
    assert matched(plots["plot_2"], smoothed) >= 8, "smoothed metric did not match"
