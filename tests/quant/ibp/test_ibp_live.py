"""Live slice of a small Binance window, skipped unless MARKETS_E2E=1."""

from __future__ import annotations

from quant.ibp import btc_slicer
from tests.e2e_gate import LIVE

pytestmark = LIVE


def test_ibp_fetches_and_slices_live():
    """live-4."""
    raw = btc_slicer.fetch_binance_klines(symbol="BTCUSDT", interval="5m", days_back=7)
    assert not raw.empty

    tagged = btc_slicer.assign_sessions(raw)
    table = btc_slicer.build_daily_session_table(tagged)
    assert not table.empty
