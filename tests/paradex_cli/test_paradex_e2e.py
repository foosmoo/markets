"""Opt-in live end-to-end test for the order lifecycle.

Skipped unless ``MARKETS_E2E=1`` (``PARADEX_E2E=1`` also works). It talks to the
real testnet with the stored testnet credentials, so it is the only layer that
proves our order actually reaches Paradex and is signed correctly.

Testnet option books are empty and perp books are thin and wide, so this test
does not seek a fill. It places a buy well below the mark so it rests, finds
it, cancels it, and asserts it is gone. A fill is deliberately not asserted:
it cannot happen reliably here, and pretending otherwise would be a lie.
"""

from __future__ import annotations

from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
import json
import shutil

from paradex_py import ParadexSubkey

from paradex_cli import cli
from paradex_cli import client as pc
from paradex_cli import credentials as creds
from paradex_cli import orders
from tests.e2e_gate import LIVE

MARKET = "BTC-USD-PERP"

pytestmark = LIVE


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


def test_subkey_lifecycle_on_testnet(tmp_path, capsys):
    """e2e-1: create, inspect, authenticate via ParadexSubkey, and revoke a testnet subkey."""
    real_path = creds.default_credentials_path()
    before_bytes = real_path.read_bytes()
    tmp_creds = tmp_path / "credentials.json"
    shutil.copy2(real_path, tmp_creds)

    main_cred = creds.load_main_credential(tmp_creds, "testnet")
    assert (
        cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(tmp_creds),
                "--json",
                "auth",
                "subkey",
                "create",
                "--name",
                "markets-e2e-ephemeral",
                "--use",
            ]
        )
        == 0
    )
    created = json.loads(capsys.readouterr().out)
    pub = created["public_key"]

    try:
        assert (
            cli.main(
                [
                    "--env",
                    "testnet",
                    "--credentials",
                    str(tmp_creds),
                    "--json",
                    "auth",
                    "subkey",
                    "list",
                ]
            )
            == 0
        )
        listed = json.loads(capsys.readouterr().out)
        assert any(
            item.get("public_key") == pub and item.get("active_local") is True
            for item in listed["results"]
        )

        assert (
            cli.main(
                [
                    "--env",
                    "testnet",
                    "--credentials",
                    str(tmp_creds),
                    "--json",
                    "auth",
                    "subkey",
                    "show",
                    pub,
                ]
            )
            == 0
        )
        shown = json.loads(capsys.readouterr().out)
        assert shown["name"] == "markets-e2e-ephemeral"

        active = creds.load_credential(tmp_creds, "testnet")
        assert active.is_subkey is True
        subkey_client = pc.make_authenticated_client("testnet", active, timeout=30.0)
        assert isinstance(subkey_client, ParadexSubkey)
        assert subkey_client.can_withdraw is False
        summary = subkey_client.api_client.fetch_account_summary()
        assert int(summary.account, 16) == int(main_cred.l2_address, 16)
    finally:
        revoke_rc = cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(tmp_creds),
                "auth",
                "subkey",
                "revoke",
                pub,
            ]
        )
        creds.remove_subkey_credential(tmp_creds, "testnet", pub)
        assert real_path.read_bytes() == before_bytes
        assert revoke_rc == 0
