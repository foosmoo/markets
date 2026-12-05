"""Live fetch of NDX constituents and a price, skipped unless MARKETS_E2E=1."""

from __future__ import annotations

from datetime import date

from quant.rebalance_arb.ndx_methodology import schedule_for
from quant.rebalance_arb.scanner import NDXScanner
from tests.e2e_gate import LIVE

pytestmark = LIVE

DEC_2026 = schedule_for(2026, 12)
LAST_REBALANCE = date(2026, 9, 18)


def test_rebalance_fetches_constituents_and_prices_live():
    """live-5."""
    scanner = NDXScanner(DEC_2026, LAST_REBALANCE)

    constituents = scanner.get_ndx_constituents()
    assert constituents is not None and len(constituents) > 50

    prices = scanner.get_daily_prices(["AAPL"], date(2026, 11, 1))
    assert prices is not None and not prices.empty
