import json
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import httpx
from types import SimpleNamespace

import pytest

from paradex_cli import cli
from paradex_cli import credentials as creds
from paradex_cli import orders
from paradex_cli.credentials import Credential, CredentialError
from paradex_py.api.models import AccountSummary


class FakeApi:
    """Stands in for ParadexApiClient; records calls and returns canned payloads."""

    def __init__(self, **responses):
        self.responses = responses
        self.calls = []

    def _get(self, name, params=None):
        self.calls.append((name, params))
        return self.responses[name]

    def fetch_markets(self, params=None):
        return self._get("markets", params)

    def fetch_markets_summary(self, params=None):
        return self._get("markets_summary", params)

    def fetch_bbo(self, market):
        return self._get("bbo", market)

    def fetch_orderbook(self, market, params=None):
        return self._get("orderbook", (market, params))

    def fetch_klines(self, symbol, resolution, start_at, end_at):
        return self._get("klines", (symbol, resolution, start_at, end_at))

    def fetch_system_state(self):
        return self._get("state")

    def fetch_system_time(self):
        return self._get("time")

    def fetch_system_config(self):
        return self._get("config")

    def fetch_account_summary(self):
        return self._get("account")

    def fetch_balances(self):
        return self._get("balances")

    def fetch_positions(self):
        return self._get("positions")

    def fetch_orders(self, params=None):
        return self._get("orders", params)

    def fetch_fills(self, params=None):
        return self._get("fills", params)

    def fetch_transfers(self, params=None):
        return self._get("transfers", params)

    def fetch_onboarding(self, params=None):
        return self._get("onboarding", params)

    def submit_order(self, order):
        self.calls.append(("submit_order", order))
        result = self.responses.get("submit_order")
        if isinstance(result, Exception):
            raise result
        return result

    def fetch_order(self, order_id):
        return self._get("order", order_id)

    def cancel_order(self, order_id):
        self.calls.append(("cancel_order", order_id))
        result = self.responses.get("cancel_order")
        if isinstance(result, Exception):
            raise result

    def cancel_all_orders(self, params=None):
        self.calls.append(("cancel_all_orders", params))
        result = self.responses.get("cancel_all_orders")
        if isinstance(result, Exception):
            raise result

    def modify_order(self, order_id, order):
        self.calls.append(("modify_order", (order_id, order)))
        result = self.responses.get("modify_order")
        if isinstance(result, Exception):
            raise result
        return result


class FakeClient:
    def __init__(self, api):
        self.api_client = api


@pytest.fixture
def ctx(tmp_path):
    return cli.Context(
        env="mainnet", credentials_path=tmp_path / "credentials.json", timeout=1.0
    )


def store_credentials(ctx, address="0xabc", private_key="0xdef"):
    creds.save_credential(
        ctx.credentials_path, ctx.env, Credential(address, private_key)
    )


def test_format_table_aligns_columns():
    table = cli.format_table(("A", "BB"), (("x", "1"), ("yy", "22")), right=(1,))
    assert table.splitlines() == ["A   BB", "--  --", "x    1", "yy  22"]


def test_number_and_time_formatting():
    assert cli.fmt_num("1234.5", 2) == "1,234.50"
    assert cli.fmt_num(None) == "-"
    assert cli.fmt_pct("0.05") == "5.00%"
    assert cli.fmt_pct(None) == "-"
    assert cli.fmt_ts(0) == "1970-01-01 00:00:00Z"
    assert cli.fmt_ts(None) == "-"


def test_parse_time_accepts_millis_and_iso():
    assert cli.parse_time("123", 0) == 123
    expected = int(datetime(2026, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
    assert cli.parse_time("2026-01-01T00:00:00Z", 0) == expected
    assert cli.parse_time("2026-01-01", 0) == expected
    with pytest.raises(ValueError, match="invalid time"):
        cli.parse_time("not-a-time", 0)


def test_markets_filters_by_kind_and_base(monkeypatch, ctx):
    api = FakeApi(
        markets={
            "results": [
                {
                    "symbol": "ETH-USD-PERP",
                    "asset_kind": "PERP",
                    "base_currency": "ETH",
                },
                {
                    "symbol": "BTC-USD-PERP",
                    "asset_kind": "PERP",
                    "base_currency": "BTC",
                },
                {"symbol": "BTC-USD", "asset_kind": "SPOT", "base_currency": "BTC"},
            ]
        }
    )
    monkeypatch.setattr(cli, "make_public_client", lambda env, timeout: api)

    out = cli.cmd_markets(
        ctx, SimpleNamespace(market=None, kind="PERP", base="BTC", limit=None)
    )

    assert [row[0] for row in out.rows] == ["BTC-USD-PERP"]
    assert api.calls == [("markets", None)]


def test_markets_limit(monkeypatch, ctx):
    api = FakeApi(
        markets={
            "results": [
                {"symbol": "B-USD-PERP"},
                {"symbol": "A-USD-PERP"},
            ]
        }
    )
    monkeypatch.setattr(cli, "make_public_client", lambda env, timeout: api)

    out = cli.cmd_markets(
        ctx, SimpleNamespace(market=None, kind=None, base=None, limit=1)
    )

    assert [row[0] for row in out.rows] == ["A-USD-PERP"]


def test_summary_filters_only_apply_to_all(monkeypatch, ctx):
    api = FakeApi(
        markets_summary={
            "results": [
                {
                    "symbol": "BTC-USD-PERP",
                    "mark_price": "100",
                    "bid": "99",
                    "ask": "101",
                    "last_traded_price": "100",
                    "price_change_rate_24h": "0.01",
                    "volume_24h": "1000000",
                    "open_interest": "2",
                    "funding_rate": "0.0001",
                }
            ]
        }
    )
    monkeypatch.setattr(cli, "make_public_client", lambda env, timeout: api)

    out = cli.cmd_summary(
        ctx, SimpleNamespace(market="ALL", kind="PERP", base="BTC", limit=None)
    )

    assert api.calls == [
        (
            "markets_summary",
            {"market": "ALL", "asset_kind": "PERP", "base_asset": "BTC"},
        )
    ]
    assert out.rows[0][0] == "BTC-USD-PERP"
    assert out.rows[0][5] == "1.00%"

    api.calls.clear()
    cli.cmd_summary(
        ctx, SimpleNamespace(market="BTC-USD-PERP", kind="PERP", base="BTC", limit=None)
    )
    assert api.calls == [("markets_summary", {"market": "BTC-USD-PERP"})]


def test_bbo_formats_key_values(monkeypatch, ctx):
    api = FakeApi(
        bbo={
            "market": "BTC-USD-PERP",
            "bid": "100",
            "bid_size": "1",
            "ask": "101",
            "ask_size": "2",
            "last_updated_at": 0,
            "seq_no": 7,
        }
    )
    monkeypatch.setattr(cli, "make_public_client", lambda env, timeout: api)

    out = cli.cmd_bbo(ctx, SimpleNamespace(market="BTC-USD-PERP"))

    assert "bid" in out.message and "100.0000" in out.message
    assert "1970-01-01" in out.message
    assert out.data["seq_no"] == 7


def test_orderbook_pads_bids_and_asks(monkeypatch, ctx):
    api = FakeApi(
        orderbook={
            "bids": [["100", "1"], ["99", "2"]],
            "asks": [["101", "3"]],
        }
    )
    monkeypatch.setattr(cli, "make_public_client", lambda env, timeout: api)

    out = cli.cmd_orderbook(ctx, SimpleNamespace(market="BTC-USD-PERP", depth=2))

    assert out.rows == (
        ("100.0000", "1.0000", "101.0000", "3.0000"),
        ("99.0000", "2.0000", "-", "-"),
    )
    assert api.calls == [("orderbook", ("BTC-USD-PERP/interactive", {"depth": 2}))]

    api.calls.clear()
    cli.cmd_orderbook(
        replace(ctx, auth_mode="pro"), SimpleNamespace(market="BTC-USD-PERP", depth=2)
    )
    assert api.calls == [("orderbook", ("BTC-USD-PERP", {"depth": 2}))]


def test_klines_render_rows(monkeypatch, ctx):
    api = FakeApi(klines={"results": [[0, "1", "2", "0.5", "1.5", "10"]]})
    monkeypatch.setattr(cli, "make_public_client", lambda env, timeout: api)

    out = cli.cmd_klines(
        ctx,
        SimpleNamespace(
            market="BTC-USD-PERP",
            resolution=60,
            start="0",
            end="3600000",
            days=7,
        ),
    )

    assert out.rows == (
        ("1970-01-01 00:00:00Z", "1.0000", "2.0000", "0.5000", "1.5000", "10.00"),
    )
    assert api.calls == [("klines", ("BTC-USD-PERP", "60", 0, 3_600_000))]


def test_klines_rejects_reversed_range(monkeypatch, ctx):
    api = FakeApi(klines={"results": []})
    monkeypatch.setattr(cli, "make_public_client", lambda env, timeout: api)

    with pytest.raises(ValueError, match="earlier"):
        cli.cmd_klines(
            ctx,
            SimpleNamespace(
                market="BTC-USD-PERP", resolution=60, start="2000", end="1000", days=7
            ),
        )


def test_account_summary_uses_authenticated_client(monkeypatch, ctx):
    store_credentials(ctx)
    summary = AccountSummary(
        account="0xabc",
        initial_margin_requirement="1",
        maintenance_margin_requirement="2",
        account_value="3",
        total_collateral="4",
        free_collateral="5",
        margin_cushion="6",
        settlement_asset="USDC",
        updated_at=0,
        status="OK",
        seq_no=1,
    )
    api = FakeApi(account=summary)
    monkeypatch.setattr(
        cli, "make_authenticated_client", lambda env, cred, timeout: FakeClient(api)
    )

    out = cli.cmd_account(ctx, SimpleNamespace())

    assert out.data is summary
    assert "account" in out.message
    assert "USDC" in out.message


def test_positions_default_to_open_only(monkeypatch, ctx):
    store_credentials(ctx)
    api = FakeApi(
        positions={
            "results": [
                {
                    "market": "BTC-USD-PERP",
                    "status": "OPEN",
                    "side": "LONG",
                    "size": "1",
                },
                {
                    "market": "ETH-USD-PERP",
                    "status": "CLOSED",
                    "side": "SHORT",
                    "size": "2",
                },
            ]
        }
    )
    monkeypatch.setattr(
        cli, "make_authenticated_client", lambda env, cred, timeout: FakeClient(api)
    )

    open_only = cli.cmd_positions(ctx, SimpleNamespace(market=None, all=False))
    assert [row[0] for row in open_only.rows] == ["BTC-USD-PERP"]

    everything = cli.cmd_positions(ctx, SimpleNamespace(market=None, all=True))
    assert len(everything.rows) == 2


def test_orders_are_newest_first(monkeypatch, ctx):
    store_credentials(ctx)
    api = FakeApi(
        orders={
            "results": [
                {"id": "1", "created_at": 100},
                {"id": "2", "created_at": 200},
            ]
        }
    )
    monkeypatch.setattr(
        cli, "make_authenticated_client", lambda env, cred, timeout: FakeClient(api)
    )

    out = cli.cmd_orders(ctx, SimpleNamespace(market=None))

    assert [row[0] for row in out.rows] == ["2", "1"]


def test_fills_paginate_until_limit(monkeypatch, ctx):
    store_credentials(ctx)

    class PagingApi(FakeApi):
        def fetch_fills(self, params=None):
            self.calls.append(("fills", params))
            if "cursor" not in params:
                return {"results": [{"created_at": 1, "market": "A"}], "next": "c1"}
            return {"results": [{"created_at": 2, "market": "B"}], "next": None}

    api = PagingApi()
    monkeypatch.setattr(
        cli, "make_authenticated_client", lambda env, cred, timeout: FakeClient(api)
    )

    out = cli.cmd_fills(
        ctx, SimpleNamespace(market=None, limit=5, start=None, end=None)
    )

    assert len(out.rows) == 2
    assert [call[1]["page_size"] for call in api.calls] == [5, 4]
    assert api.calls[1][1]["cursor"] == "c1"


def test_print_output_json_ignores_message(capsys):
    cli.print_output(cli.Output(data={"a": 1}, message="hello"), as_json=True)
    assert json.loads(capsys.readouterr().out) == {"a": 1}


def test_print_output_message(capsys):
    cli.print_output(cli.Output(data={"a": 1}, message="hello"), as_json=False)
    assert capsys.readouterr().out.strip() == "hello"


def test_print_output_empty_table(capsys):
    cli.print_output(cli.Output(data={}, headers=("A",), rows=()), as_json=False)
    assert capsys.readouterr().out.strip() == "No results."


def test_main_auth_set_writes_file_and_hides_key(tmp_path, capsys):
    path = tmp_path / "credentials.json"

    rc = cli.main(
        [
            "--credentials",
            str(path),
            "auth",
            "set",
            "--address",
            "0xabc",
            "--private-key",
            "0xdef",
        ]
    )

    assert rc == 0
    assert creds.load_credential(path, "mainnet") == Credential("0xabc", "0xdef")
    assert "0xdef" not in capsys.readouterr().out


def test_main_reports_missing_credentials(tmp_path, capsys):
    rc = cli.main(["--credentials", str(tmp_path / "absent.json"), "account"])

    assert rc == 1
    assert "auth set" in capsys.readouterr().err


def test_auth_status_masks_private_key(ctx):
    private_key = "0x" + "a" * 60 + "beef"
    store_credentials(ctx, private_key=private_key)

    out = cli.cmd_auth_status(ctx, SimpleNamespace(check=False))

    assert private_key not in out.message
    assert "0x…beef" in out.message
    assert out.exit_code == 0


def test_auth_status_check_failure_sets_exit_code(monkeypatch, ctx):
    store_credentials(ctx)

    class FailingClient:
        @property
        def api_client(self):
            raise RuntimeError("boom")

    monkeypatch.setattr(
        cli, "make_authenticated_client", lambda env, cred, timeout: FailingClient()
    )

    out = cli.cmd_auth_status(ctx, SimpleNamespace(check=True))

    assert out.exit_code == 1
    assert "FAILED" in out.message
    assert out.data["verified"] is False


def test_auth_clear_removes_environment(ctx):
    store_credentials(ctx)

    out = cli.cmd_auth_clear(ctx, SimpleNamespace(all=False))

    assert out.data["cleared"] is True
    assert not ctx.credentials_path.exists()


def test_parser_requires_a_command():
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args([])


# ---------------------------------------------------------------------------
# Deposits
# ---------------------------------------------------------------------------

USDC_BRIDGE = "0xE3cbE3A636AB6A754e9e41B12b09d09Ce9E53Db3"
USDC_TOKEN = "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48"
ETH_BRIDGE = "0x45B79622C095ab834b9C8dC71013ed13B39F1B8D"
L1_WALLET = "0x1111111111111111111111111111111111111111"


def deposit_config():
    return SimpleNamespace(
        l1_chain_id="1",
        paraclear_address="0x3ca9388f8d4e04adecbd7b06b9b24a33030a593522248a7bddd87afc0b61a0c",
        bridged_tokens=[
            SimpleNamespace(
                symbol="USDC",
                decimals=6,
                l1_bridge_address=USDC_BRIDGE,
                l1_token_address=USDC_TOKEN,
            ),
            SimpleNamespace(
                symbol="ETH",
                decimals=18,
                l1_bridge_address=ETH_BRIDGE,
                l1_token_address="0x0000000000000000000000000000000000455448",
            ),
        ],
    )


class FakeEthRpc:
    def __init__(
        self,
        *,
        usdc_balance=1_000_000_000,
        allowance=1_000_000_000,
        eth_balance=10**19,
        head=1000,
        receipts=None,
    ):
        self.usdc_balance = usdc_balance
        self.allowance = allowance
        self.eth_balance = eth_balance
        self.head = head
        self.receipts = receipts or {}

    def block_number(self):
        return self.head

    def call(self, method, params):
        assert method == "eth_getTransactionReceipt"
        return self.receipts.get(params[0])

    def chain_id(self):
        return 1

    def get_balance(self, address):
        return self.eth_balance

    def get_code(self, address):
        return "0x6000"

    def call_uint(self, to, data):
        if data.startswith("0x70a08231"):
            return self.usdc_balance
        if data.startswith("0xdd62ed3e"):
            return self.allowance
        raise AssertionError(data)

    def estimate_gas(self, *, sender, to, data, value=0):
        return 100_000

    def fee_data(self):
        from paradex_cli.l1 import FeeData, GWEI

        return FeeData(10 * GWEI, GWEI, 21 * GWEI, 11 * GWEI)


class FakeEthRpcContext:
    def __init__(self, rpc):
        self.rpc = rpc

    def __enter__(self):
        return self.rpc

    def __exit__(self, *exc):
        return False


def plan_args(**overrides):
    values = dict(
        l1_address=L1_WALLET,
        amount="100",
        asset="auto",
        l2_address=None,
        rpc_url=None,
        msg_fee="0.0002",
        min_eth_reserve="0.01",
        max_fee_pct=2.0,
        min_deposit=5.0,
        allowance=None,
        strict=False,
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def install_deposit_fakes(monkeypatch, rpc, config=None, price="1600"):
    summary = (
        {"results": [{"symbol": "ETH-USD-PERP", "mark_price": price}]}
        if price
        else None
    )
    api = FakeApi(config=config or deposit_config())
    if summary is not None:
        api.responses["markets_summary"] = summary
    monkeypatch.setattr(cli, "make_public_client", lambda env, timeout: FakeClient(api))
    monkeypatch.setattr(cli, "EthRpc", lambda url, timeout: FakeEthRpcContext(rpc))
    return api


def test_deposit_plan_uses_the_stored_account_and_renders_steps(monkeypatch, ctx):
    store_credentials(ctx)
    install_deposit_fakes(monkeypatch, FakeEthRpc())

    out = cli.cmd_deposit_plan(ctx, plan_args(max_fee_pct=10))

    assert out.exit_code == 0
    assert "l2 recipient   0xabc" in out.message
    assert "deposit USDC" in out.message
    assert "est. overhead" in out.message
    assert out.data["steps"][0]["to"] == USDC_BRIDGE
    assert out.data["warnings"] == []
    assert out.data["overhead_usd"] > 0


def test_deposit_plan_reports_a_blocked_plan_with_exit_1(monkeypatch, ctx):
    store_credentials(ctx)
    install_deposit_fakes(monkeypatch, FakeEthRpc(usdc_balance=0))

    out = cli.cmd_deposit_plan(ctx, plan_args())

    assert out.exit_code == 1
    assert "BLOCKED" in out.message
    assert "Swap at least" in out.message
    assert out.data["steps"] == []
    assert "deposit page" not in out.message  # nothing to sign


def test_deposit_plan_warns_when_the_l2_override_differs_from_the_store(
    monkeypatch, ctx
):
    store_credentials(ctx)
    install_deposit_fakes(monkeypatch, FakeEthRpc())

    out = cli.cmd_deposit_plan(ctx, plan_args(l2_address="0x123"))

    assert out.exit_code == 0
    assert any("does not match" in warning for warning in out.data["warnings"])


def test_deposit_status_flags_an_undeployed_account_and_lists_transfers(
    monkeypatch, ctx
):
    store_credentials(ctx)
    summary = AccountSummary(
        account="0xabc",
        initial_margin_requirement="0",
        maintenance_margin_requirement="0",
        account_value="250",
        total_collateral="250",
        free_collateral="250",
        margin_cushion="250",
        settlement_asset="USDC",
        updated_at=0,
        status="UNSPECIFIED",
        seq_no=1,
    )
    api = FakeApi(
        account=summary,
        balances={"results": [{"token": "USDC", "size": "250"}]},
        transfers={
            "results": [
                {
                    "created_at": 0,
                    "kind": "DEPOSIT",
                    "direction": "IN",
                    "token": "USDC",
                    "amount": "250",
                    "status": "COMPLETED",
                    "bridge": "STARKGATE",
                    "external_txn_hash": "0x" + "a" * 64,
                }
            ]
        },
    )
    monkeypatch.setattr(
        cli, "make_authenticated_client", lambda env, cred, timeout: FakeClient(api)
    )

    out = cli.cmd_deposit_status(ctx, SimpleNamespace(limit=5))

    assert "UNSPECIFIED" in out.message
    assert "first credit deploys it" in out.message
    assert "USDC 250.000000" in out.message
    assert "DEPOSIT" in out.message
    assert "COMPLETED" in out.message
    assert api.calls[-1] == ("transfers", {"page_size": 5})


def test_deposit_plan_warns_when_the_fee_dominates(monkeypatch, ctx):
    store_credentials(ctx)
    install_deposit_fakes(monkeypatch, FakeEthRpc())

    out = cli.cmd_deposit_plan(ctx, plan_args(amount="100", max_fee_pct=2.0))

    assert any("threshold" in warning for warning in out.data["warnings"])


def test_deposit_plan_warns_below_the_minimum_deposit(monkeypatch, ctx):
    store_credentials(ctx)
    install_deposit_fakes(monkeypatch, FakeEthRpc())

    out = cli.cmd_deposit_plan(ctx, plan_args(amount="1"))

    assert any("floor" in warning for warning in out.data["warnings"])


def test_strict_turns_a_warning_into_a_block(monkeypatch, ctx):
    store_credentials(ctx)
    install_deposit_fakes(monkeypatch, FakeEthRpc())

    out = cli.cmd_deposit_plan(ctx, plan_args(amount="1", strict=True))

    assert out.exit_code == 1
    assert out.data["blocked"].startswith("strict:")
    assert out.data["steps"] == []


def test_deposit_plan_without_a_price_skips_the_overhead_checks(monkeypatch, ctx):
    store_credentials(ctx)
    install_deposit_fakes(monkeypatch, FakeEthRpc(), price=None)

    out = cli.cmd_deposit_plan(ctx, plan_args())

    assert out.data["overhead_usd"] is None
    assert any("ETH price" in warning for warning in out.data["warnings"])


def test_deposit_page_rejects_a_blocked_plan(monkeypatch, ctx):
    store_credentials(ctx)
    install_deposit_fakes(monkeypatch, FakeEthRpc(usdc_balance=0))

    with pytest.raises(ValueError, match="blocked"):
        cli.cmd_deposit_page(ctx, plan_args())


def test_deposit_watch_detects_the_credit(monkeypatch, ctx):
    store_credentials(ctx)

    class SequencedApi(FakeApi):
        def __init__(self):
            super().__init__()
            self.sizes = ["0", "250"]
            self.index = 0

        def fetch_account_summary(self):
            return SimpleNamespace(account="0xabc", status="ACTIVE")

        def fetch_balances(self):
            size = self.sizes[min(self.index, len(self.sizes) - 1)]
            return {"results": [{"token": "USDC", "size": size}]}

        def fetch_transfers(self, params=None):
            self.index += 1
            if self.index <= 1:
                return {"results": []}
            return {"results": [{"id": "t1", "kind": "DEPOSIT"}]}

    monkeypatch.setattr(cli, "_sleep", lambda _seconds: None)
    monkeypatch.setattr(
        cli,
        "make_authenticated_client",
        lambda env, cred, timeout: FakeClient(SequencedApi()),
    )

    out = cli.cmd_deposit_watch(
        ctx, SimpleNamespace(watch_timeout=30, interval=1, limit=5)
    )

    assert out.exit_code == 0
    assert out.data["landed"] is True
    assert out.data["balances_after"] == {"USDC": "250"}
    assert "USDC 0 -> 250" in out.message


def test_deposit_watch_times_out(monkeypatch, ctx):
    store_credentials(ctx)

    class FlatApi(FakeApi):
        def fetch_account_summary(self):
            return SimpleNamespace(account="0xabc", status="UNSPECIFIED")

        def fetch_balances(self):
            return {"results": []}

        def fetch_transfers(self, params=None):
            return {"results": []}

    monkeypatch.setattr(cli, "_sleep", lambda _seconds: None)
    monkeypatch.setattr(
        cli,
        "make_authenticated_client",
        lambda env, cred, timeout: FakeClient(FlatApi()),
    )

    out = cli.cmd_deposit_watch(
        ctx, SimpleNamespace(watch_timeout=0, interval=15, limit=5)
    )

    assert out.exit_code == 1
    assert out.data["landed"] is False


def test_watch_window_does_not_clobber_the_http_timeout():
    args = cli.build_parser().parse_args(["deposit", "watch", "--watch-timeout", "5"])

    assert args.watch_timeout == 5.0
    assert args.timeout == cli.DEFAULT_TIMEOUT


def test_global_options_work_before_or_after_any_subcommand():
    parser = cli.build_parser()
    for argv in (
        ["--env", "testnet", "account"],
        ["account", "--env", "testnet"],
        ["deposit", "status", "--env", "testnet"],
        ["options", "list", "--env", "testnet"],
        ["auth", "status", "--env", "testnet"],
    ):
        assert parser.parse_args(argv).env == "testnet", argv

    json_after = parser.parse_args(["positions", "--json"])
    assert json_after.json is True
    # --env is resolved from PARADEX_ENV in main; an absent flag stays None here.
    assert cli.resolve_env(json_after.env) == cli._default_env()


def test_subcommands_do_not_reset_global_defaults():
    args = cli.build_parser().parse_args(["account"])

    assert cli.resolve_env(args.env) == cli._default_env()
    assert args.json is False
    assert args.timeout == cli.DEFAULT_TIMEOUT
    assert args.credentials is None


# ---------------------------------------------------------------------------
# Independent verification of signed transactions
# ---------------------------------------------------------------------------


class FakeReceiptRpc:
    def __init__(self, receipts, known=()):
        self.receipts = receipts
        self.known = set(known)

    def call(self, method, params):
        if method == "eth_getTransactionReceipt":
            return self.receipts.get(params[0])
        if method == "eth_getTransactionByHash":
            return {"hash": params[0]} if params[0] in self.known else None
        raise AssertionError(method)

    def close(self):
        return None


def test_verify_hashes_distinguishes_mined_from_missing():
    rpc = FakeReceiptRpc({"0x1": {"status": "0x1", "blockNumber": "0x10"}, "0x2": None})

    checks = cli.verify_hashes("http://rpc.invalid", ["0x1", "0x2"], rpc=rpc, timeout=0)

    assert checks == [
        {"hash": "0x1", "status": "mined", "block": 16},
        {"hash": "0x2", "status": "not found", "block": None},
    ]


def test_verify_hashes_flags_a_revert():
    rpc = FakeReceiptRpc({"0xbad": {"status": "0x0", "blockNumber": "0x20"}})

    checks = cli.verify_hashes("http://rpc.invalid", ["0xbad"], rpc=rpc, timeout=0)

    assert checks[0]["status"] == "reverted"
    assert checks[0]["block"] == 32


def page_args(**overrides):
    values = dict(
        out=None,
        port=None,
        no_open=True,
        page_timeout=1,
        verify_timeout=0,
    )
    values.update(overrides)
    return plan_args(**values)


def test_deposit_page_reports_confirmed_hashes(monkeypatch, ctx):
    store_credentials(ctx)
    install_deposit_fakes(monkeypatch, FakeEthRpc())
    monkeypatch.setattr(
        cli,
        "serve_page",
        lambda html, **kwargs: {
            "account": "0x1",
            "txs": [{"label": "deposit USDC", "hash": "0xok"}],
        },
    )
    monkeypatch.setattr(
        cli,
        "verify_hashes",
        lambda url, hashes, **kwargs: [{"hash": "0xok", "status": "mined", "block": 7}],
    )

    out = cli.cmd_deposit_page(ctx, page_args())

    assert out.exit_code == 0
    assert "mined" in out.message
    assert "0xok" in out.message
    assert out.data["checks"][0]["block"] == 7


def test_deposit_page_fails_when_a_hash_is_not_on_chain(monkeypatch, ctx):
    store_credentials(ctx)
    install_deposit_fakes(monkeypatch, FakeEthRpc())
    monkeypatch.setattr(
        cli,
        "serve_page",
        lambda html, **kwargs: {
            "account": "0x1",
            "txs": [{"label": "deposit USDC", "hash": "0xdead"}],
        },
    )
    monkeypatch.setattr(
        cli,
        "verify_hashes",
        lambda url, hashes, **kwargs: [
            {"hash": "0xdead", "status": "not found", "block": None}
        ],
    )

    out = cli.cmd_deposit_page(ctx, page_args())

    assert out.exit_code == 1
    assert "not found" in out.message
    assert "did not complete" in out.message


# ---------------------------------------------------------------------------
# Bridge preflight
# ---------------------------------------------------------------------------


def _health(symbol, *, honest=True):
    from paradex_cli.bridge import BridgeHealth

    return BridgeHealth(
        symbol=symbol,
        address="0x" + symbol.lower() * 20,
        has_code=True,
        identity=f"StarkWare_Starknet{'Token' if symbol == 'USDC' else 'Eth'}Bridge_2.0_5",
        amount="10" if symbol == "USDC" else "0.001",
        held_raw=1,
        held_display="1",
        cap_raw=None,
        cap_display=None,
        over_cap=None,
        simulation="ok" if honest else "rejected",
        deposit_events=0,
        scanned_blocks=100,
        notes=("something to note",),
    )


class FakeChainRpc:
    def __init__(self, chain_id=1):
        self._chain_id = chain_id

    def chain_id(self):
        return self._chain_id

    def block_number(self):
        return 100


def test_deposit_check_reports_bridges_and_exit_code(monkeypatch, ctx):
    monkeypatch.setattr(
        cli,
        "make_public_client",
        lambda env, timeout: FakeClient(FakeApi(config=deposit_config())),
    )
    monkeypatch.setattr(
        cli, "EthRpc", lambda url, timeout: FakeEthRpcContext(FakeChainRpc())
    )
    monkeypatch.setattr(
        cli,
        "bridge_health",
        lambda rpc, token, **kwargs: _health(
            token.symbol, honest=token.symbol == "ETH"
        ),
    )

    blocked = cli.cmd_deposit_check(
        ctx,
        SimpleNamespace(
            l1_address=L1_WALLET,
            usdc_amount="10",
            eth_amount="0.001",
            blocks=100,
            asset="auto",
            rpc_url=None,
        ),
    )

    assert blocked.exit_code == 1
    assert "USDC blocked" in blocked.message
    assert "ETH open" in blocked.message
    assert blocked.data["usable"] is False
    assert [c["symbol"] for c in blocked.data["checks"]] == ["USDC", "ETH"]

    allowed = cli.cmd_deposit_check(
        ctx,
        SimpleNamespace(
            l1_address=L1_WALLET,
            usdc_amount="10",
            eth_amount="0.001",
            blocks=100,
            asset="eth",
            rpc_url=None,
        ),
    )
    assert allowed.exit_code == 0


def test_deposit_check_names_the_notes_it_found(monkeypatch, ctx):
    monkeypatch.setattr(
        cli,
        "make_public_client",
        lambda env, timeout: FakeClient(FakeApi(config=deposit_config())),
    )
    monkeypatch.setattr(
        cli, "EthRpc", lambda url, timeout: FakeEthRpcContext(FakeChainRpc())
    )
    monkeypatch.setattr(
        cli, "bridge_health", lambda rpc, token, **kwargs: _health(token.symbol)
    )

    out = cli.cmd_deposit_check(
        ctx,
        SimpleNamespace(
            l1_address=None,
            usdc_amount="10",
            eth_amount="0.001",
            blocks=100,
            asset="auto",
            rpc_url=None,
        ),
    )

    assert "simulations skipped" in out.message
    assert "USDC:" in out.message and "something to note" in out.message


def test_verify_hashes_calls_a_pool_transaction_pending():
    rpc = FakeReceiptRpc({}, known=["0xpool"])

    checks = cli.verify_hashes("http://rpc.invalid", ["0xpool"], rpc=rpc, timeout=0)

    assert checks[0]["status"] == "pending"


def test_deposit_page_explains_a_dropped_transaction(monkeypatch, ctx):
    store_credentials(ctx)
    install_deposit_fakes(monkeypatch, FakeEthRpc())
    monkeypatch.setattr(
        cli,
        "serve_page",
        lambda html, **kwargs: {
            "account": "0x1",
            "txs": [{"label": "deposit USDC", "hash": "0xdead"}],
        },
    )
    monkeypatch.setattr(
        cli,
        "verify_hashes",
        lambda url, hashes, **kwargs: [
            {"hash": "0xdead", "status": "not found", "block": None}
        ],
    )

    out = cli.cmd_deposit_page(ctx, page_args())

    assert out.exit_code == 1
    assert "no gas was spent" in out.message


def test_deposit_watch_ignores_a_pending_deposit(monkeypatch, ctx):
    """AVAILABLE means the bridge has it on L1, not that L2 credited it."""
    store_credentials(ctx)

    class PendingApi(FakeApi):
        def fetch_account_summary(self):
            return SimpleNamespace(account="0xabc", status="UNSPECIFIED")

        def fetch_balances(self):
            return {"results": []}

        def fetch_transfers(self, params=None):
            return {"results": [{"id": "t1", "kind": "DEPOSIT", "status": "AVAILABLE"}]}

    monkeypatch.setattr(cli, "_sleep", lambda _seconds: None)
    monkeypatch.setattr(
        cli,
        "make_authenticated_client",
        lambda env, cred, timeout: FakeClient(PendingApi()),
    )

    out = cli.cmd_deposit_watch(
        ctx, SimpleNamespace(watch_timeout=0, interval=15, limit=5)
    )

    assert out.exit_code == 1
    assert out.data["landed"] is False
    assert "AVAILABLE" in out.message


def test_deposit_watch_ignores_preexisting_completed_deposit(monkeypatch, ctx):
    """ISS-9: an old COMPLETED deposit must not short-circuit watching a new one."""
    store_credentials(ctx)

    class PreexistingApi(FakeApi):
        def fetch_account_summary(self):
            return SimpleNamespace(account="0xabc", status="ACTIVE")

        def fetch_balances(self):
            return {"results": [{"token": "ETH", "size": "0.001"}]}

        def fetch_transfers(self, params=None):
            return {"results": [{"id": "t1", "kind": "DEPOSIT", "status": "COMPLETED"}]}

    monkeypatch.setattr(cli, "_sleep", lambda _seconds: None)
    monkeypatch.setattr(
        cli,
        "make_authenticated_client",
        lambda env, cred, timeout: FakeClient(PreexistingApi()),
    )

    out = cli.cmd_deposit_watch(
        ctx, SimpleNamespace(watch_timeout=0, interval=1, limit=5)
    )

    assert out.exit_code == 1
    assert out.data["landed"] is False
    assert "already credited" not in out.message


def test_deposit_watch_detects_new_completed_deposit_on_repeat_run(
    monkeypatch, ctx, capsys
):
    """ISS-9/ISS-10: detect new completed ID and emit stderr polling progress."""
    store_credentials(ctx)

    class RepeatDepositApi(FakeApi):
        def __init__(self):
            self.calls = 0

        def fetch_account_summary(self):
            return SimpleNamespace(account="0xabc", status="ACTIVE")

        def fetch_balances(self):
            size = "0.0011" if self.calls >= 2 else "0.001"
            return {"results": [{"token": "ETH", "size": size}]}

        def fetch_transfers(self, params=None):
            self.calls += 1
            rows = [{"id": "t1", "kind": "DEPOSIT", "status": "COMPLETED"}]
            if self.calls >= 2:
                rows.insert(0, {"id": "t2", "kind": "DEPOSIT", "status": "COMPLETED"})
            return {"results": rows}

    api = RepeatDepositApi()
    monkeypatch.setattr(cli, "_sleep", lambda _seconds: None)
    monkeypatch.setattr(
        cli,
        "make_authenticated_client",
        lambda env, cred, timeout: FakeClient(api),
    )

    out = cli.cmd_deposit_watch(
        ctx, SimpleNamespace(watch_timeout=30, interval=1, limit=5)
    )

    err = capsys.readouterr().err
    assert out.exit_code == 0
    assert out.data["landed"] is True
    assert out.data["balances_after"] == {"ETH": "0.0011"}
    assert "watching for L2 credit... attempt 1" in err


def test_deposit_status_can_show_the_l1_wallet(monkeypatch, ctx):
    store_credentials(ctx)
    summary = AccountSummary(
        account="0xabc",
        initial_margin_requirement="0",
        maintenance_margin_requirement="0",
        account_value="0",
        total_collateral="0",
        free_collateral="0",
        margin_cushion="0",
        settlement_asset="USDC",
        updated_at=0,
        status="UNSPECIFIED",
        seq_no=1,
    )
    l2 = FakeApi(account=summary, balances={"results": []}, transfers={"results": []})
    monkeypatch.setattr(
        cli, "make_authenticated_client", lambda env, cred, timeout: FakeClient(l2)
    )
    monkeypatch.setattr(
        cli,
        "make_public_client",
        lambda env, timeout: FakeClient(FakeApi(config=deposit_config())),
    )
    monkeypatch.setattr(
        cli, "EthRpc", lambda url, timeout: FakeEthRpcContext(FakeEthRpc())
    )

    out = cli.cmd_deposit_status(
        ctx, SimpleNamespace(limit=5, l1_address=L1_WALLET, rpc_url=None)
    )

    assert "l1 eth    " in out.message or "l1 eth " in out.message
    assert "l1 usdc" in out.message
    assert "l1 allowance" in out.message
    assert [item["name"] for item in out.data["l1"]][:2] == ["l1 wallet", "l1 eth"]


def test_deposit_status_skips_l1_without_an_address(monkeypatch, ctx):
    store_credentials(ctx)
    summary = AccountSummary(
        account="0xabc",
        initial_margin_requirement="0",
        maintenance_margin_requirement="0",
        account_value="0",
        total_collateral="0",
        free_collateral="0",
        margin_cushion="0",
        settlement_asset="USDC",
        updated_at=0,
        status="UNSPECIFIED",
        seq_no=1,
    )
    api = FakeApi(account=summary, balances={"results": []}, transfers={"results": []})
    monkeypatch.setattr(
        cli, "make_authenticated_client", lambda env, cred, timeout: FakeClient(api)
    )

    out = cli.cmd_deposit_status(ctx, SimpleNamespace(limit=5))

    assert "l1 " not in out.message
    assert out.data["l1"] == []


def test_deposit_watch_survives_transient_api_errors(monkeypatch, ctx):
    store_credentials(ctx)

    class FlakyApi(FakeApi):
        def __init__(self):
            super().__init__()
            self.summary_calls = 0
            self.balance_calls = 0

        def fetch_account_summary(self):
            self.summary_calls += 1
            if self.summary_calls in (2, 3):
                raise httpx.ReadTimeout("read operation timed out")
            return SimpleNamespace(account="0xabc", status="ACTIVE")

        def fetch_balances(self):
            self.balance_calls += 1
            size = "0" if self.balance_calls <= 2 else "250"
            return {"results": [{"token": "USDC", "size": size}]}

        def fetch_transfers(self, params=None):
            return {"results": []}

    monkeypatch.setattr(cli, "_sleep", lambda _seconds: None)
    monkeypatch.setattr(
        cli,
        "make_authenticated_client",
        lambda env, cred, timeout: FakeClient(FlakyApi()),
    )

    out = cli.cmd_deposit_watch(
        ctx, SimpleNamespace(watch_timeout=60, interval=15, limit=5)
    )

    assert out.exit_code == 0
    assert out.data["landed"] is True
    assert out.data["balances_after"] == {"USDC": "250"}


def test_deposit_watch_gives_up_after_persistent_errors(monkeypatch, ctx):
    store_credentials(ctx)

    class BrokenApi(FakeApi):
        def __init__(self):
            super().__init__()
            self.calls = 0

        def fetch_account_summary(self):
            self.calls += 1
            if self.calls > 1:
                raise httpx.ReadTimeout("read operation timed out")
            return SimpleNamespace(account="0xabc", status="ACTIVE")

        def fetch_balances(self):
            return {"results": []}

        def fetch_transfers(self, params=None):
            return {"results": []}

    monkeypatch.setattr(cli, "_sleep", lambda _seconds: None)
    monkeypatch.setattr(
        cli,
        "make_authenticated_client",
        lambda env, cred, timeout: FakeClient(BrokenApi()),
    )

    with pytest.raises(httpx.ReadTimeout):
        cli.cmd_deposit_watch(
            ctx, SimpleNamespace(watch_timeout=600, interval=15, limit=5)
        )


def test_deposit_status_reports_l1_confirmations_and_message_nonce(monkeypatch, ctx):
    from paradex_cli.l1 import TOPIC_LOG_MESSAGE_TO_L2

    store_credentials(ctx)

    def word(value):
        return f"{value:064x}"

    mined_at = 988
    receipt = {
        "blockNumber": hex(mined_at),
        "logs": [
            {
                "topics": [TOPIC_LOG_MESSAGE_TO_L2],
                # [payloadOffset, nonce, fee, length]
                "data": "0x"
                + word(0x60)
                + word(34474)
                + word(200_000_000_000_000)
                + word(0),
            }
        ],
    }

    summary = AccountSummary(
        account="0xabc",
        initial_margin_requirement="0",
        maintenance_margin_requirement="0",
        account_value="0",
        total_collateral="0",
        free_collateral="0",
        margin_cushion="0",
        settlement_asset="USDC",
        updated_at=0,
        status="UNSPECIFIED",
        seq_no=1,
    )
    api = FakeApi(
        account=summary,
        balances={"results": []},
        transfers={
            "results": [
                {
                    "id": "t1",
                    "kind": "DEPOSIT",
                    "status": "AVAILABLE",
                    "token": "USDC",
                    "amount": "10",
                    "external_txn_hash": "0xl1tx",
                }
            ]
        },
    )
    monkeypatch.setattr(
        cli, "make_authenticated_client", lambda env, cred, timeout: FakeClient(api)
    )
    monkeypatch.setattr(
        cli,
        "make_public_client",
        lambda env, timeout: FakeClient(FakeApi(config=deposit_config())),
    )
    monkeypatch.setattr(
        cli,
        "EthRpc",
        lambda url, timeout: FakeEthRpcContext(
            FakeEthRpc(head=1000, receipts={"0xl1tx": receipt})
        ),
    )

    out = cli.cmd_deposit_status(
        ctx, SimpleNamespace(limit=5, l1_address=L1_WALLET, rpc_url=None)
    )

    assert "L1 CONF" in out.message and "MSG NONCE" in out.message
    assert "34474" in out.message
    assert out.data["l1_transfers"]["0xl1tx"]["confirmations"] == 13
    assert out.data["l1_transfers"]["0xl1tx"]["message_nonce"] == 34474


def test_deposit_status_survives_an_unreachable_rpc(monkeypatch, ctx):
    store_credentials(ctx)

    class BrokenRpc:
        def get_balance(self, address):
            raise httpx.ConnectError(
                "no route", request=httpx.Request("POST", "http://x")
            )

        def block_number(self):
            raise httpx.ConnectError(
                "no route", request=httpx.Request("POST", "http://x")
            )

    summary = AccountSummary(
        account="0xabc",
        initial_margin_requirement="0",
        maintenance_margin_requirement="0",
        account_value="0",
        total_collateral="0",
        free_collateral="0",
        margin_cushion="0",
        settlement_asset="USDC",
        updated_at=0,
        status="UNSPECIFIED",
        seq_no=1,
    )
    api = FakeApi(
        account=summary,
        balances={"results": []},
        transfers={
            "results": [
                {
                    "id": "t1",
                    "kind": "DEPOSIT",
                    "status": "AVAILABLE",
                    "token": "USDC",
                    "amount": "10",
                    "external_txn_hash": "0xl1tx",
                }
            ]
        },
    )
    monkeypatch.setattr(
        cli, "make_authenticated_client", lambda env, cred, timeout: FakeClient(api)
    )
    monkeypatch.setattr(
        cli,
        "make_public_client",
        lambda env, timeout: FakeClient(FakeApi(config=deposit_config())),
    )
    monkeypatch.setattr(
        cli, "EthRpc", lambda url, timeout: FakeEthRpcContext(BrokenRpc())
    )

    out = cli.cmd_deposit_status(
        ctx, SimpleNamespace(limit=5, l1_address=L1_WALLET, rpc_url=None)
    )

    assert out.exit_code == 0
    assert "L1 detail unavailable" in out.message
    assert "DEPOSIT" in out.message


def test_deposit_plan_can_set_a_standing_allowance(monkeypatch, ctx):
    store_credentials(ctx)
    install_deposit_fakes(monkeypatch, FakeEthRpc(allowance=0))

    out = cli.cmd_deposit_plan(
        ctx, plan_args(amount="1.1", allowance="15", max_fee_pct=50)
    )

    assert "approve target 15 USDC" in out.message
    approve = [s for s in out.data["steps"] if s["function"] == "approve"][0]
    assert int(approve["data"][-64:], 16) == 15_000_000


# ---------------------------------------------------------------------------
# Unified credential store
# ---------------------------------------------------------------------------


def test_auth_import_moves_a_dotenv_file_into_the_store(tmp_path, capsys):
    source = tmp_path / ".env.testnet"
    source.write_text(
        "L1_eth_address=0x0F2598F9Ba9a44A5782cA23B6b15A2535C9Cb218\n"
        "L2_paradex_address=0x484b812c\n"
        "L2_paradex_key=0xdeadbeef\n"
    )
    source.chmod(0o664)
    path = tmp_path / "credentials.json"

    rc = cli.main(
        [
            "--env",
            "testnet",
            "--credentials",
            str(path),
            "auth",
            "import",
            "--from",
            str(source),
        ]
    )

    out = capsys.readouterr().out
    assert rc == 0
    loaded = creds.load_credential(path, "testnet")
    assert loaded.l2_address == "0x484b812c"
    assert loaded.l1_address == "0x0F2598F9Ba9a44A5782cA23B6b15A2535C9Cb218"
    assert path.stat().st_mode & 0o777 == 0o600
    assert "mode -rw-rw-r--" in out  # warns about the readable source file
    assert "0xdeadbeef" not in out  # never prints the key


def test_auth_status_reports_the_l1_address(tmp_path, capsys):
    path = tmp_path / "credentials.json"
    creds.save_credential(path, "testnet", Credential("0xabc", "0xdef", L1_WALLET))

    rc = cli.main(["--env", "testnet", "--credentials", str(path), "auth", "status"])

    out = capsys.readouterr().out
    assert rc == 0
    assert "l1_address" in out and L1_WALLET in out


def test_plan_defaults_the_l1_address_from_the_store(monkeypatch, ctx):
    creds.save_credential(
        ctx.credentials_path, ctx.env, Credential("0xabc", "0xdef", L1_WALLET)
    )
    install_deposit_fakes(monkeypatch, FakeEthRpc())

    out = cli.cmd_deposit_plan(ctx, plan_args(l1_address=None, max_fee_pct=50))

    assert L1_WALLET.lower() in out.message


def test_plan_requires_an_l1_address_when_the_store_has_none(monkeypatch, ctx):
    store_credentials(ctx)  # no l1_address
    install_deposit_fakes(monkeypatch, FakeEthRpc())

    with pytest.raises(CredentialError, match="no L1 address"):
        cli.cmd_deposit_plan(ctx, plan_args(l1_address=None))


def test_auth_import_merges_an_l1_only_file(tmp_path, capsys):
    path = tmp_path / "credentials.json"
    creds.save_credential(path, "mainnet", Credential("0x4079", "0xdead"))
    source = tmp_path / ".env"
    source.write_text(
        "L1_metamask_eth_address=0x0e0D537566d706353Dcb98Ce9E8706f25A7bd24b\n"
    )

    rc = cli.main(["--credentials", str(path), "auth", "import", "--from", str(source)])

    assert rc == 0
    loaded = creds.load_credential(path, "mainnet")
    assert loaded.l2_address == "0x4079"  # kept from the store
    assert loaded.l2_private_key == "0xdead"
    assert loaded.l1_address == "0x0e0D537566d706353Dcb98Ce9E8706f25A7bd24b"
    assert "fields found:   l1_address" in capsys.readouterr().out


def test_auth_import_needs_a_stored_credential_to_merge_into(tmp_path, capsys):
    path = tmp_path / "credentials.json"
    source = tmp_path / ".env"
    source.write_text("L1_eth_address=0x0F2598F9Ba9a44A5782cA23B6b15A2535C9Cb218\n")

    rc = cli.main(["--credentials", str(path), "auth", "import", "--from", str(source)])

    assert rc == 1
    assert "no stored mainnet credential to merge with" in capsys.readouterr().err


def test_deposit_check_reports_a_chain_mismatch(monkeypatch, ctx):
    config = deposit_config()
    config.l1_chain_id = "11155111"  # testnet config against a mainnet RPC
    monkeypatch.setattr(
        cli,
        "make_public_client",
        lambda env, timeout: FakeClient(FakeApi(config=config)),
    )
    monkeypatch.setattr(
        cli, "EthRpc", lambda url, timeout: FakeEthRpcContext(FakeChainRpc(chain_id=1))
    )

    with pytest.raises(
        ValueError, match="RPC is on chain 1 but mainnet uses chain 11155111"
    ):
        cli.cmd_deposit_check(
            ctx,
            SimpleNamespace(
                l1_address=None,
                usdc_amount="10",
                eth_amount="0.001",
                blocks=100,
                asset="auto",
                rpc_url=None,
            ),
        )


def test_l1_rpc_defaults_follow_the_environment():
    mainnet = cli.Context(env="mainnet", credentials_path=Path("/tmp/x"))
    testnet = cli.Context(env="testnet", credentials_path=Path("/tmp/x"))

    assert "sepolia" not in cli._rpc_url(mainnet)
    assert "sepolia" in cli._rpc_url(testnet)
    assert cli._rpc_url(testnet, "https://example.invalid") == "https://example.invalid"


def test_plan_says_how_to_sign_it(monkeypatch, ctx):
    store_credentials(ctx)
    install_deposit_fakes(monkeypatch, FakeEthRpc())

    out = cli.cmd_deposit_plan(
        ctx, plan_args(amount="1.1", asset="eth", allowance="15", max_fee_pct=50)
    )

    assert "plan only: nothing is signed" in out.message
    assert "deposit page" in out.message
    assert "--amount 1.1" in out.message
    assert "--asset eth" in out.message
    assert "--allowance 15" in out.message


def test_page_port_is_distinct_per_environment(monkeypatch, ctx):
    creds.save_credential(ctx.credentials_path, "mainnet", Credential("0xabc", "0xdef"))
    creds.save_credential(ctx.credentials_path, "testnet", Credential("0xabc", "0xdef"))
    install_deposit_fakes(monkeypatch, FakeEthRpc())
    seen = {}

    def capture(html, **kwargs):
        seen.update(kwargs)
        return {"account": "0x1", "txs": [{"label": "deposit USDC", "hash": "0xok"}]}

    monkeypatch.setattr(cli, "serve_page", capture)
    monkeypatch.setattr(
        cli,
        "verify_hashes",
        lambda url, hashes, **kwargs: [{"hash": "0xok", "status": "mined", "block": 1}],
    )

    cli.cmd_deposit_page(ctx, page_args())
    assert seen["port"] == 8765  # mainnet
    assert "mainnet" in seen["label"]

    testnet = replace(ctx, env="testnet")
    cli.cmd_deposit_page(testnet, page_args())
    assert seen["port"] == 8865  # testnet
    assert "testnet" in seen["label"]

    cli.cmd_deposit_page(ctx, page_args(port=9999))
    assert seen["port"] == 9999  # explicit wins


def test_deposit_watch_detects_a_non_usdc_credit(monkeypatch, ctx):
    """An ETH credit, or a bare deployment, must not be invisible."""
    store_credentials(ctx)

    class EthApi(FakeApi):
        def __init__(self):
            super().__init__()
            self.rounds = 0

        def fetch_account_summary(self):
            return SimpleNamespace(
                account="0xabc", status="UNSPECIFIED" if self.rounds < 1 else "ACTIVE"
            )

        def fetch_balances(self):
            if self.rounds < 1:
                return {"results": []}
            return {"results": [{"token": "ETH", "size": "0.001"}]}

        def fetch_transfers(self, params=None):
            self.rounds += 1
            return {"results": []}

    monkeypatch.setattr(cli, "_sleep", lambda _seconds: None)
    monkeypatch.setattr(
        cli,
        "make_authenticated_client",
        lambda env, cred, timeout: FakeClient(EthApi()),
    )

    out = cli.cmd_deposit_watch(
        ctx, SimpleNamespace(watch_timeout=30, interval=1, limit=5)
    )

    assert out.exit_code == 0
    assert out.data["landed"] is True
    assert out.data["balances_after"] == {"ETH": "0.001"}
    assert out.data["status_after"] == "ACTIVE"


def test_deposit_watch_reports_a_deployment_with_no_balance(monkeypatch, ctx):
    store_credentials(ctx)

    class DeployOnlyApi(FakeApi):
        def __init__(self):
            super().__init__()
            self.rounds = 0

        def fetch_account_summary(self):
            return SimpleNamespace(
                account="0xabc", status="UNSPECIFIED" if self.rounds < 1 else "ACTIVE"
            )

        def fetch_balances(self):
            return {"results": []}

        def fetch_transfers(self, params=None):
            self.rounds += 1
            return {"results": []}

    monkeypatch.setattr(cli, "_sleep", lambda _seconds: None)
    monkeypatch.setattr(
        cli,
        "make_authenticated_client",
        lambda env, cred, timeout: FakeClient(DeployOnlyApi()),
    )

    out = cli.cmd_deposit_watch(
        ctx, SimpleNamespace(watch_timeout=30, interval=1, limit=5)
    )

    assert out.data["landed"] is True
    assert "unchanged" in out.message


# ---------------------------------------------------------------------------
# Option discovery
# ---------------------------------------------------------------------------

OPTION_MARKETS = {
    "results": [
        {
            "symbol": "BTC-USD-11DEC26-55000-C",
            "asset_kind": "OPTION",
            "base_currency": "BTC",
            "quote_currency": "USD",
            "option_type": "CALL",
            "strike_price": 55000,
            "expiry_at": 1796976000000,
            "price_tick_size": "0.01",
            "order_size_increment": "0.001",
            "min_notional": "20",
            "position_limit": "50",
            "settlement_currency": "USDC",
        },
        {
            "symbol": "BTC-USD-11DEC26-55000-P",
            "asset_kind": "OPTION",
            "base_currency": "BTC",
            "quote_currency": "USD",
            "option_type": "PUT",
            "strike_price": 55000,
            "expiry_at": 1796976000000,
            "price_tick_size": "0.01",
            "order_size_increment": "0.001",
            "min_notional": "20",
            "position_limit": "50",
            "settlement_currency": "USDC",
        },
        {"symbol": "BTC-USD-PERP", "asset_kind": "PERP", "base_currency": "BTC"},
    ]
}


def option_list_args(**overrides):
    values = dict(
        underlying=None,
        type=None,
        expiry=None,
        min_dte=None,
        max_dte=None,
        strike=None,
        sort="expiry",
        limit=40,
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def test_options_list_filters_and_renders(monkeypatch, ctx):
    api = FakeApi(markets=OPTION_MARKETS)
    monkeypatch.setattr(cli, "make_public_client", lambda env, timeout: FakeClient(api))

    out = cli.cmd_options_list(ctx, option_list_args(underlying="BTC", type="C"))

    assert out.exit_code == 0
    assert "BTC-USD-11DEC26-55000-C" in out.message
    assert "BTC-USD-11DEC26-55000-P" not in out.message
    assert "1 matching of 2 option markets" in out.message
    assert "options show SYMBOL" in out.message
    assert [row["symbol"] for row in out.data["results"]] == ["BTC-USD-11DEC26-55000-C"]
    assert out.data["results"][0]["expiry_date"] == "2026-12-11"


def test_options_list_handles_no_matches(monkeypatch, ctx):
    monkeypatch.setattr(
        cli,
        "make_public_client",
        lambda env, timeout: FakeClient(FakeApi(markets=OPTION_MARKETS)),
    )

    out = cli.cmd_options_list(ctx, option_list_args(underlying="DOGE"))

    assert out.exit_code == 0
    assert "No options matched" in out.message
    assert out.data["results"] == []


def test_options_list_says_when_truncated(monkeypatch, ctx):
    monkeypatch.setattr(
        cli,
        "make_public_client",
        lambda env, timeout: FakeClient(FakeApi(markets=OPTION_MARKETS)),
    )

    out = cli.cmd_options_list(ctx, option_list_args(limit=1))

    assert "showing 1 of 2" in out.message


def test_options_show_renders_greeks_and_an_empty_book(monkeypatch, ctx):
    summary = {
        "results": [
            {
                "symbol": "BTC-USD-11DEC26-55000-C",
                "mark_price": "5808.30",
                "mark_iv": "0.59204",
                "bid": "",
                "ask": "",
                "open_interest": "0",
                "volume_24h": "0",
                "underlying_price": "59780.01",
                "greeks": {
                    "delta": "0.7646",
                    "gamma": "0.000041",
                    "vega": "38.98",
                    "theta": "-68.86",
                },
            }
        ]
    }
    api = FakeApi(markets=OPTION_MARKETS, markets_summary=summary)
    monkeypatch.setattr(cli, "make_public_client", lambda env, timeout: FakeClient(api))

    out = cli.cmd_options_show(ctx, SimpleNamespace(symbol="btc-usd-11dec26-55000-c"))

    assert "CALL" in out.message
    assert "no book (mark/IV only)" in out.message
    assert "greek delta" in out.message and "0.764600" in out.message
    assert "59.20%" in out.message  # IV shown as a percentage
    assert out.data["summary"]["mark_price"] == "5808.30"


def test_options_show_rejects_an_unknown_symbol(monkeypatch, ctx):
    monkeypatch.setattr(
        cli,
        "make_public_client",
        lambda env, timeout: FakeClient(FakeApi(markets=OPTION_MARKETS)),
    )

    with pytest.raises(ValueError, match="no option market"):
        cli.cmd_options_show(ctx, SimpleNamespace(symbol="BTC-USD-11DEC26-1-C"))


def test_options_show_rejects_a_perp_symbol(monkeypatch, ctx):
    monkeypatch.setattr(
        cli,
        "make_public_client",
        lambda env, timeout: FakeClient(FakeApi(markets=OPTION_MARKETS)),
    )

    with pytest.raises(ValueError, match="no option market"):
        cli.cmd_options_show(ctx, SimpleNamespace(symbol="BTC-USD-PERP"))


# ---------------------------------------------------------------------------
# Mainnet write guard
# ---------------------------------------------------------------------------


def _write_args(**overrides):
    values = {"writes": True, "allow_mainnet": False}
    values.update(overrides)
    return SimpleNamespace(**values)


def _ctx(env):
    return cli.Context(env=env, credentials_path=Path("/tmp/x"), timeout=1.0)


def test_write_on_mainnet_is_refused_without_the_flag():
    """guard-1: the guard raises, naming the flag, before anything runs."""
    with pytest.raises(ValueError, match="--allow-mainnet"):
        cli.require_write_permission(_ctx("mainnet"), _write_args())


def test_allow_mainnet_permits_the_write():
    """guard-2: with the flag the guard does not block."""
    assert (
        cli.require_write_permission(_ctx("mainnet"), _write_args(allow_mainnet=True))
        is None
    )


def test_testnet_writes_need_no_flag():
    """guard-3: testnet is unguarded."""
    assert cli.require_write_permission(_ctx("testnet"), _write_args()) is None


def test_read_commands_are_not_guarded():
    """guard-4: a mainnet read, or a command that never marked itself, is fine."""
    ctx = _ctx("mainnet")
    assert cli.require_write_permission(ctx, SimpleNamespace(writes=False)) is None
    assert cli.require_write_permission(ctx, SimpleNamespace()) is None


def test_deposit_page_is_guarded_before_any_plan_or_page(monkeypatch, tmp_path, capsys):
    """guard-1/guard-5: refused on mainnet before a plan is built or a page served."""

    def forbidden(*_args, **_kwargs):
        raise AssertionError("the guard must refuse before any plan or page")

    monkeypatch.setattr(cli, "_build_deposit_plan", forbidden)
    monkeypatch.setattr(cli, "serve_page", forbidden)

    rc = cli.main(
        [
            "--credentials",
            str(tmp_path / "credentials.json"),
            "deposit",
            "page",
            "--amount",
            "1",
        ]
    )

    assert rc == 1
    err = capsys.readouterr().err
    assert "allow-mainnet" in err


def test_allow_mainnet_flag_is_accepted_after_the_subcommand():
    """The flag is on the write command itself, wherever it is written."""
    args = cli.build_parser().parse_args(
        ["deposit", "page", "--amount", "1", "--allow-mainnet"]
    )

    assert args.allow_mainnet is True
    assert args.writes is True


def test_testnet_deposit_page_reaches_planning(monkeypatch, tmp_path, capsys):
    """guard-3 at the CLI: a testnet write is not stopped by the guard."""

    def reached_planning(*_args, **_kwargs):
        raise ValueError("reached planning")

    monkeypatch.setattr(cli, "_build_deposit_plan", reached_planning)

    rc = cli.main(
        [
            "--env",
            "testnet",
            "--credentials",
            str(tmp_path / "credentials.json"),
            "deposit",
            "page",
            "--amount",
            "1",
        ]
    )

    assert rc == 1
    assert "reached planning" in capsys.readouterr().err


def test_read_command_on_mainnet_is_not_guarded(monkeypatch, tmp_path, capsys):
    """guard-4 at the CLI: a mainnet read runs, with no --allow-mainnet."""
    creds.save_credential(
        tmp_path / "credentials.json", "mainnet", Credential("0xabc", "0xdef")
    )
    summary = AccountSummary(
        account="0xabc",
        initial_margin_requirement="0",
        maintenance_margin_requirement="0",
        account_value="5",
        total_collateral="5",
        free_collateral="5",
        margin_cushion="0",
        settlement_asset="USDC",
        updated_at=0,
        status="ACTIVE",
        seq_no=1,
    )
    monkeypatch.setattr(
        cli,
        "make_authenticated_client",
        lambda env, credential, timeout: FakeClient(FakeApi(account=summary)),
    )

    rc = cli.main(["--credentials", str(tmp_path / "credentials.json"), "account"])

    assert rc == 0
    assert "allow-mainnet" not in capsys.readouterr().err


# ---------------------------------------------------------------------------
# `auth migrate` command surface
# ---------------------------------------------------------------------------


def test_auth_migrate_renames_a_v1_store(tmp_path, capsys):
    path = tmp_path / "credentials.json"
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "environments": {
                    "prod": {"l2_address": "0x1", "l2_private_key": "0x2"}
                },
            }
        ),
        encoding="utf-8",
    )

    rc = cli.main(["--credentials", str(path), "auth", "migrate"])

    assert rc == 0
    assert "prod -> mainnet" in capsys.readouterr().out
    assert creds.load_credential(path, "mainnet").l2_address == "0x1"


def test_auth_migrate_dry_run_reports_without_writing(tmp_path, capsys):
    path = tmp_path / "credentials.json"
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "environments": {
                    "prod": {"l2_address": "0x1", "l2_private_key": "0x2"}
                },
            }
        ),
        encoding="utf-8",
    )
    before = path.read_text(encoding="utf-8")

    rc = cli.main(["--credentials", str(path), "auth", "migrate", "--dry-run"])

    assert rc == 0
    assert "dry run" in capsys.readouterr().out
    assert path.read_text(encoding="utf-8") == before


def test_any_command_reports_a_v1_store_and_points_at_migrate(tmp_path, capsys):
    path = tmp_path / "credentials.json"
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "environments": {
                    "prod": {"l2_address": "0x1", "l2_private_key": "0x2"}
                },
            }
        ),
        encoding="utf-8",
    )

    rc = cli.main(["--credentials", str(path), "auth", "status"])

    assert rc == 1
    assert "auth migrate" in capsys.readouterr().err


def test_readme_documents_naming_migration_and_guard():
    """doc-1: the vocabulary choice, the migration and the guard are documented."""
    readme = (
        Path(__file__).resolve().parents[2] / "src" / "paradex_cli" / "README.md"
    ).read_text(encoding="utf-8")

    assert "mainnet" in readme
    # the choice is explained, including why Paradex and Ethereum disagree
    assert "prod" in readme and "Ethereum" in readme
    assert "auth migrate" in readme
    assert "--allow-mainnet" in readme


# ---------------------------------------------------------------------------
# Order lifecycle — the first write capability
# ---------------------------------------------------------------------------


ORDER_ACCOUNT = AccountSummary(
    account="0xabc",
    initial_margin_requirement="0",
    maintenance_margin_requirement="0",
    account_value="1000",
    total_collateral="1000",
    free_collateral="900",
    margin_cushion="0",
    settlement_asset="USDC",
    updated_at=0,
    status="ACTIVE",
    seq_no=1,
)


def order_market(symbol="BTC-USD-PERP", **overrides):
    values = dict(
        symbol=symbol,
        order_size_increment="0.001",
        price_tick_size="0.1",
        min_notional="10",
    )
    values.update(overrides)
    return values


def order_api(**overrides):
    responses = dict(
        markets={"results": [order_market()]},
        markets_summary={
            "results": [{"symbol": "BTC-USD-PERP", "mark_price": "50000.0"}]
        },
        account=ORDER_ACCOUNT,
        submit_order={"id": "ord-1", "status": "OPEN"},
        order={
            "id": "ord-1",
            "market": "BTC-USD-PERP",
            "side": "BUY",
            "type": "LIMIT",
            "size": "0.01",
            "remaining_size": "0.01",
            "price": "50000",
            "status": "OPEN",
            "instruction": "GTC",
        },
        onboarding={
            "address": "0xabc"
        },  # the key resolves to the account -> main signer
    )
    responses.update(overrides)
    return FakeApi(**responses)


def order_args(**overrides):
    values = dict(
        market="BTC-USD-PERP",
        side="buy",
        size="0.01",
        price="50000",
        type="limit",
        client_id=None,
        reduce_only=False,
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def install_order_client(monkeypatch, api):
    monkeypatch.setattr(
        cli,
        "make_authenticated_client",
        lambda env, credential, timeout: FakeClient(api),
    )


def order_argv(ctx, *args, env=None, allow_mainnet=False):
    argv = [
        "--env",
        env or ctx.env,
        "--credentials",
        str(ctx.credentials_path),
        "order",
        *args,
    ]
    if allow_mainnet:
        argv.append("--allow-mainnet")
    return argv


def test_plan_never_submits(monkeypatch, ctx):
    """cli-1: plan prints the preview and never submits."""
    store_credentials(ctx)
    api = order_api()
    install_order_client(monkeypatch, api)

    out = cli.cmd_order_plan(ctx, order_args())

    assert out.exit_code == 0
    assert "plan only" in out.message
    assert "0.01" in out.message and "50000" in out.message
    assert all(call[0] != "submit_order" for call in api.calls)
    assert out.data["notional"] == "500.00"


def test_place_submits_once_and_reports_the_result(monkeypatch, ctx):
    """cli-2: exactly one submit, with id, status and client id reported."""
    store_credentials(ctx)
    api = order_api()
    install_order_client(monkeypatch, api)

    out = cli.cmd_order_place(ctx, order_args())

    submits = [call for call in api.calls if call[0] == "submit_order"]
    assert len(submits) == 1
    assert "ord-1" in out.message and "OPEN" in out.message
    assert out.data["client_id"] in out.message
    assert submits[0][1].client_id == out.data["client_id"]


def test_plan_and_place_validate_identically(monkeypatch, ctx):
    """cli-3: the same bad request fails the same way on both paths, and place submits nothing."""
    store_credentials(ctx)
    api = order_api()
    install_order_client(monkeypatch, api)
    bad = order_args(size="0.0015")

    with pytest.raises(ValueError) as plan_exc:
        cli.cmd_order_plan(ctx, bad)
    with pytest.raises(ValueError) as place_exc:
        cli.cmd_order_place(ctx, bad)

    assert str(plan_exc.value) == str(place_exc.value)
    assert all(call[0] != "submit_order" for call in api.calls)


def test_place_surfaces_api_errors(monkeypatch, ctx, capsys):
    """cli-4: the API error is surfaced verbatim and the exit code is non-zero."""
    store_credentials(ctx)
    api = order_api(
        submit_order=httpx.HTTPError("Paradex rejected the order: ORDER_REJECTED")
    )
    install_order_client(monkeypatch, api)

    rc = cli.main(
        order_argv(
            ctx,
            "place",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.01",
            "--price",
            "50000",
            allow_mainnet=True,
        )
    )

    assert rc == 1
    assert "ORDER_REJECTED" in capsys.readouterr().err


def test_place_rejects_an_unknown_market(monkeypatch, ctx):
    """cli-5: an unknown market is rejected before any submit."""
    store_credentials(ctx)
    api = order_api(markets={"results": [order_market("ETH-USD-PERP")]})
    install_order_client(monkeypatch, api)

    with pytest.raises(ValueError, match="no market 'BTC-USD-PERP'"):
        cli.cmd_order_place(ctx, order_args())

    assert all(call[0] != "submit_order" for call in api.calls)


def test_show_renders_an_order_and_json_is_raw(monkeypatch, ctx, capsys):
    """cli-6: show renders the order; --json emits the raw payload."""
    store_credentials(ctx)
    api = order_api()
    install_order_client(monkeypatch, api)

    out = cli.cmd_order_show(ctx, SimpleNamespace(order_id="ord-1"))
    cli.print_output(out, False)
    rendered = capsys.readouterr().out
    for token in ("BTC-USD-PERP", "BUY", "0.01", "50,000.00", "OPEN"):
        assert token in rendered, token

    cli.print_output(out, True)
    assert json.loads(capsys.readouterr().out)["order"]["id"] == "ord-1"


def test_cancel_submits_and_surfaces_errors(monkeypatch, ctx, capsys):
    """cli-7: one cancel; on failure the error is surfaced and the exit code is non-zero."""
    store_credentials(ctx)
    api = order_api()
    install_order_client(monkeypatch, api)
    cli.cmd_order_cancel(ctx, SimpleNamespace(order_id="ord-1"))
    assert ("cancel_order", "ord-1") in api.calls

    api2 = order_api(cancel_order=httpx.HTTPError("cancel failed: NOT_FOUND"))
    install_order_client(monkeypatch, api2)
    rc = cli.main(order_argv(ctx, "cancel", "ord-9", allow_mainnet=True))
    assert rc == 1
    assert "cancel failed: NOT_FOUND" in capsys.readouterr().err


def test_cancel_all_is_scoped_to_the_market(monkeypatch, ctx):
    """cli-8: cancel-all is scoped to the market when given, and is unscoped otherwise."""
    store_credentials(ctx)
    api = order_api()
    install_order_client(monkeypatch, api)

    cli.cmd_order_cancel_all(ctx, SimpleNamespace(market="BTC-USD-PERP"))
    cli.cmd_order_cancel_all(ctx, SimpleNamespace(market=None))

    assert ("cancel_all_orders", {"market": "BTC-USD-PERP"}) in api.calls
    assert ("cancel_all_orders", None) in api.calls


def test_plan_and_place_json_are_machine_readable(monkeypatch, ctx, capsys):
    """cli-9: --json on plan and place emits the preview and the submit result."""
    store_credentials(ctx)
    api = order_api()
    install_order_client(monkeypatch, api)

    rc = cli.main(
        order_argv(
            ctx,
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.01",
            "--price",
            "50000",
            "--json",
        )
    )
    assert rc == 0
    plan_payload = json.loads(capsys.readouterr().out)
    assert plan_payload["notional"] == "500.00"
    assert plan_payload["free_collateral"] == "900"

    rc = cli.main(
        order_argv(
            ctx,
            "place",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.01",
            "--price",
            "50000",
            "--json",
            allow_mainnet=True,
        )
    )
    assert rc == 0
    place_payload = json.loads(capsys.readouterr().out)
    assert place_payload["result"]["id"] == "ord-1"


def test_place_is_guarded_on_mainnet(monkeypatch, ctx, capsys):
    """cli-10: PR 1's guard refuses a mainnet place before anything is submitted."""
    store_credentials(ctx)

    def forbidden(*_args, **_kwargs):
        raise AssertionError("the guard must refuse before the API is touched")

    monkeypatch.setattr(cli, "make_authenticated_client", forbidden)

    rc = cli.main(
        order_argv(
            ctx,
            "place",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.01",
            "--price",
            "50000",
            env="mainnet",
        )
    )

    assert rc == 1
    assert "allow-mainnet" in capsys.readouterr().err


def test_main_key_warning_is_reported_and_does_not_block(monkeypatch, ctx):
    """key-1: a main-signer key warns once and continues."""
    store_credentials(ctx)  # l2_address 0xabc
    api = order_api(onboarding={"address": "0xabc"})
    install_order_client(monkeypatch, api)

    out = cli.cmd_order_plan(ctx, order_args())

    assert out.exit_code == 0
    assert "main signer" in out.message and "withdraw" in out.message
    assert out.data["key_kind"] == "main"
    assert out.message.count("main signer") == 1


def test_subkey_reports_no_warning(monkeypatch, ctx):
    """key-2: a key that does not resolve to the account warns not, and --json reports the kind."""
    store_credentials(ctx)
    api = order_api(onboarding={"address": "0xdef"})
    install_order_client(monkeypatch, api)

    out = cli.cmd_order_plan(ctx, order_args())

    assert "main signer" not in out.message
    assert out.data["key_kind"] == "subkey"


def test_readme_documents_the_order_commands():
    """doc-1: the order commands, the plan/place split and the key warning are documented."""
    readme = (
        Path(__file__).resolve().parents[2] / "src" / "paradex_cli" / "README.md"
    ).read_text(encoding="utf-8")

    assert "order plan" in readme and "order place" in readme
    assert "limit-only" in readme or "limit" in readme.lower()
    assert "main signer" in readme
    assert "--allow-mainnet" in readme


# ---------------------------------------------------------------------------
# L1 confirmations when the node has pruned a receipt
# ---------------------------------------------------------------------------


def test_confirmations_renders_a_mined_number():
    """conf-1."""
    assert (
        cli._confirmations({"state": "mined", "mined": True, "confirmations": 13})
        == "13"
    )


def test_confirmations_names_a_missing_receipt():
    """conf-2: never call a missing receipt 'not mined'."""
    rendered = cli._confirmations(
        {
            "state": "receipt-unavailable",
            "mined": True,
            "confirmations": 13,
            "message_nonce": None,
        }
    )

    assert "13" in rendered and "receipt unavailable" in rendered
    assert "not mined" not in rendered


def test_confirmations_renders_pending_and_not_found():
    """conf-3."""
    assert (
        cli._confirmations({"state": "pending", "mined": False, "confirmations": None})
        == "pending"
    )
    assert (
        cli._confirmations(
            {"state": "not-found", "mined": False, "confirmations": None}
        )
        == "not found"
    )


class FakePrunedEthRpc(FakeEthRpc):
    """A node that keeps recent receipts only: the receipt is null, the tx is not."""

    def call(self, method, params):
        if method == "eth_getTransactionReceipt":
            return None
        if method == "eth_getTransactionByHash":
            return {"hash": params[0], "blockNumber": hex(self.head - 10)}
        return super().call(method, params)


def test_deposit_status_marks_a_pruned_receipt(monkeypatch, ctx):
    """cli-1: a credited-but-pruned deposit is on chain, not 'not mined'."""
    store_credentials(ctx)
    summary = AccountSummary(
        account="0xabc",
        initial_margin_requirement="0",
        maintenance_margin_requirement="0",
        account_value="0",
        total_collateral="0",
        free_collateral="0",
        margin_cushion="0",
        settlement_asset="USDC",
        updated_at=0,
        status="UNSPECIFIED",
        seq_no=1,
    )
    api = FakeApi(
        account=summary,
        balances={"results": []},
        transfers={
            "results": [
                {
                    "id": "t1",
                    "kind": "DEPOSIT",
                    "status": "AVAILABLE",
                    "token": "USDC",
                    "amount": "10",
                    "external_txn_hash": "0xl1tx",
                }
            ]
        },
    )
    monkeypatch.setattr(
        cli, "make_authenticated_client", lambda env, cred, timeout: FakeClient(api)
    )
    monkeypatch.setattr(
        cli,
        "make_public_client",
        lambda env, timeout: FakeClient(FakeApi(config=deposit_config())),
    )
    monkeypatch.setattr(
        cli,
        "EthRpc",
        lambda url, timeout: FakeEthRpcContext(FakePrunedEthRpc(head=1000)),
    )

    out = cli.cmd_deposit_status(
        ctx, SimpleNamespace(limit=5, l1_address=L1_WALLET, rpc_url=None)
    )

    assert "not mined" not in out.message
    assert "receipt unavailable" in out.message
    assert out.data["l1_transfers"]["0xl1tx"]["state"] == "receipt-unavailable"
    assert out.data["l1_transfers"]["0xl1tx"]["block"] == 990


def test_readme_explains_l1_gating_and_receipts():
    """doc-1."""
    readme = (
        Path(__file__).resolve().parents[2] / "src" / "paradex_cli" / "README.md"
    ).read_text(encoding="utf-8")

    assert "receipt" in readme.lower()
    assert "L1 address" in readme or "--l1-address" in readme


# ---------------------------------------------------------------------------
# order modify
# ---------------------------------------------------------------------------


def modify_args(**overrides):
    values = dict(order_args().__dict__)
    values.update(order_id="ord-1", dry_run=False)
    values.update(overrides)
    return SimpleNamespace(**values)


def test_modify_dry_run_never_submits(monkeypatch, ctx):
    """mod-1."""
    store_credentials(ctx)
    api = order_api()
    install_order_client(monkeypatch, api)

    out = cli.cmd_order_modify(ctx, modify_args(dry_run=True))

    assert "dry run" in out.message
    assert out.data["order_id"] == "ord-1"
    assert all(call[0] != "modify_order" for call in api.calls)


def test_modify_submits_once_with_the_order_id(monkeypatch, ctx):
    """mod-2: one modify, with the id and a LIMIT/GTC order."""
    store_credentials(ctx)
    api = order_api(modify_order={"id": "ord-1", "status": "OPEN"})
    install_order_client(monkeypatch, api)

    out = cli.cmd_order_modify(ctx, modify_args())

    submits = [call for call in api.calls if call[0] == "modify_order"]
    assert len(submits) == 1
    order_id, order = submits[0][1]
    assert order_id == "ord-1"
    assert order.order_type is orders.OrderType.Limit
    assert order.instruction == "GTC"
    assert str(order.limit_price) == "50000"
    assert "ord-1" in out.message


def test_place_and_modify_validate_identically(monkeypatch, ctx):
    """mod-3: a bad order fails the same way on both paths."""
    store_credentials(ctx)
    api = order_api()
    install_order_client(monkeypatch, api)

    with pytest.raises(ValueError) as place_exc:
        cli.cmd_order_place(ctx, order_args(size="0.0015"))
    with pytest.raises(ValueError) as modify_exc:
        cli.cmd_order_modify(ctx, modify_args(size="0.0015"))

    assert str(place_exc.value) == str(modify_exc.value)
    assert all(call[0] != "modify_order" for call in api.calls)


def test_modify_is_guarded_on_mainnet(monkeypatch, ctx, capsys):
    """mod-4."""
    store_credentials(ctx)

    def forbidden(*_args, **_kwargs):
        raise AssertionError("the guard must refuse before the API is touched")

    monkeypatch.setattr(cli, "make_authenticated_client", forbidden)

    rc = cli.main(
        order_argv(
            ctx,
            "modify",
            "ord-1",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.01",
            "--price",
            "50000",
            env="mainnet",
        )
    )

    assert rc == 1
    assert "allow-mainnet" in capsys.readouterr().err


def test_modify_surfaces_api_errors(monkeypatch, ctx, capsys):
    """mod-5."""
    store_credentials(ctx)
    api = order_api(modify_order=httpx.HTTPError("modify failed: NOT_OPEN"))
    install_order_client(monkeypatch, api)

    rc = cli.main(
        order_argv(
            ctx,
            "modify",
            "ord-1",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.01",
            "--price",
            "50000",
            allow_mainnet=True,
        )
    )

    assert rc == 1
    assert "modify failed: NOT_OPEN" in capsys.readouterr().err


def test_modify_carries_a_client_id(monkeypatch, ctx):
    """mod-6."""
    store_credentials(ctx)
    api = order_api(modify_order={"id": "ord-1", "status": "OPEN"})
    install_order_client(monkeypatch, api)

    cli.cmd_order_modify(ctx, modify_args(client_id="retry-1"))
    _, honoured = [call for call in api.calls if call[0] == "modify_order"][0][1]
    assert honoured.client_id == "retry-1"

    out = cli.cmd_order_modify(ctx, modify_args(client_id=None))
    assert out.data["client_id"]


def test_readme_documents_modify_and_wrappers():
    """doc-1."""
    readme = (
        Path(__file__).resolve().parents[2] / "src" / "paradex_cli" / "README.md"
    ).read_text(encoding="utf-8")

    assert "order modify" in readme
    assert "make order-plan" in readme or "order-plan" in readme


def test_python_m_entry_point_runs_the_cli(monkeypatch, capsys):
    """The package's __main__ shim is exercised, not just the cli module."""
    import runpy
    import sys

    monkeypatch.setattr(sys, "argv", ["paradex_cli", "--help"])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_module("paradex_cli", run_name="__main__")

    assert exit_info.value.code == 0
    assert "usage:" in capsys.readouterr().out


def test_cli_help_does_not_claim_read_only(capsys):
    """help-1."""
    assert "read-only" not in (cli.__doc__ or "").lower()

    with pytest.raises(SystemExit) as exc:
        cli.build_parser().parse_args(["--help"])
    assert exc.value.code == 0

    help_text = capsys.readouterr().out
    header = help_text.split("positional arguments:", 1)[0]
    assert "read-only" not in header.lower()
    assert "deposit" in header.lower()
    assert "order" in header.lower()


def test_readme_paradex_section_has_no_stale_drift():
    """doc-1."""
    root = Path(__file__).resolve().parents[2]
    paradex_readme = (root / "src" / "paradex_cli" / "README.md").read_text(
        encoding="utf-8"
    )
    rebalance_readme = (
        root / "src" / "quant" / "rebalance_arb" / "README.md"
    ).read_text(encoding="utf-8")

    assert "Paraclear" not in rebalance_readme
    assert "test_paradex_page_js.py" not in rebalance_readme
    assert "Paraclear" in paradex_readme
    assert "test_paradex_page_js.py" in paradex_readme
    assert "`order modify` is not implemented" not in paradex_readme
    assert "order modify is not implemented" not in paradex_readme
    assert "PARADEX_E2E=1" not in paradex_readme
    assert "MARKETS_E2E=1" in paradex_readme


def test_paradex_docs_contain_no_em_dashes():
    """doc-2."""
    root = Path(__file__).resolve().parents[2]
    runbook = (root / "docs" / "runbooks" / "paradex-e2e.md").read_text(
        encoding="utf-8"
    )
    spec = (
        root / "docs" / "specs" / "paradex_cli" / "paradex-cli-hygiene.md"
    ).read_text(encoding="utf-8")
    paradex_readme = (root / "src" / "paradex_cli" / "README.md").read_text(
        encoding="utf-8"
    )

    assert "\u2014" not in runbook
    assert "\u2014" not in spec
    assert "\u2014" not in paradex_readme


def test_auth_commands_report_keyring_storage(tmp_path, capsys):
    """cli-1: auth set/status/migrate report OS keyring storage and hide secrets."""
    path = tmp_path / "credentials.json"
    assert (
        cli.main(
            [
                "--credentials",
                str(path),
                "--json",
                "auth",
                "set",
                "--address",
                "0xabc",
                "--private-key",
                "0xdef",
            ]
        )
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["secret_storage"] == "keyring"
    raw = path.read_text(encoding="utf-8")
    assert "0xdef" not in raw
    assert "l2_private_key" not in raw

    assert cli.main(["--credentials", str(path), "auth", "status"]) == 0
    status_out = capsys.readouterr().out
    assert "secret_storage:" in status_out
    assert "keyring" in status_out
    assert "0xdef" not in status_out

    v2_path = tmp_path / "v2.json"
    v2_path.write_text(
        json.dumps(
            {
                "version": 2,
                "environments": {
                    "mainnet": {"l2_address": "0x1", "l2_private_key": "0x2"}
                },
            }
        ),
        encoding="utf-8",
    )
    assert (
        cli.main(["--credentials", str(v2_path), "auth", "migrate", "--dry-run"]) == 0
    )
    assert "keyring" in capsys.readouterr().out

    assert cli.main(["--credentials", str(v2_path), "auth", "migrate"]) == 0
    assert "keyring" in capsys.readouterr().out
    assert json.loads(v2_path.read_text(encoding="utf-8"))["version"] == 3


def test_keyring_docs_and_spec_follow_contract():
    """doc-1: README and spec document v3 OS keyring storage without em-dashes."""
    root = Path(__file__).resolve().parents[2]
    paradex_readme = (root / "src" / "paradex_cli" / "README.md").read_text(
        encoding="utf-8"
    )
    spec = (
        root / "docs" / "specs" / "paradex_cli" / "paradex-cli-keyring.md"
    ).read_text(encoding="utf-8")

    assert "\u2014" not in spec
    assert "\u2014" not in paradex_readme
    assert '"version": 3' in paradex_readme
    assert '"version": 2' not in paradex_readme
    assert "OS keyring" in paradex_readme
    assert "markets.paradex" in paradex_readme
    assert "stored in plaintext" not in paradex_readme
    assert "sits in plaintext" not in paradex_readme


def test_deposit_check_prints_stored_l1_address_in_header(
    tmp_path, monkeypatch, capsys
):
    """ISS-3: deposit check header reports the resolved stored L1 wallet, not 'not given'."""
    path = tmp_path / "credentials.json"
    stored_l1 = "0x0F2598F9Ba9a44A5782cA23B6b15A2535C9Cb218"
    creds.save_credential(
        path,
        "testnet",
        creds.Credential(
            l2_address="0x123", l2_private_key="0x456", l1_address=stored_l1
        ),
    )

    class _Cfg:
        l1_chain_id = "11155111"
        paraclear_address = "0x1"
        bridged_tokens = []

    class _Api:
        def fetch_system_config(self):
            return _Cfg()

    class _Client:
        api_client = _Api()

    class _Rpc:
        def __init__(self, url, timeout):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def chain_id(self):
            return 11155111

        def block_number(self):
            return 100

    seen_senders: list[str | None] = []

    def _fake_health(rpc, token, *, amount, sender, blocks, head, paraclear):
        seen_senders.append(sender)
        return BridgeHealth(
            symbol=token.symbol,
            address=token.bridge,
            has_code=True,
            identity="TestBridge",
            amount=amount,
            held_raw=0,
            held_display="0",
            cap_raw=None,
            cap_display="unlimited",
            over_cap=False,
            simulation="ok",
            deposit_events=0,
            scanned_blocks=blocks,
        )

    from paradex_cli.bridge import BridgeHealth
    from paradex_cli.deposit import BridgeToken

    monkeypatch.setattr(cli, "make_public_client", lambda env, timeout: _Client())
    monkeypatch.setattr(cli, "EthRpc", _Rpc)
    monkeypatch.setattr(cli, "bridge_health", _fake_health)
    monkeypatch.setattr(
        "paradex_cli.cmd_deposit.bridge_tokens",
        lambda cfg: {
            "ETH": BridgeToken(
                symbol="ETH",
                token="0x0",
                bridge="0x2",
                decimals=18,
            )
        },
    )

    rc = cli.main(
        [
            "--env",
            "testnet",
            "--credentials",
            str(path),
            "deposit",
            "check",
            "--asset",
            "eth",
        ]
    )
    out = capsys.readouterr().out
    assert rc == 0
    assert seen_senders == [stored_l1]
    assert stored_l1 in out
    assert "not given" not in out
