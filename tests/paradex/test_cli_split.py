"""Contract tests for the modularisation of paradex.cli behind a facade."""

from __future__ import annotations

import importlib
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

from paradex import cli
from paradex.deposit import Plan

ROOT = Path(__file__).resolve().parents[2]
EXTRACTED_MODULES = (
    "paradex.formatting",
    "paradex.cmd_auth",
    "paradex.cmd_subkeys",
    "paradex.cmd_markets",
    "paradex.cmd_orders",
    "paradex.cmd_deposit",
    "paradex.cmd_funds",
    "paradex.funds",
    "paradex.margin",
)


def test_extracted_modules_import_independently():
    """split-1: each extracted module imports cleanly on its own with no cycle."""
    for mod_name in EXTRACTED_MODULES:
        result = subprocess.run(
            [sys.executable, "-c", f"import {mod_name}"],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, f"import {mod_name} failed: {result.stderr}"

    formatting = importlib.import_module("paradex.formatting")
    cmd_auth = importlib.import_module("paradex.cmd_auth")
    cmd_subkeys = importlib.import_module("paradex.cmd_subkeys")
    cmd_markets = importlib.import_module("paradex.cmd_markets")
    cmd_orders = importlib.import_module("paradex.cmd_orders")
    cmd_deposit = importlib.import_module("paradex.cmd_deposit")

    for attr in ("Context", "Output", "format_table", "print_output"):
        assert hasattr(formatting, attr)
    for attr in (
        "cmd_auth_set",
        "cmd_auth_status",
        "cmd_auth_import",
        "cmd_auth_clear",
        "cmd_auth_migrate",
    ):
        assert hasattr(cmd_auth, attr)
    for attr in (
        "cmd_auth_subkey_list",
        "cmd_auth_subkey_show",
        "cmd_auth_subkey_create",
        "cmd_auth_subkey_rename",
        "cmd_auth_subkey_cidrs",
        "cmd_auth_subkey_revoke",
        "cmd_auth_subkey_use",
        "cmd_auth_keys",
    ):
        assert hasattr(cmd_subkeys, attr)
    for attr in (
        "cmd_markets",
        "cmd_summary",
        "cmd_bbo",
        "cmd_orderbook",
        "cmd_klines",
        "cmd_funding_data",
        "cmd_trades",
        "cmd_system",
        "cmd_options_list",
        "cmd_options_show",
    ):
        assert hasattr(cmd_markets, attr)
    for attr in (
        "cmd_account",
        "cmd_balances",
        "cmd_positions",
        "cmd_orders",
        "cmd_fills",
        "cmd_funding",
        "cmd_transfers",
        "cmd_order_plan",
        "cmd_order_place",
        "cmd_order_modify",
        "cmd_order_show",
        "cmd_order_cancel",
        "cmd_order_cancel_all",
    ):
        assert hasattr(cmd_orders, attr)
    for attr in (
        "render_plan",
        "verify_hashes",
        "cmd_deposit_plan",
        "cmd_deposit_page",
        "cmd_deposit_watch",
        "cmd_deposit_check",
        "cmd_deposit_status",
    ):
        assert hasattr(cmd_deposit, attr)

    margin_mod = importlib.import_module("paradex.margin")
    for attr in (
        "MARGIN_MODES",
        "parse_margin_mode",
        "evaluate_margin",
        "evaluate_fee_and_slippage",
        "net_post_fill_positions",
        "expand_v2_markets_and_summaries",
    ):
        assert hasattr(margin_mod, attr)

    funds_mod = importlib.import_module("paradex.funds")
    for attr in (
        "FundError",
        "parse_usdc_amount",
        "resolve_usdc_token",
        "validate_l1_recipient",
        "validate_l2_recipient",
        "execute_fund_move",
    ):
        assert hasattr(funds_mod, attr)

    cmd_funds = importlib.import_module("paradex.cmd_funds")
    for attr in (
        "register_fund_parsers",
        "cmd_withdraw_plan",
        "cmd_withdraw_submit",
        "cmd_transfer_plan",
        "cmd_transfer_submit",
        "cmd_paraclear_deposit_plan",
        "cmd_paraclear_deposit_submit",
    ):
        assert hasattr(cmd_funds, attr)


def test_cli_is_a_thin_facade_over_command_modules():
    """split-2: cli.py stays under 800 lines and delegates to cmd_* modules."""
    cli_path = ROOT / "src" / "paradex" / "cli.py"
    line_count = len(cli_path.read_text(encoding="utf-8").splitlines())
    assert line_count < 800

    assert cli.format_table.__module__ == "paradex.formatting"
    assert cli.cmd_auth_set.__module__ == "paradex.cmd_auth"
    assert cli.cmd_markets.__module__ == "paradex.cmd_markets"
    assert cli.cmd_options_list.__module__ == "paradex.cmd_markets"
    assert cli.cmd_order_place.__module__ == "paradex.cmd_orders"
    assert cli.cmd_deposit_plan.__module__ == "paradex.cmd_deposit"


def test_cli_facade_reexports_all_command_and_helper_symbols():
    """facade-1: all existing public and test-referenced symbols stay on cli."""
    expected = (
        "Context",
        "Output",
        "DEFAULT_TIMEOUT",
        "format_table",
        "format_key_values",
        "fmt_num",
        "fmt_pct",
        "fmt_ts",
        "parse_time",
        "print_output",
        "render_plan",
        "verify_hashes",
        "_build_deposit_plan",
        "_confirmations",
        "_rpc_url",
        "_default_env",
        "resolve_env",
        "require_write_permission",
        "build_parser",
        "resolve_credentials_path",
        "main",
        "make_public_client",
        "make_authenticated_client",
        "EthRpc",
        "serve_page",
        "bridge_health",
        "_sleep",
        "_time",
        "cmd_auth_set",
        "cmd_auth_status",
        "cmd_auth_import",
        "cmd_auth_clear",
        "cmd_auth_migrate",
        "cmd_auth_subkey_list",
        "cmd_auth_subkey_show",
        "cmd_auth_subkey_create",
        "cmd_auth_subkey_rename",
        "cmd_auth_subkey_cidrs",
        "cmd_auth_subkey_revoke",
        "cmd_auth_subkey_use",
        "cmd_auth_keys",
        "cmd_markets",
        "cmd_summary",
        "cmd_bbo",
        "cmd_orderbook",
        "cmd_klines",
        "cmd_funding_data",
        "cmd_trades",
        "cmd_system",
        "cmd_options_list",
        "cmd_options_show",
        "cmd_account",
        "cmd_balances",
        "cmd_positions",
        "cmd_orders",
        "cmd_fills",
        "cmd_funding",
        "cmd_transfers",
        "cmd_order_plan",
        "cmd_order_place",
        "cmd_order_modify",
        "cmd_order_show",
        "cmd_order_cancel",
        "cmd_order_cancel_all",
        "cmd_deposit_plan",
        "cmd_deposit_page",
        "cmd_deposit_watch",
        "cmd_deposit_check",
        "cmd_deposit_status",
        "cmd_withdraw_plan",
        "cmd_withdraw_submit",
        "cmd_transfer_plan",
        "cmd_transfer_submit",
        "cmd_paraclear_deposit_plan",
        "cmd_paraclear_deposit_submit",
    )
    for attr in expected:
        assert hasattr(cli, attr), f"cli missing re-exported attribute {attr!r}"


def test_monkeypatching_cli_seams_intercepts_extracted_commands(monkeypatch, tmp_path):
    """facade-2: patching seams on cli intercepts calls inside extracted modules."""
    cmd_markets = importlib.import_module("paradex.cmd_markets")
    cmd_deposit = importlib.import_module("paradex.cmd_deposit")

    ctx = cli.Context(env="testnet", credentials_path=tmp_path / "creds.json")

    class StubPublicApi:
        def fetch_system_state(self):
            return {"status": "ok"}

        def fetch_system_time(self):
            return {"server_time": 1_700_000_000_000}

    called = {"public": 0, "plan": 0}

    def fake_public(env, timeout):
        called["public"] += 1
        return StubPublicApi()

    monkeypatch.setattr(cli, "make_public_client", fake_public)
    out_sys = cmd_markets.cmd_system(ctx, SimpleNamespace(config=False))
    assert called["public"] == 1
    assert "ok" in out_sys.message

    def fake_plan(_ctx, _args):
        called["plan"] += 1
        return (
            Plan(
                l1_address="0x" + "1" * 40,
                l2_address="0x123",
                asset="eth",
                amount="0.001",
                amount_units=10**15,
                decimals=18,
                steps=(),
                warnings=(),
                blocked=None,
                observations={
                    "chain_id": 11155111,
                    "eth_balance_wei": 10**18,
                    "usdc_balance_units": 0,
                },
            ),
            "https://rpc.example",
            [],
        )

    monkeypatch.setattr(cli, "_build_deposit_plan", fake_plan)
    out_plan = cmd_deposit.cmd_deposit_plan(
        ctx,
        SimpleNamespace(amount="0.001", asset="eth", l1_address=None, allowance=None),
    )
    assert called["plan"] == 1
    assert "0.001" in out_plan.message


def test_split_spec_contains_no_em_dashes():
    """doc-1: spec obeys quasi-STE with zero em-dashes."""
    spec = (ROOT / "docs" / "specs" / "paradex" / "paradex-cli-split.md").read_text(
        encoding="utf-8"
    )
    assert "\u2014" not in spec
