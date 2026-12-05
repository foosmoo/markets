"""Opt-in live check: the reimplementation matches the Pine script's own output.

Requires ``MARKETS_E2E=1`` and a prior ``tradingview auth login``. Read-only, and
only two calls (one OHLCV fetch, one indicator run).
"""

from __future__ import annotations

import asyncio

import pytest

from tests.e2e_gate import LIVE
from tradingview import auth, risk_metric
from tradingview.client import call_tool, structured_content

pytestmark = LIVE


@pytest.fixture(scope="module")
def server_url() -> str:
    url = auth.DEFAULT_SERVER_URL
    try:
        logged_in = auth.has_tokens(url)
    except Exception:
        logged_in = False
    if not logged_in:
        pytest.skip("not logged in; run `tradingview auth login` first")
    return url


def test_reimplementation_matches_the_script(server_url: str) -> None:
    bars = risk_metric.fetch_ohlcv(
        "INDEX:BTCUSD", interval="1W", count=1000, url=server_url
    )
    closes = [bar.close for bar in bars]
    mine = risk_metric.relative_risk_metric(closes, offset=risk_metric.DEFAULT_OFFSET)

    result = asyncio.run(
        call_tool(
            server_url,
            "mcp-tv-run-pine-indicator",
            {
                "script_id": risk_metric.SCRIPT_ID,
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
    for stamp, script_value in zip(stamps, script_metric):
        i = index.get(int(stamp))
        # Skip the last, still-forming bar: it moves between the two calls.
        if i is None or i == len(bars) - 1 or mine[i] is None or script_value is None:
            continue
        assert mine[i] == pytest.approx(script_value, abs=1e-6)
        compared += 1
    assert compared >= 8, "not enough overlapping bars to validate the metric"
