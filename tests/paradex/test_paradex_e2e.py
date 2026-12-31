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

from paradex import cli
from paradex import client as pc
from paradex import credentials as creds
from paradex import orders
from tests.e2e_gate import LIVE

MARKET = "BTC-USD-PERP"

pytestmark = LIVE


def _round_to(value: Decimal, step: Decimal, rounding) -> Decimal:
    return (value / step).to_integral_value(rounding=rounding) * step


def _live_api():
    credential = creds.load_credential(creds.default_credentials_path(), "testnet")
    client = pc.make_authenticated_client("testnet", credential, timeout=30.0)
    return client.api_client


def test_funding_data_on_testnet(capsys):
    """fd-5: live read-only public funding-data query against Paradex testnet."""
    assert (
        cli.main(
            [
                "--env",
                "testnet",
                "--json",
                "funding-data",
                MARKET,
                "--days",
                "1",
                "--limit",
                "5",
            ]
        )
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert "results" in payload
    assert isinstance(payload["results"], list)
    assert len(payload["results"]) <= 5


def test_trades_on_testnet(capsys):
    """tr-5: live read-only public trades query against Paradex testnet."""
    assert (
        cli.main(
            [
                "--env",
                "testnet",
                "--json",
                "trades",
                MARKET,
                "--limit",
                "5",
            ]
        )
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert "results" in payload
    assert isinstance(payload["results"], list)
    assert len(payload["results"]) <= 5


def test_order_plan_margin_preview_on_testnet(capsys):
    """e2e-1: live read-only order plan exercises v2 market batching, margin, and fee preview."""
    api = _live_api()
    markets = api.fetch_markets({"market": MARKET})
    spec = orders.find_market(markets.get("results") or [], MARKET)
    summary = api.fetch_markets_summary({"market": MARKET})
    mark = Decimal(str((summary.get("results") or [{}])[0]["mark_price"]))
    price = _round_to(mark / 2, spec.price_tick, ROUND_FLOOR)
    min_size = (spec.min_notional or Decimal("0")) / price
    size = _round_to(min_size, spec.size_increment, ROUND_CEILING)

    # Default interactive mode with --margin-mode auto.
    assert (
        cli.main(
            [
                "--env",
                "testnet",
                "--json",
                "order",
                "plan",
                "--market",
                MARKET,
                "--side",
                "buy",
                "--size",
                str(size),
                "--price",
                str(price),
                "--instruction",
                "POST_ONLY",
            ]
        )
        == 0
    )
    auto_out = json.loads(capsys.readouterr().out)
    assert auto_out["margin_status"] in {"ok", "unsupported", "unavailable"}
    if auto_out["margin_status"] == "ok":
        assert auto_out["margin_methodology"] in {"cross_margin", "portfolio_margin"}
        assert auto_out["margin"]["imr_after"] is not None
        assert auto_out["margin"]["free_collateral_after"] is not None
    else:
        assert auto_out["margin"] is None
        assert auto_out["margin_error"]
    assert auto_out["fee_status"] in {"ok", "unavailable"}
    if auto_out["fee_status"] == "ok":
        assert auto_out["estimates"]["fee_role"] == "maker"
        assert auto_out["estimates"]["fee_source"] == "interactive_fee"
    else:
        assert auto_out["estimates"] is None
        assert auto_out["fee_error"]

    # Explicit --pro --margin-mode portfolio.
    assert (
        cli.main(
            [
                "--env",
                "testnet",
                "--pro",
                "--json",
                "order",
                "plan",
                "--market",
                MARKET,
                "--side",
                "buy",
                "--size",
                str(size),
                "--price",
                str(price),
                "--instruction",
                "POST_ONLY",
                "--margin-mode",
                "portfolio",
            ]
        )
        == 0
    )
    pm_out = json.loads(capsys.readouterr().out)
    assert pm_out["margin_methodology"] == "portfolio_margin"
    assert pm_out["margin_status"] in {"ok", "unsupported", "unavailable"}
    if pm_out["margin_status"] == "ok":
        assert pm_out["margin"]["imr_after"] is not None
    else:
        assert pm_out["margin"] is None
        assert pm_out["margin_error"]
    assert pm_out["fee_status"] in {"ok", "unavailable"}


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


def test_auth_keys_on_testnet(tmp_path, capsys):
    """ak-5: live read-only auth keys audit against Paradex testnet."""
    real_path = creds.default_credentials_path()
    tmp_creds = tmp_path / "credentials.json"
    shutil.copy2(real_path, tmp_creds)

    # Ensure we authenticate with the stored main signer when available so both
    # subkeys and account/tokens endpoints are exercised cleanly on testnet.
    try:
        creds.use_subkey(tmp_creds, "testnet", use_main=True)
    except creds.CredentialError:
        pass

    exit_code = cli.main(
        [
            "--env",
            "testnet",
            "--credentials",
            str(tmp_creds),
            "--json",
            "auth",
            "keys",
        ]
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["environment"] == "testnet"
    assert isinstance(payload["errors"], dict)
    if exit_code == 0:
        assert isinstance(payload["subkeys"], list)
        assert isinstance(payload["tokens"], list)
    else:
        # If the stored testnet key is a trade-only subkey and account/tokens
        # rejects subkeys, partial failure must still return subkeys cleanly.
        assert isinstance(payload["subkeys"], list)
        assert "tokens" in payload["errors"]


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
                "--preserve-signer",
            ]
        )
        == 0
    )
    created = json.loads(capsys.readouterr().out)
    assert created["active"] is True
    assert created["main_key_scrubbed"] is False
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
        assert (
            creds.load_main_credential(real_path, "testnet").l2_address
            == main_cred.l2_address
        )
        assert revoke_rc == 0


def test_order_modify_client_id_and_history_on_testnet(capsys):
    """e2e-1: POST_ONLY place, show --client-id, partial modify, cancel --client-id, history, funding, transfers."""
    import time
    import uuid

    api = _live_api()
    markets = api.fetch_markets({"market": MARKET})
    spec = orders.find_market(markets.get("results") or [], MARKET)
    summary = api.fetch_markets_summary({"market": MARKET})
    mark = Decimal(str((summary.get("results") or [{}])[0]["mark_price"]))

    price = _round_to(mark / 2, spec.price_tick, ROUND_FLOOR)
    new_price = price + spec.price_tick
    min_size = (spec.min_notional or Decimal("0")) / price
    size = _round_to(min_size, spec.size_increment, ROUND_CEILING)
    cid = f"e2e-{uuid.uuid4().hex[:16]}"

    assert (
        cli.main(
            [
                "--env",
                "testnet",
                "--json",
                "order",
                "place",
                "--market",
                MARKET,
                "--side",
                "buy",
                "--size",
                str(size),
                "--price",
                str(price),
                "--instruction",
                "POST_ONLY",
                "--client-id",
                cid,
            ]
        )
        == 0
    )
    placed = json.loads(capsys.readouterr().out)
    order_id = placed["result"]["id"]
    assert order_id

    cancelled_via_cid = False
    try:
        assert (
            cli.main(
                [
                    "--env",
                    "testnet",
                    "--json",
                    "order",
                    "show",
                    "--client-id",
                    cid,
                ]
            )
            == 0
        )
        shown = json.loads(capsys.readouterr().out)
        assert shown["order"]["id"] == order_id
        assert shown["order"]["instruction"] == "POST_ONLY"

        assert (
            cli.main(
                [
                    "--env",
                    "testnet",
                    "--json",
                    "order",
                    "modify",
                    order_id,
                    "--price",
                    str(new_price),
                ]
            )
            == 0
        )
        modified = json.loads(capsys.readouterr().out)
        assert Decimal(str(modified["result"]["price"])) == new_price
    finally:
        rc = cli.main(
            [
                "--env",
                "testnet",
                "--json",
                "order",
                "cancel",
                "--client-id",
                cid,
            ]
        )
        capsys.readouterr()
        if rc == 0:
            cancelled_via_cid = True
        else:
            api.cancel_order(order_id)

    assert cancelled_via_cid is True

    # Confirm the order appears in historical orders (brief poll for indexer lag).
    found_in_history = False
    for _ in range(6):
        assert (
            cli.main(
                [
                    "--env",
                    "testnet",
                    "--json",
                    "orders",
                    "--history",
                    "--client-id",
                    cid,
                    "--limit",
                    "5",
                ]
            )
            == 0
        )
        hist = json.loads(capsys.readouterr().out)
        if any(item.get("id") == order_id for item in hist["results"]):
            found_in_history = True
            break
        time.sleep(0.5)
    assert found_in_history is True

    assert cli.main(["--env", "testnet", "--json", "funding", "--limit", "5"]) == 0
    assert "results" in json.loads(capsys.readouterr().out)

    assert cli.main(["--env", "testnet", "--json", "transfers", "--limit", "5"]) == 0
    assert "results" in json.loads(capsys.readouterr().out)


def test_notional_order_plan_place_and_modify_on_testnet(capsys):
    """e2e-1 (Track 4): plan --notional (with live BBO), place --notional, modify --notional, and cancel."""
    import uuid

    api = _live_api()
    markets = api.fetch_markets({"market": MARKET})
    spec = orders.find_market(markets.get("results") or [], MARKET)
    summary = api.fetch_markets_summary({"market": MARKET})
    mark = Decimal(str((summary.get("results") or [{}])[0]["mark_price"]))

    # Rest well below mark so it cannot fill; pick USD budgets well above min_notional (10 USD).
    price = _round_to(mark / 2, spec.price_tick, ROUND_FLOOR)
    initial_budget = max((spec.min_notional or Decimal("10")) * 3, Decimal("30"))
    updated_budget = initial_budget + Decimal("15")
    cid = f"e2e-notional-{uuid.uuid4().hex[:12]}"

    assert (
        cli.main(
            [
                "--env",
                "testnet",
                "--json",
                "order",
                "plan",
                "--market",
                MARKET,
                "--side",
                "buy",
                "--notional",
                str(initial_budget),
                "--price",
                str(price),
                "--instruction",
                "POST_ONLY",
            ]
        )
        == 0
    )
    planned = json.loads(capsys.readouterr().out)
    assert planned["size_source"] == "notional"
    assert Decimal(planned["notional"]) <= initial_budget
    assert planned["bbo_status"] in {"ok", "empty"}

    assert (
        cli.main(
            [
                "--env",
                "testnet",
                "--json",
                "order",
                "place",
                "--market",
                MARKET,
                "--side",
                "buy",
                "--notional",
                str(initial_budget),
                "--price",
                str(price),
                "--instruction",
                "POST_ONLY",
                "--client-id",
                cid,
            ]
        )
        == 0
    )
    placed = json.loads(capsys.readouterr().out)
    order_id = placed["result"]["id"]
    initial_size = Decimal(str(placed["size"]))
    assert order_id and initial_size > 0

    try:
        assert (
            cli.main(
                [
                    "--env",
                    "testnet",
                    "--json",
                    "order",
                    "modify",
                    order_id,
                    "--notional",
                    str(updated_budget),
                ]
            )
            == 0
        )
        modified = json.loads(capsys.readouterr().out)
        updated_size = Decimal(str(modified["result"]["size"]))
        assert updated_size > initial_size
        assert updated_size * price <= updated_budget
    finally:
        rc = cli.main(
            [
                "--env",
                "testnet",
                "--json",
                "order",
                "cancel",
                order_id,
            ]
        )
        capsys.readouterr()
        if rc != 0:
            api.cancel_order(order_id)


def _signed_position_size(api, market: str) -> Decimal:
    for item in api.fetch_positions().get("results") or []:
        if (
            item.get("market") != market
            or str(item.get("status", "")).upper() != "OPEN"
        ):
            continue
        size = Decimal(str(item.get("size") or "0"))
        side = str(item.get("side") or "").upper()
        if side == "SHORT":
            return -abs(size)
        return abs(size)
    return Decimal("0")


def test_interactive_ioc_fill_and_reduce_only_close_on_testnet(capsys):
    """e2e-1: verify interactive JWT claim, interactive BBO, filled IOC buy, and --reduce-only close."""
    import base64
    import time
    import uuid

    import pytest

    credential = creds.load_credential(creds.default_credentials_path(), "testnet")
    interactive_client = pc.make_authenticated_client(
        "testnet", credential, timeout=30.0, auth_mode="interactive"
    )
    jwt_token = interactive_client.account.jwt_token
    payload_b64 = jwt_token.split(".")[1]
    payload_b64 += "=" * (-len(payload_b64) % 4)
    claims = json.loads(base64.urlsafe_b64decode(payload_b64))
    assert claims.get("token_usage") == "interactive", claims

    assert (
        cli.main(
            [
                "--env",
                "testnet",
                "--interactive",
                "--json",
                "bbo",
                MARKET,
            ]
        )
        == 0
    )
    bbo = json.loads(capsys.readouterr().out)
    bid = Decimal(str(bbo.get("bid") or "0"))
    ask = Decimal(str(bbo.get("ask") or "0"))
    if bid <= 0 or ask <= 0:
        pytest.skip("no live interactive BBO liquidity on BTC-USD-PERP")

    api = interactive_client.api_client
    markets = api.fetch_markets({"market": MARKET})
    spec = orders.find_market(markets.get("results") or [], MARKET)
    summary = api.fetch_markets_summary({"market": MARKET})
    mark = Decimal(str((summary.get("results") or [{}])[0]["mark_price"]))

    buy_price = min(
        _round_to(ask * Decimal("1.003"), spec.price_tick, ROUND_CEILING),
        _round_to(mark * Decimal("1.04"), spec.price_tick, ROUND_FLOOR),
    )
    if buy_price < ask:
        pytest.skip("interactive ask sits outside 4% mark band")

    signed_before = _signed_position_size(api, MARKET)
    open_cid = f"e2e-int-open-{uuid.uuid4().hex[:10]}"
    close_cid = f"e2e-int-close-{uuid.uuid4().hex[:10]}"
    filled = Decimal("0")

    try:
        assert (
            cli.main(
                [
                    "--env",
                    "testnet",
                    "--interactive",
                    "--json",
                    "order",
                    "place",
                    "--market",
                    MARKET,
                    "--side",
                    "buy",
                    "--notional",
                    "25",
                    "--price",
                    str(buy_price),
                    "--instruction",
                    "IOC",
                    "--client-id",
                    open_cid,
                ]
            )
            == 0
        )
        placed = json.loads(capsys.readouterr().out)
        assert placed["token_usage"] == "interactive"

        open_row = None
        for _ in range(12):
            assert (
                cli.main(
                    [
                        "--env",
                        "testnet",
                        "--interactive",
                        "--json",
                        "orders",
                        "--history",
                        "--client-id",
                        open_cid,
                        "--limit",
                        "5",
                    ]
                )
                == 0
            )
            hist = json.loads(capsys.readouterr().out)
            if hist.get("results") and hist["results"][0].get("status") == "CLOSED":
                open_row = hist["results"][0]
                break
            time.sleep(0.4)
        assert open_row is not None
        filled = Decimal(str(open_row["size"])) - Decimal(
            str(open_row["remaining_size"])
        )
        assert filled > 0, open_row
    finally:
        if filled > 0:
            assert (
                cli.main(
                    [
                        "--env",
                        "testnet",
                        "--interactive",
                        "--json",
                        "bbo",
                        MARKET,
                    ]
                )
                == 0
            )
            cur_bbo = json.loads(capsys.readouterr().out)
            cur_bid = Decimal(str(cur_bbo.get("bid") or bid))
            cur_mark = Decimal(
                str(
                    (
                        api.fetch_markets_summary({"market": MARKET}).get("results")
                        or [{}]
                    )[0]["mark_price"]
                )
            )
            sell_price = max(
                _round_to(cur_bid * Decimal("0.997"), spec.price_tick, ROUND_FLOOR),
                _round_to(cur_mark * Decimal("0.96"), spec.price_tick, ROUND_CEILING),
            )
            reduce_flags = ["--reduce-only"] if signed_before + filled > 0 else []
            assert (
                cli.main(
                    [
                        "--env",
                        "testnet",
                        "--interactive",
                        "--json",
                        "order",
                        "place",
                        "--market",
                        MARKET,
                        "--side",
                        "sell",
                        "--size",
                        str(filled),
                        "--price",
                        str(sell_price),
                        "--instruction",
                        "IOC",
                        "--client-id",
                        close_cid,
                        *reduce_flags,
                    ]
                )
                == 0
            )
            capsys.readouterr()

            close_row = None
            for _ in range(12):
                assert (
                    cli.main(
                        [
                            "--env",
                            "testnet",
                            "--interactive",
                            "--json",
                            "orders",
                            "--history",
                            "--client-id",
                            close_cid,
                            "--limit",
                            "5",
                        ]
                    )
                    == 0
                )
                hist = json.loads(capsys.readouterr().out)
                if hist.get("results") and hist["results"][0].get("status") == "CLOSED":
                    close_row = hist["results"][0]
                    break
                time.sleep(0.4)
            assert close_row is not None
            close_filled = Decimal(str(close_row["size"])) - Decimal(
                str(close_row["remaining_size"])
            )
            assert close_filled == filled, close_row
            assert _signed_position_size(api, MARKET) == signed_before


def test_fund_plans_on_testnet(capsys):
    """e2e-1: live testnet withdraw, transfer, and paraclear-deposit plans without moving funds."""
    import pytest

    from tests.paradex.fakes import THROWAWAY_L2_ADDRESS

    creds_path = creds.default_credentials_path()
    status = creds.credential_store_status(creds_path, "testnet")
    if not status["main_key_stored"]:
        pytest.skip("testnet main signer is not stored in the OS keyring")

    l1_addr = status["l1_address"] or "0x0F2598F9Ba9a44A5782cA23B6b15A2535C9Cb218"
    assert int(THROWAWAY_L2_ADDRESS, 16) != int(status["l2_address"], 16)

    assert (
        cli.main(
            [
                "--env",
                "testnet",
                "--json",
                "withdraw",
                "plan",
                "--l1-address",
                l1_addr,
                "--amount",
                "1",
            ]
        )
        == 0
    )
    w_payload = json.loads(capsys.readouterr().out)
    assert w_payload["operation"] == "withdraw"
    assert w_payload["blocked"] is None
    assert w_payload["submitted"] is False
    assert w_payload["account_kind"] in ("cairo0", "cairo1", "cairo1_multiowner")
    assert int(w_payload["estimated_max_fee_units"]) > 0

    assert (
        cli.main(
            [
                "--env",
                "testnet",
                "--json",
                "transfer",
                "plan",
                "--to",
                THROWAWAY_L2_ADDRESS,
                "--amount",
                "1",
            ]
        )
        == 0
    )
    t_payload = json.loads(capsys.readouterr().out)
    assert t_payload["operation"] == "transfer"
    assert t_payload["blocked"] is None
    assert t_payload["submitted"] is False
    assert int(t_payload["estimated_max_fee_units"]) > 0

    pdep_rc = cli.main(
        [
            "--env",
            "testnet",
            "--json",
            "paraclear-deposit",
            "plan",
            "--amount",
            "1",
        ]
    )
    p_payload = json.loads(capsys.readouterr().out)
    assert p_payload["operation"] == "paraclear-deposit"
    assert p_payload["account_kind"] in ("cairo0", "cairo1", "cairo1_multiowner")
    if Decimal(str(p_payload["l2_wallet_balance"])) >= Decimal("1"):
        assert pdep_rc == 0
        assert p_payload["blocked"] is None
    else:
        assert pdep_rc == 1
        assert "insufficient" in (p_payload["blocked"] or "").lower()

    all_rc = cli.main(
        [
            "--env",
            "testnet",
            "--json",
            "paraclear-deposit",
            "plan",
            "--all",
        ]
    )
    all_payload = json.loads(capsys.readouterr().out)
    assert all_payload["operation"] == "paraclear-deposit"
    assert all_payload["submitted"] is False
    if Decimal(str(all_payload["l2_wallet_balance"])) > 0:
        assert all_rc == 0
        assert all_payload["amount"] == all_payload["l2_wallet_balance"]
    else:
        assert all_rc == 1
        assert (
            "no l2 wallet usdc balance to sweep"
            in (all_payload["blocked"] or "").lower()
        )


def test_fund_submit_on_testnet(capsys):
    """e2e-1: opt-in live testnet fund submission, skipped unless PARADEX_E2E_FUND_SUBMIT=1."""
    import os

    import pytest

    if os.environ.get("PARADEX_E2E_FUND_SUBMIT") != "1":
        pytest.skip("set PARADEX_E2E_FUND_SUBMIT=1 to run live testnet fund submit")

    status = creds.credential_store_status(creds.default_credentials_path(), "testnet")
    if not status["main_key_stored"]:
        pytest.skip("testnet main signer is not stored in the OS keyring")

    amount = os.environ.get("PARADEX_E2E_FUND_AMOUNT", "0.01")
    target_l2 = os.environ.get("PARADEX_E2E_TRANSFER_TO")
    if target_l2:
        operation = "transfer"
        argv = ["--to", target_l2]
    else:
        l1_addr = os.environ.get("PARADEX_E2E_WITHDRAW_L1") or status["l1_address"]
        if not l1_addr:
            pytest.skip(
                "set PARADEX_E2E_WITHDRAW_L1=0x... or store a testnet l1_address"
            )
        operation = "withdraw"
        argv = ["--l1-address", l1_addr]

    rc = cli.main(
        ["--env", "testnet", "--json", operation, "submit", *argv, "--amount", amount]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["operation"] == operation
    assert payload["submitted"] is True
    assert payload["execution_status"] == "SUCCEEDED"
    assert payload["tx_hash"].startswith("0x")
    assert "auth clear signer" in payload["reminders"][0]
    if operation == "withdraw":
        assert "app.paradex.trade" in payload["reminders"][1]
