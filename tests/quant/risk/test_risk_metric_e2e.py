"""Opt-in live check: the quant.risk metric matches the Pine script's output.

Requires ``MARKETS_E2E=1`` and a prior ``tvc auth login``. Read-only, and only
two calls (one OHLCV fetch via the tvc source, one indicator run).
"""

from __future__ import annotations

import asyncio

import pytest

from tests.e2e_gate import LIVE
from quant.risk import report
from quant.risk.metric import DEFAULT_OFFSET, relative_risk_metric
from quant.risk.sources.tvc import TvcSource

pytestmark = LIVE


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
    mine = relative_risk_metric([bar.close for bar in bars], offset=DEFAULT_OFFSET)

    result = asyncio.run(
        call_tool(
            url,
            "mcp-tv-run-pine-indicator",
            {
                "script_id": report.SCRIPT_ID,
                "symbol": "INDEX:BTCUSD",
                "timeframe": "1W",
                "return_bars": 10,
                "format": "columns",
            },
        )
    )
    payload = structured_content(result)
    assert not result.is_error, payload

    stamps = payload["values"]["t"]
    script_metric = payload["values"]["plots"]["plot_0"]
    index = {bar.t: i for i, bar in enumerate(bars)}
    compared = 0
    for stamp, value in zip(stamps, script_metric):
        i = index.get(int(stamp))
        # Skip the last, still-forming bar: it moves between the two calls.
        if i is None or i == len(bars) - 1 or mine[i] is None or value is None:
            continue
        assert mine[i] == pytest.approx(value, abs=1e-6)
        compared += 1
    assert compared >= 8, "not enough overlapping bars to validate the metric"
