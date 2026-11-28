"""Opt-in live end-to-end test for the order lifecycle.

Skipped unless ``PARADEX_E2E=1``. It talks to the real testnet with the stored
testnet credentials, so it is the only layer that proves our order actually
reaches Paradex and is signed correctly.

Every testnet book is empty (marks/IVs only, no bids or offers), so nothing can
fill. The test places a buy well below the mark so it rests, finds it, cancels
it and asserts it is gone. A fill is deliberately not asserted: it cannot happen
here, and pretending otherwise would be a lie.
"""

from __future__ import annotations

import os
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal

import pytest

from paradex_cli import client as pc
from paradex_cli import credentials as creds
from paradex_cli import orders

MARKET = "BTC-USD-PERP"

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        os.environ.get("PARADEX_E2E") != "1",
        reason="live testnet test; set PARADEX_E2E=1 to run it",
    ),
]


def _round_to(value: Decimal, step: Decimal, rounding) -> Decimal:
    return (value / step).to_integral_value(rounding=rounding) * step


def _live_api():
    credential = creds.load_credential(creds.default_credentials_path(), "testnet")
    client = pc.make_authenticated_client("testnet", credential, timeout=30.0)
    return client.api_client


def test_place_and_cancel_a_resting_order_on_testnet():
    """e2e-1: a real resting order is placed, found, cancelled, and confirmed gone."""
    api = _live_api()

    markets = api.fetch_markets({"market": MARKET})
    spec = orders.find_market(markets.get("results") or [], MARKET)
    summary = api.fetch_markets_summary({"market": MARKET})
    mark = Decimal(str((summary.get("results") or [{}])[0]["mark_price"]))

    # Well below the mark so the buy cannot fill; sized to clear the market's
    # minimum notional, and both numbers snapped to the market's increments.
    price = _round_to(mark / 2, spec.price_tick, ROUND_FLOOR)
    min_size = (spec.min_notional or Decimal("0")) / price
    size = _round_to(min_size, spec.size_increment, ROUND_CEILING)

    prepared = orders.prepare(
        orders.OrderRequest(
            market=MARKET, side="buy", size=str(size), price=str(price)
        ),
        spec=spec,
    )
    assert prepared.order.client_id  # every submit carries one

    order_id = None
    try:
        result = api.submit_order(prepared.order)
        order_id = result.get("id")
        assert order_id, result

        found = api.fetch_order(order_id)
        assert found.get("client_id") == prepared.client_id
        assert found.get("status") in {"OPEN", "NEW"}, found
    finally:
        assert order_id is not None, (
            "the order was never accepted, so there was nothing to cancel"
        )
        api.cancel_order(order_id)

    open_ids = {
        o.get("id") for o in (api.fetch_orders({"market": MARKET}).get("results") or [])
    }
    assert order_id not in open_ids
