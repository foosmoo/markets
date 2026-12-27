"""Offline unit, wire-contract, and degraded-path tests for margin and fee preview (#75)."""

from __future__ import annotations

from decimal import Decimal
import json
from pathlib import Path

import httpx
from paradex_py.api.markets_v2 import expand_markets_v2
from paradex_py.margin import MarginInputs, compute

from tests.paradex.fakes import (
    ACCOUNT_INFO_RAW,
    ACCOUNT_MARGIN_RAW,
    MARKET_RAW,
    PM_CONFIG_RAW,
    SUMMARY_RAW,
    THROWAWAY_L2_ADDRESS,
)

ROOT = Path(__file__).resolve().parents[2]
OPT_SYMBOL = "BTC-USD-24SEP27-100000-C"

OPT_CONFIG_RAW = {
    "asset_kind": "OPTION",
    "base_currency": "BTC",
    "settlement_currency": "USDC",
    "market_kind": "cross",
    "order_size_increment": "0.001",
    "price_tick_size": "1",
    "min_notional": "20",
    "max_order_size": "100",
    "option_cross_margin_params": {
        "imf": {
            "long_itm": "0.2",
            "short_itm": "0.15",
            "short_otm": "0.1",
            "short_put_cap": "0.5",
            "premium_multiplier": "1",
        },
        "mmf": {
            "long_itm": "0.1",
            "short_itm": "0.075",
            "short_otm": "0.05",
            "short_put_cap": "0.5",
            "premium_multiplier": "0.5",
        },
    },
    "fee_config": {
        "interactive_fee": {
            "maker_fee": {"fee": "0", "fee_cap": "0.125", "fee_floor": "-0.125"},
            "taker_fee": {"fee": "0", "fee_cap": "0.125", "fee_floor": "-0.125"},
        },
        "api_fee": {
            "maker_fee": {"fee": "0.0001", "fee_cap": "0.125", "fee_floor": "-0.125"},
            "taker_fee": {"fee": "0.0001", "fee_cap": "0.125", "fee_floor": "-0.125"},
        },
        "rpi_fee": {
            "maker_fee": {"fee": "0.0001", "fee_cap": "0.125", "fee_floor": "-0.125"},
            "taker_fee": {"fee": "0.0001", "fee_cap": "0.125", "fee_floor": "-0.125"},
        },
    },
}

OPT_ROW_RAW = {
    "symbol": OPT_SYMBOL,
    "asset_kind": "OPTION",
    "base_currency": "BTC",
    "quote_currency": "USD",
    "option_type": "CALL",
    "strike_price": "100000",
    "expiry_at": 1821772800000,
    "open_at": 1790255705025,
    "tags": [],
    "trading_mode": "STANDARD",
}

OPT_SUMMARY_V2_ROW = {
    "symbol": OPT_SYMBOL,
    "mark_price": "1300",
    "mark_iv": "0.54",
    "greeks": {"delta": "0.14", "gamma": "0.00001", "vega": "95"},
    "bid": "1250",
    "bid_size": "1",
    "ask": "1350",
    "ask_size": "1",
    "volume_24h": "0",
    "open_interest": "0",
}

ETH_PERP_RAW = {
    **MARKET_RAW,
    "symbol": "ETH-USD-PERP",
    "base_currency": "ETH",
}

ETH_SUMMARY_RAW = {
    **SUMMARY_RAW,
    "symbol": "ETH-USD-PERP",
    "mark_price": "3000",
    "underlying_price": "3000",
    "bid": "2990",
    "ask": "3010",
}

SPOT_MARKET_RAW = {
    "symbol": "BTC-USD",
    "asset_kind": "SPOT",
    "base_currency": "BTC",
    "quote_currency": "USD",
    "settlement_currency": "USDC",
    "market_kind": "spot",
    "trading_mode": "STANDARD",
    "order_size_increment": "0.001",
    "price_tick_size": "0.1",
    "min_notional": "10",
    "max_order_size": "100",
    "fee_config": MARKET_RAW["fee_config"],
}


def _v2_markets_with_option() -> dict:
    perp_cfg = {
        k: v
        for k, v in MARKET_RAW.items()
        if k not in ("symbol", "quote_currency", "trading_mode")
    }
    perp_row = {
        "symbol": "BTC-USD-PERP",
        "asset_kind": "PERP",
        "base_currency": "BTC",
        "quote_currency": "USD",
        "trading_mode": "STANDARD",
    }
    return {"configs": [perp_cfg, OPT_CONFIG_RAW], "results": [perp_row, OPT_ROW_RAW]}


def _v2_summaries_with_option() -> dict:
    return {
        "underlyings": [
            {
                "base_asset": "BTC",
                "underlying_price": "50000",
                "future_funding_rate": "0.0001",
                "risk_free_rate": "0",
            }
        ],
        "results": [SUMMARY_RAW, OPT_SUMMARY_V2_ROW],
    }


def _expanded_option_summaries() -> list[dict]:
    return [
        SUMMARY_RAW,
        {**OPT_SUMMARY_V2_ROW, "underlying_price": "50000", "interest_rate": "0"},
    ]


def test_order_plan_cross_margin_perp_and_option(sdk, run, capsys):
    """mgn-1: XM order plan batches v2 symbol queries and outputs exact IMR/MMR deltas."""
    sdk.paradex.routes[("GET", "account")] = {
        **sdk.paradex.routes[("GET", "account")],
        "account_value": "5000",
        "free_collateral": "5000",
    }
    sdk.paradex.routes[("GET", "markets")] = _v2_markets_with_option()
    sdk.paradex.routes[("GET", "markets/summary")] = _v2_summaries_with_option()
    sdk.paradex.routes[("GET", f"bbo/{OPT_SYMBOL}/interactive")] = {
        "market": OPT_SYMBOL,
        "bid": "1250",
        "ask": "1350",
    }

    # 1. PERP cross margin (size 0.1 @ 50000 -> notional 5000; imf_base=0.02 -> 100 IMR, 50 MMR + fee provision)
    assert (
        run(
            "--json",
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.1",
            "--price",
            "45000",
        )
        == 0
    )
    perp_out = json.loads(capsys.readouterr().out)
    assert perp_out["margin_status"] == "ok"
    assert perp_out["margin_methodology"] == "cross_margin"
    assert perp_out["margin_error"] is None
    m = perp_out["margin"]
    expected_before = compute(
        **MarginInputs.from_api_responses(
            positions_resp={"results": []},
            orders_resp={"results": []},
            balances_resp={"results": [{"token": "USDC", "size": "1000"}]},
            markets_summary_resp={"results": _expanded_option_summaries()},
            markets_resp={"results": expand_markets_v2(_v2_markets_with_option())},
            account_info_resp=ACCOUNT_INFO_RAW["results"][0],
            underlying="BTC",
        ).compute_kwargs(),
        margin_methodology="cross_margin",
    )
    expected_after = compute(
        **MarginInputs.from_api_responses(
            positions_resp={"results": []},
            orders_resp={"results": []},
            balances_resp={"results": [{"token": "USDC", "size": "1000"}]},
            markets_summary_resp={"results": _expanded_option_summaries()},
            markets_resp={"results": expand_markets_v2(_v2_markets_with_option())},
            account_info_resp=ACCOUNT_INFO_RAW["results"][0],
            what_if=[{"market": "BTC-USD-PERP", "side": "BUY", "size": "0.1"}],
            underlying="BTC",
        ).compute_kwargs(),
        margin_methodology="cross_margin",
    )
    assert Decimal(m["imr_before"]) == Decimal(str(round(expected_before["IMR"], 4)))
    assert Decimal(m["imr_after"]) == Decimal(str(expected_after["IMR"])).quantize(
        Decimal("0.0001")
    )
    assert Decimal(m["imr_before"]) + Decimal(m["imr_delta"]) == Decimal(m["imr_after"])
    assert Decimal(m["mmr_before"]) + Decimal(m["mmr_delta"]) == Decimal(m["mmr_after"])
    assert Decimal(m["free_collateral_after"]) == Decimal(m["account_value"]) - Decimal(
        m["imr_after"]
    )
    # Check v2 symbol batching parameter was sent.
    market_reqs = sdk.paradex.requests_for("GET", "markets")
    assert any("symbol" in r.params for r in market_reqs)

    # Human output renders margin lines cleanly.
    assert (
        run(
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.1",
            "--price",
            "45000",
        )
        == 0
    )
    human = capsys.readouterr().out
    assert "margin mode" in human and "cross_margin" in human
    assert "init. margin" in human
    assert "maint. margin" in human
    assert "free after" in human

    # 2. Dated OPTION cross margin (with v2 underlyings merge).
    assert (
        run(
            "--json",
            "order",
            "plan",
            "--market",
            OPT_SYMBOL,
            "--side",
            "sell",
            "--size",
            "0.5",
            "--price",
            "1400",
        )
        == 0
    )
    opt_out = json.loads(capsys.readouterr().out)
    assert opt_out["margin_status"] == "ok"
    assert opt_out["margin_methodology"] == "cross_margin"
    assert Decimal(opt_out["margin"]["imr_after"]) > 0
    assert Decimal(opt_out["margin"]["mmr_after"]) > 0


def test_order_plan_portfolio_margin_with_v2_option_underlyings(sdk, run, capsys):
    """mgn-2: PM merges v2 underlyings, auto-includes underlying perp, and works on empty accounts."""
    sdk.paradex.routes[("GET", "account")] = {
        **sdk.paradex.routes[("GET", "account")],
        "account_value": "25000",
        "free_collateral": "25000",
    }
    sdk.paradex.routes[("GET", "account/margin")] = {
        "account": THROWAWAY_L2_ADDRESS,
        "margin_methodology": "portfolio_margin",
        "configs": [{"market": "BTC-USD-PERP", "margin_type": "CROSS"}],
    }
    sdk.paradex.routes[("GET", "markets")] = _v2_markets_with_option()
    sdk.paradex.routes[("GET", "markets/summary")] = _v2_summaries_with_option()
    sdk.paradex.routes[("GET", f"bbo/{OPT_SYMBOL}/interactive")] = {
        "market": OPT_SYMBOL,
        "bid": "1250",
        "ask": "1350",
    }

    # Case A: empty account planning its first option order.
    assert (
        run(
            "--json",
            "order",
            "plan",
            "--market",
            OPT_SYMBOL,
            "--side",
            "sell",
            "--size",
            "0.5",
            "--price",
            "1400",
        )
        == 0
    )
    empty_pm = json.loads(capsys.readouterr().out)
    assert empty_pm["margin_status"] == "ok"
    assert empty_pm["margin_methodology"] == "portfolio_margin"
    sum_reqs = sdk.paradex.requests_for("GET", "markets/summary")
    assert any(
        "BTC-USD-PERP" in r.params.get("symbol", "")
        and OPT_SYMBOL in r.params.get("symbol", "")
        for r in sum_reqs
    )
    assert Decimal(empty_pm["margin"]["imr_before"]) == Decimal("0.0000")
    assert Decimal(empty_pm["margin"]["imr_after"]) > 0

    # Case B: hedged perp + option portfolio matches paradex_py.margin.compute directly.
    positions = [
        {"market": "BTC-USD-PERP", "side": "LONG", "size": "0.1", "status": "OPEN"},
        {"market": OPT_SYMBOL, "side": "SHORT", "size": "0.5", "status": "OPEN"},
    ]
    sdk.paradex.routes[("GET", "positions")] = {"results": positions}
    assert (
        run(
            "--json",
            "order",
            "plan",
            "--market",
            OPT_SYMBOL,
            "--side",
            "sell",
            "--size",
            "0.25",
            "--price",
            "1400",
        )
        == 0
    )
    hedged_pm = json.loads(capsys.readouterr().out)
    assert hedged_pm["margin_status"] == "ok"
    assert hedged_pm["margin_methodology"] == "portfolio_margin"

    expected_after = compute(
        **MarginInputs.from_api_responses(
            positions_resp={
                "results": [
                    {"market": "BTC-USD-PERP", "side": "LONG", "size": "0.1"},
                    {"market": OPT_SYMBOL, "side": "SHORT", "size": "0.75"},
                ]
            },
            orders_resp={"results": []},
            balances_resp={"results": [{"token": "USDC", "size": "1000"}]},
            markets_summary_resp={"results": _expanded_option_summaries()},
            markets_resp={"results": expand_markets_v2(_v2_markets_with_option())},
            pm_config_resp=PM_CONFIG_RAW,
            account_info_resp=ACCOUNT_INFO_RAW["results"][0],
            underlying="BTC",
        ).compute_kwargs(),
        margin_methodology="portfolio_margin",
    )
    assert Decimal(hedged_pm["margin"]["imr_after"]) == Decimal(
        str(expected_after["IMR"])
    ).quantize(Decimal("0.0001"))
    assert Decimal(hedged_pm["margin"]["mmr_after"]) == Decimal(
        str(expected_after["MMR"])
    ).quantize(Decimal("0.0001"))
    assert Decimal(hedged_pm["margin"]["portfolio_delta_after"]) == Decimal(
        str(expected_after["portfolio_delta"])
    ).quantize(Decimal("0.0001"))


def test_post_fill_position_netting_and_modify_dry_run(sdk, run, capsys):
    """mgn-3: post-fill netting prevents PM fee double-counting; modify dry-run drops order_id."""
    sdk.paradex.routes[("GET", "account")] = {
        **sdk.paradex.routes[("GET", "account")],
        "account_value": "500",
        "free_collateral": "400",
    }
    sdk.paradex.routes[("GET", "account/margin")] = {
        "account": THROWAWAY_L2_ADDRESS,
        "margin_methodology": "portfolio_margin",
        "configs": [{"market": "BTC-USD-PERP", "margin_type": "CROSS"}],
    }
    sdk.paradex.routes[("GET", "positions")] = {
        "results": [
            {"market": "BTC-USD-PERP", "side": "LONG", "size": "0.10", "status": "OPEN"}
        ]
    }

    # Partial reduction: LONG 0.10 + SELL 0.04 -> netted LONG 0.06 (NOT 0.10 + 0.04!).
    assert (
        run(
            "--json",
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "sell",
            "--size",
            "0.04",
            "--price",
            "52000",
        )
        == 0
    )
    reduced = json.loads(capsys.readouterr().out)
    expected_net = compute(
        **MarginInputs.from_api_responses(
            positions_resp={
                "results": [{"market": "BTC-USD-PERP", "side": "LONG", "size": "0.06"}]
            },
            orders_resp={"results": []},
            balances_resp={"results": [{"token": "USDC", "size": "1000"}]},
            markets_summary_resp={"results": [SUMMARY_RAW]},
            markets_resp={"results": [MARKET_RAW]},
            pm_config_resp=PM_CONFIG_RAW,
            account_info_resp=ACCOUNT_INFO_RAW["results"][0],
            underlying="BTC",
        ).compute_kwargs(),
        margin_methodology="portfolio_margin",
    )
    assert Decimal(reduced["margin"]["imr_after"]) == Decimal(
        str(expected_net["IMR"])
    ).quantize(Decimal("0.0001"))
    assert Decimal(reduced["margin"]["mmr_after"]) == Decimal(
        str(expected_net["MMR"])
    ).quantize(Decimal("0.0001"))
    assert Decimal(reduced["margin"]["imr_delta"]) < 0

    # Reduce-only excess capped to 0; no opposing position emits warning.
    assert (
        run(
            "--json",
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "sell",
            "--size",
            "0.5",
            "--price",
            "52000",
            "--reduce-only",
        )
        == 0
    )
    closed = json.loads(capsys.readouterr().out)
    assert Decimal(closed["margin"]["portfolio_delta_after"]) == Decimal("0.0000")

    assert (
        run(
            "--json",
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.05",
            "--price",
            "45000",
            "--reduce-only",
        )
        == 0
    )
    no_oppose = json.loads(capsys.readouterr().out)
    assert no_oppose["reduce_only_warning"] is not None
    assert "reduce-only" in no_oppose["reduce_only_warning"].lower()

    # Negative free_collateral_after warning on oversized addition.
    assert (
        run(
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "1.0",
            "--price",
            "45000",
        )
        == 0
    )
    neg_human = capsys.readouterr().out
    assert "free collateral" in neg_human.lower() and "negative" in neg_human.lower()

    # order modify --dry-run drops target order_id from open orders before simulating post-fill.
    sdk.paradex.routes[("GET", "positions")] = {"results": []}
    sdk.paradex.routes[("GET", "orders/ord-open")] = {
        "id": "ord-open",
        "client_id": "c-open",
        "market": "BTC-USD-PERP",
        "side": "BUY",
        "type": "LIMIT",
        "size": "0.01",
        "remaining_size": "0.01",
        "price": "45000",
        "status": "OPEN",
        "instruction": "GTC",
    }
    sdk.paradex.routes[("GET", "orders")] = {
        "results": [
            {
                "id": "ord-open",
                "market": "BTC-USD-PERP",
                "side": "BUY",
                "size": "0.01",
                "remaining_size": "0.01",
                "price": "45000",
                "status": "OPEN",
            }
        ]
    }
    assert (
        run(
            "--json",
            "order",
            "modify",
            "ord-open",
            "--size",
            "0.02",
            "--price",
            "45000",
            "--instruction",
            "GTC",
            "--margin-mode",
            "cross",
            "--dry-run",
        )
        == 0
    )
    mod_dry = json.loads(capsys.readouterr().out)
    assert mod_dry["margin_status"] == "ok"
    assert mod_dry["margin_methodology"] == "cross_margin"
    expected_mod_after = compute(
        **MarginInputs.from_api_responses(
            positions_resp={
                "results": [{"market": "BTC-USD-PERP", "side": "BUY", "size": "0.02"}]
            },
            orders_resp={"results": []},  # ord-open dropped!
            balances_resp={"results": [{"token": "USDC", "size": "1000"}]},
            markets_summary_resp={"results": [SUMMARY_RAW]},
            markets_resp={"results": [MARKET_RAW]},
            account_info_resp=ACCOUNT_INFO_RAW["results"][0],
            underlying="BTC",
        ).compute_kwargs(),
        margin_methodology="cross_margin",
    )
    assert Decimal(mod_dry["margin"]["imr_after"]) == Decimal(
        str(expected_mod_after["IMR"])
    ).quantize(Decimal("0.0001"))
    # Flip position: SELL 0.15 against LONG 0.10 -> SHORT 0.05
    from paradex.margin import net_post_fill_positions

    flipped, warn = net_post_fill_positions(
        {
            "results": [
                {
                    "market": "BTC-USD-PERP",
                    "side": "LONG",
                    "size": "0.10",
                    "status": "OPEN",
                }
            ]
        },
        market="BTC-USD-PERP",
        side="sell",
        size=Decimal("0.15"),
        reduce_only=False,
    )
    assert warn is None
    assert len(flipped) == 1
    assert flipped[0]["side"] == "SHORT"
    assert Decimal(str(flipped[0]["size"])) == Decimal("0.05")


def test_margin_mode_override_and_modify_flag_guard(sdk, run, capsys):
    """mgn-4: --margin-mode overrides auto detection; modify refuses it without --dry-run."""
    # Override cross -> portfolio.
    assert (
        run(
            "--json",
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.01",
            "--price",
            "45000",
            "--margin-mode",
            "portfolio",
        )
        == 0
    )
    out_pm = json.loads(capsys.readouterr().out)
    assert out_pm["margin_status"] == "ok"
    assert out_pm["margin_methodology"] == "portfolio_margin"

    # Override portfolio -> cross succeeds even when account/margin fails.
    sdk.paradex.overrides[("GET", "account/margin")] = httpx.Response(
        503, json={"error": "DOWN", "message": "down"}
    )
    assert (
        run(
            "--json",
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.01",
            "--price",
            "45000",
            "--margin-mode",
            "cross",
        )
        == 0
    )
    out_xm = json.loads(capsys.readouterr().out)
    assert out_xm["margin_status"] == "ok"
    assert out_xm["margin_methodology"] == "cross_margin"

    # order modify refuses --margin-mode without --dry-run before calling PUT.
    assert (
        run(
            "order",
            "modify",
            "ord-open",
            "--price",
            "49500",
            "--margin-mode",
            "cross",
        )
        == 1
    )
    assert "--dry-run" in capsys.readouterr().err
    assert sdk.paradex.requests_for("PUT", "orders/ord-open") == []


def test_live_place_and_modify_skip_margin_fanout(sdk, run, capsys):
    """mgn-5: live order place and live order modify skip margin preview endpoint fan-out."""
    assert (
        run(
            "--json",
            "order",
            "place",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.01",
            "--price",
            "45000",
        )
        == 0
    )
    placed = json.loads(capsys.readouterr().out)
    assert "margin_status" not in placed
    assert "fee_status" not in placed

    sdk.paradex.requests.clear()
    assert (
        run(
            "--json",
            "order",
            "modify",
            "ord-open",
            "--price",
            "49500",
        )
        == 0
    )
    modified = json.loads(capsys.readouterr().out)
    assert "margin_status" not in modified

    forbidden = {
        "account/margin",
        "account/info",
        "system/portfolio-margin-config",
        "positions",
        "orders",
        "balance",
    }
    called = set(sdk.paradex.paths())
    assert forbidden.isdisjoint(called), called & forbidden


def test_mode_aware_limit_fee_and_mid_bps_estimates(sdk, run, capsys):
    """fee-1: mode-aware maker/taker fees, option cap/floor, and signed limit_vs_mid_bps."""
    # BBO: bid 49000 / ask 51000 -> mid 50000
    sdk.paradex.routes[("GET", "bbo/BTC-USD-PERP/interactive")] = {
        "market": "BTC-USD-PERP",
        "bid": "49000",
        "ask": "51000",
    }
    sdk.paradex.routes[("GET", "bbo/BTC-USD-PERP")] = {
        "market": "BTC-USD-PERP",
        "bid": "49000",
        "ask": "51000",
    }

    # Interactive passive buy @ 49500: -100.00 bps from mid 50000, maker fee 0.
    assert (
        run(
            "--json",
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.1",
            "--price",
            "49500",
            "--instruction",
            "GTC",
        )
        == 0
    )
    int_buy = json.loads(capsys.readouterr().out)
    assert int_buy["fee_status"] == "ok"
    assert int_buy["estimates"]["fee_role"] == "maker"
    assert int_buy["estimates"]["fee_source"] == "interactive_fee"
    assert int_buy["estimates"]["fee_rate"] == "0"
    assert Decimal(int_buy["estimates"]["estimated_fee_usdc"]) == Decimal("0.0000")
    assert int_buy["estimates"]["crosses_bbo"] is False
    assert int_buy["estimates"]["limit_vs_mid_bps"] == "-100.00"

    # Pro crossing GTC buy @ 51500: +300.00 bps, taker fee 0.0002 at ref price min(51500, 51000)=51000.
    assert (
        run(
            "--pro",
            "--json",
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.1",
            "--price",
            "51500",
            "--instruction",
            "GTC",
        )
        == 0
    )
    pro_cross = json.loads(capsys.readouterr().out)
    est = pro_cross["estimates"]
    assert est["fee_role"] == "taker"
    assert est["fee_source"] == "account_info"
    assert est["fee_rate"] == "0.0002"
    assert est["reference_price"] == "51000"
    assert Decimal(est["estimated_fee_usdc"]) == Decimal("1.0200")
    assert est["crosses_bbo"] is True
    assert est["limit_vs_mid_bps"] == "300.00"

    # Pro sell passive @ 50500: -100.00 bps from mid.
    assert (
        run(
            "--pro",
            "--json",
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "sell",
            "--size",
            "0.1",
            "--price",
            "50500",
            "--instruction",
            "POST_ONLY",
        )
        == 0
    )
    pro_sell = json.loads(capsys.readouterr().out)
    assert pro_sell["estimates"]["fee_role"] == "maker"
    assert pro_sell["estimates"]["limit_vs_mid_bps"] == "-100.00"

    # Pro fallback to api_fee when account_info.fees omits the specific rate.
    sdk.paradex.routes[("GET", "account/info")] = {
        "results": [
            {"account": THROWAWAY_L2_ADDRESS, "isolated_market": "", "fees": {}}
        ]
    }
    assert (
        run(
            "--pro",
            "--json",
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.1",
            "--price",
            "51000",
            "--instruction",
            "IOC",
        )
        == 0
    )
    pro_fallback = json.loads(capsys.readouterr().out)
    assert pro_fallback["estimates"]["fee_source"] == "api_fee"
    assert pro_fallback["estimates"]["fee_rate"] == "0.0002"

    # Option fee cap & negative maker rebate in pro mode.
    sdk.paradex.routes[("GET", "account/info")] = ACCOUNT_INFO_RAW
    sdk.paradex.routes[("GET", "markets")] = _v2_markets_with_option()
    sdk.paradex.routes[("GET", "markets/summary")] = _v2_summaries_with_option()
    sdk.paradex.routes[("GET", f"bbo/{OPT_SYMBOL}")] = {
        "market": OPT_SYMBOL,
        "bid": "10",
        "ask": "20",
    }
    # Taker: raw = 0.0003 * 50000 = 15.0; cap = 0.125 * 20 = 2.5 -> fee = 2.5 * 2 = 5.0000 USDC
    assert (
        run(
            "--pro",
            "--json",
            "order",
            "plan",
            "--market",
            OPT_SYMBOL,
            "--side",
            "buy",
            "--size",
            "2",
            "--price",
            "25",
            "--instruction",
            "IOC",
        )
        == 0
    )
    opt_taker = json.loads(capsys.readouterr().out)
    assert Decimal(opt_taker["estimates"]["estimated_fee_usdc"]) == Decimal("5.0000")
    assert opt_taker["estimates"]["fee_capped"] is True

    # Maker negative rebate: raw = -0.0001 * 50000 = -5.0; floor = -0.125 * 10 = -1.25 -> fee = -1.25 * 2 = -2.5000
    assert (
        run(
            "--pro",
            "--json",
            "order",
            "plan",
            "--market",
            OPT_SYMBOL,
            "--side",
            "buy",
            "--size",
            "2",
            "--price",
            "10",
            "--instruction",
            "POST_ONLY",
        )
        == 0
    )
    opt_maker = json.loads(capsys.readouterr().out)
    assert Decimal(opt_maker["estimates"]["estimated_fee_usdc"]) == Decimal("-2.5000")
    assert opt_maker["estimates"]["fee_capped"] is True

    # Orderbook must never be called by fee/slippage preview.
    assert not any(p.startswith("orderbook/") for p in sdk.paradex.paths())


def test_unsupported_spot_isolated_and_multi_underlying_pm(sdk, run, capsys):
    """deg-1: SPOT, isolated active markets, and multi-underlying PM report unsupported with null margin."""
    # 1. SPOT target market.
    sdk.paradex.routes[("GET", "markets")] = {"results": [SPOT_MARKET_RAW]}
    sdk.paradex.routes[("GET", "markets/summary")] = {
        "results": [{**SUMMARY_RAW, "symbol": "BTC-USD"}]
    }
    sdk.paradex.routes[("GET", "bbo/BTC-USD/interactive")] = {
        "market": "BTC-USD",
        "bid": "49000",
        "ask": "51000",
    }
    assert (
        run(
            "--json",
            "order",
            "plan",
            "--market",
            "BTC-USD",
            "--side",
            "buy",
            "--size",
            "0.1",
            "--price",
            "45000",
        )
        == 0
    )
    spot_out = json.loads(capsys.readouterr().out)
    assert spot_out["margin_status"] == "unsupported"
    assert spot_out["margin"] is None
    assert "SPOT" in spot_out["margin_error"]

    # 2. Existing SPOT position while trading PERP.
    sdk.paradex.routes[("GET", "markets")] = {"results": [MARKET_RAW, SPOT_MARKET_RAW]}
    sdk.paradex.routes[("GET", "markets/summary")] = {
        "results": [SUMMARY_RAW, {**SUMMARY_RAW, "symbol": "BTC-USD"}]
    }
    sdk.paradex.routes[("GET", "positions")] = {
        "results": [
            {"market": "BTC-USD", "side": "LONG", "size": "0.1", "status": "OPEN"}
        ]
    }
    assert (
        run(
            "--json",
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.01",
            "--price",
            "45000",
        )
        == 0
    )
    spot_pos = json.loads(capsys.readouterr().out)
    assert spot_pos["margin_status"] == "unsupported"
    assert spot_pos["margin"] is None

    # 3. Idle isolated market does NOT block BTC-USD-PERP; active isolated market DOES.
    sdk.paradex.routes[("GET", "positions")] = {"results": []}
    sdk.paradex.routes[("GET", "account/margin")] = {
        "account": THROWAWAY_L2_ADDRESS,
        "margin_methodology": "cross_margin",
        "configs": [
            {"market": "DOGE-USD-PERP", "margin_type": "ISOLATED"},
            {"market": "BTC-USD-PERP", "margin_type": "CROSS"},
        ],
    }
    assert (
        run(
            "--json",
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.01",
            "--price",
            "45000",
        )
        == 0
    )
    idle_iso = json.loads(capsys.readouterr().out)
    assert idle_iso["margin_status"] == "ok"

    sdk.paradex.routes[("GET", "account/margin")] = {
        "account": THROWAWAY_L2_ADDRESS,
        "margin_methodology": "cross_margin",
        "configs": [{"market": "BTC-USD-PERP", "margin_type": "ISOLATED"}],
    }
    assert (
        run(
            "--json",
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.01",
            "--price",
            "45000",
        )
        == 0
    )
    active_iso = json.loads(capsys.readouterr().out)
    assert active_iso["margin_status"] == "unsupported"
    assert active_iso["margin"] is None
    assert "isolated" in active_iso["margin_error"].lower()

    # 4. isolated_market set on account/info.
    sdk.paradex.routes[("GET", "account/margin")] = ACCOUNT_MARGIN_RAW
    sdk.paradex.routes[("GET", "account/info")] = {
        "results": [
            {"account": THROWAWAY_L2_ADDRESS, "isolated_market": "BTC-USD-PERP"}
        ]
    }
    assert (
        run(
            "--json",
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.01",
            "--price",
            "45000",
        )
        == 0
    )
    acct_iso = json.loads(capsys.readouterr().out)
    assert acct_iso["margin_status"] == "unsupported"
    assert acct_iso["margin"] is None

    # 5. Multi-underlying PM portfolio.
    sdk.paradex.routes[("GET", "account/info")] = ACCOUNT_INFO_RAW
    sdk.paradex.routes[("GET", "account/margin")] = {
        "account": THROWAWAY_L2_ADDRESS,
        "margin_methodology": "portfolio_margin",
        "configs": [],
    }
    sdk.paradex.routes[("GET", "markets")] = {"results": [MARKET_RAW, ETH_PERP_RAW]}
    sdk.paradex.routes[("GET", "markets/summary")] = {
        "results": [SUMMARY_RAW, ETH_SUMMARY_RAW]
    }
    sdk.paradex.routes[("GET", "positions")] = {
        "results": [
            {"market": "ETH-USD-PERP", "side": "LONG", "size": "1.0", "status": "OPEN"}
        ]
    }
    assert (
        run(
            "--json",
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.01",
            "--price",
            "45000",
        )
        == 0
    )
    multi_pm = json.loads(capsys.readouterr().out)
    assert multi_pm["margin_status"] == "unsupported"
    assert multi_pm["margin_methodology"] == "portfolio_margin"
    assert multi_pm["margin"] is None
    assert "multi-underlying" in multi_pm["margin_error"].lower()


def test_margin_and_fee_degraded_paths(sdk, run, capsys):
    """deg-2: failed or missing margin/fee inputs degrade to unavailable with null and exit 0."""
    # 1. account/margin fails in auto mode.
    sdk.paradex.overrides[("GET", "account/margin")] = httpx.Response(
        503, json={"error": "DOWN", "message": "margin down"}
    )
    assert (
        run(
            "--json",
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.01",
            "--price",
            "45000",
        )
        == 0
    )
    out = json.loads(capsys.readouterr().out)
    assert out["margin_status"] == "unavailable"
    assert out["margin"] is None
    assert out["margin_error"]
    sdk.paradex.overrides.pop(("GET", "account/margin"))

    # 2. PM config missing/failing does NOT fall back to cross_margin.
    sdk.paradex.overrides[("GET", "system/portfolio-margin-config")] = httpx.Response(
        503, json={"error": "DOWN", "message": "pm config down"}
    )
    assert (
        run(
            "--json",
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.01",
            "--price",
            "45000",
            "--margin-mode",
            "portfolio",
        )
        == 0
    )
    pm_fail = json.loads(capsys.readouterr().out)
    assert pm_fail["margin_status"] == "unavailable"
    assert pm_fail["margin_methodology"] == "portfolio_margin"
    assert pm_fail["margin"] is None
    assert pm_fail["margin_error"]
    sdk.paradex.overrides.pop(("GET", "system/portfolio-margin-config"))

    # 3. Auxiliary endpoint failures (positions, orders, balance) degrade margin cleanly.
    for path in ("positions", "orders", "balance"):
        sdk.paradex.overrides[("GET", path)] = httpx.ReadTimeout(f"{path} timed out")
        assert (
            run(
                "--json",
                "order",
                "plan",
                "--market",
                "BTC-USD-PERP",
                "--side",
                "buy",
                "--size",
                "0.01",
                "--price",
                "45000",
            )
            == 0
        )
        dep = json.loads(capsys.readouterr().out)
        assert dep["margin_status"] == "unavailable"
        assert dep["margin"] is None
        assert "timed out" in dep["margin_error"]
        sdk.paradex.overrides.pop(("GET", path))

    # 4. account/info failure in pro mode degrades fee_status to unavailable.
    sdk.paradex.overrides[("GET", "account/info")] = httpx.ReadTimeout("info down")
    assert (
        run(
            "--pro",
            "--json",
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.01",
            "--price",
            "45000",
        )
        == 0
    )
    info_fail = json.loads(capsys.readouterr().out)
    assert info_fail["fee_status"] == "unavailable"
    assert info_fail["estimates"] is None
    assert info_fail["fee_error"]
    sdk.paradex.overrides.pop(("GET", "account/info"))

    # 5. Missing fee_config invents NO 0.0005 fallback.
    market_no_fee = {k: v for k, v in MARKET_RAW.items() if k != "fee_config"}
    sdk.paradex.routes[("GET", "markets")] = {"results": [market_no_fee]}
    assert (
        run(
            "--json",
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.01",
            "--price",
            "45000",
        )
        == 0
    )
    no_fee = json.loads(capsys.readouterr().out)
    assert no_fee["fee_status"] == "unavailable"
    assert no_fee["estimates"] is None
    assert no_fee["fee_error"]
    sdk.paradex.routes[("GET", "markets")] = {"results": [MARKET_RAW]}

    # 6. Unavailable BBO: GTC fee role is unavailable and mid bps is None; POST_ONLY interactive still computes maker fee.
    sdk.paradex.overrides[("GET", "bbo/BTC-USD-PERP/interactive")] = httpx.ReadTimeout(
        "bbo down"
    )
    assert (
        run(
            "--json",
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.01",
            "--price",
            "45000",
            "--instruction",
            "GTC",
        )
        == 0
    )
    gtc_no_bbo = json.loads(capsys.readouterr().out)
    assert gtc_no_bbo["fee_status"] == "unavailable"
    assert gtc_no_bbo["estimates"] is None

    assert (
        run(
            "--json",
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.01",
            "--price",
            "45000",
            "--instruction",
            "POST_ONLY",
        )
        == 0
    )
    po_no_bbo = json.loads(capsys.readouterr().out)
    assert po_no_bbo["fee_status"] == "ok"
    assert po_no_bbo["estimates"]["fee_role"] == "maker"
    assert po_no_bbo["estimates"]["limit_vs_mid_bps"] is None
    assert po_no_bbo["estimates"]["crosses_bbo"] is None


def test_margin_preview_docs_and_spec_have_no_em_dashes():
    """cli-1: spec and updated docs obey quasi-STE with zero em-dashes."""
    paths = (
        ROOT / "docs" / "specs" / "paradex" / "order-margin-preview.md",
        ROOT / "src" / "paradex" / "README.md",
        ROOT / "docs" / "paradex" / "upstream-comparison.md",
        ROOT / "docs" / "runbooks" / "paradex-e2e.md",
    )
    for path in paths:
        assert "\u2014" not in path.read_text(encoding="utf-8"), path
    readme = (ROOT / "src" / "paradex" / "README.md").read_text(encoding="utf-8")
    assert "--margin-mode" in readme
    assert "MARGIN_MODE" in readme
