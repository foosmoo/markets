"""CLI and wire-contract tests for Track 3 order execution, history, and ledger management."""

from __future__ import annotations

from decimal import Decimal
import json

import httpx
from paradex_py.account.utils import (
    private_to_stark_key,
    typed_data_to_message_hash,
    unflatten_signature,
    verify_message_signature,
)
from paradex_py.common.order import Order, OrderSide, OrderType
from paradex_py.message.order import build_modify_order_message

from paradex_cli import credentials as creds
from paradex_cli.credentials import Credential
from tests.paradex_cli.fakes import (
    STARKNET_CHAIN_ID,
    THROWAWAY_L2_ADDRESS,
    THROWAWAY_L2_KEY,
)


def test_cli_order_plan_and_place_forward_instruction_over_wire(sdk, run, capsys):
    """inst-2: order plan previews --instruction and order place submits it over HTTP."""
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
            "0.001",
            "--price",
            "45000",
            "--instruction",
            "post-only",
        )
        == 0
    )
    planned = json.loads(capsys.readouterr().out)
    assert planned["instruction"] == "POST_ONLY"
    assert sdk.paradex.requests_for("POST", "orders") == []

    assert (
        run(
            "--json",
            "order",
            "place",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "sell",
            "--size",
            "0.002",
            "--price",
            "51000",
            "--instruction",
            "ioc",
        )
        == 0
    )
    placed = json.loads(capsys.readouterr().out)
    assert placed["instruction"] == "IOC"
    post = sdk.paradex.requests_for("POST", "orders")[-1]
    assert post.json["instruction"] == "IOC"


def test_order_modify_signs_snip12_modify_order_payload(sdk, run, capsys):
    """mod-1: PUT /orders/{id} carries id in body and a valid SNIP-12 ModifyOrder signature."""
    assert (
        run(
            "--json",
            "order",
            "modify",
            "123456",
            "--price",
            "49500",
        )
        == 0
    )
    out = json.loads(capsys.readouterr().out)
    assert out["order_id"] == "123456"

    puts = sdk.paradex.requests_for("PUT", "orders/123456")
    assert len(puts) == 1
    body = puts[0].json
    assert body["id"] == "123456"
    assert body["price"] == "49500"
    assert body["size"] == "0.01"

    # Mathematically verify the signature against SNIP-12 ModifyOrder (not Order!).
    chain_id_int = int.from_bytes(STARKNET_CHAIN_ID.encode(), "big")
    reconstructed = Order(
        market=body["market"],
        order_type=OrderType.Limit,
        order_side=OrderSide.Buy,
        size=Decimal(body["size"]),
        limit_price=Decimal(body["price"]),
        signature_timestamp=int(body["signature_timestamp"]),
        order_id="123456",
    )
    typed = build_modify_order_message(chain_id_int, reconstructed)
    msg_hash = typed_data_to_message_hash(typed, int(THROWAWAY_L2_ADDRESS, 16))
    sig = unflatten_signature(body["signature"])
    pub = private_to_stark_key(int(THROWAWAY_L2_KEY, 16))
    assert verify_message_signature(msg_hash, sig, pub) is True


def test_partial_order_modify_inherits_omitted_fields_and_supports_mark(
    sdk, run, capsys
):
    """mod-2: price-only (including mark), size-only, and --dry-run inherit open-order attributes."""
    sdk.paradex.routes[("GET", "markets/summary")] = {
        "results": [{"symbol": "BTC-USD-PERP", "mark_price": "48123.44"}]
    }
    # FakeParadex default GET orders/<id> returns BUY 0.01 @ 50000 POST_ONLY + REDUCE_ONLY
    assert (
        run(
            "--json",
            "order",
            "modify",
            "ord-open",
            "--price",
            "mark",
            "--dry-run",
        )
        == 0
    )
    preview = json.loads(capsys.readouterr().out)
    assert preview["market"] == "BTC-USD-PERP"
    assert preview["side"] == "BUY"
    assert preview["size"] == "0.01"
    assert preview["price"] == "48123.4"
    assert preview["price_source"] == "mark"
    assert preview["instruction"] == "POST_ONLY"
    assert preview["reduce_only"] is True
    assert sdk.paradex.requests_for("PUT", "orders/ord-open") == []

    # Size-only update keeps price=50000 and allows overriding instruction.
    assert (
        run(
            "--json",
            "order",
            "modify",
            "ord-open",
            "--size",
            "0.025",
            "--instruction",
            "gtc",
        )
        == 0
    )
    modified = json.loads(capsys.readouterr().out)
    assert modified["size"] == "0.025"
    assert modified["price"] == "50000"
    assert modified["instruction"] == "GTC"
    put_body = sdk.paradex.requests_for("PUT", "orders/ord-open")[-1].json
    assert put_body["size"] == "0.025"
    assert put_body["price"] == "50000"
    assert put_body["instruction"] == "GTC"
    assert "REDUCE_ONLY" in put_body["flags"]


def test_order_modify_rejects_missing_changes_or_market_side_mismatch(sdk, run, capsys):
    """mod-3: missing both --price and --size, or mismatched --market/--side, fails before PUT."""
    assert run("order", "modify", "ord-open") == 1
    assert "--price or --size" in capsys.readouterr().err

    assert (
        run(
            "order",
            "modify",
            "ord-open",
            "--market",
            "ETH-USD-PERP",
            "--price",
            "3000",
        )
        == 1
    )
    assert "BTC-USD-PERP" in capsys.readouterr().err

    assert (
        run(
            "order",
            "modify",
            "ord-open",
            "--side",
            "sell",
            "--price",
            "49000",
        )
        == 1
    )
    assert "buy" in capsys.readouterr().err.lower()
    assert sdk.paradex.requests_for("PUT", "orders/ord-open") == []


def test_order_show_by_client_id_and_closed_guidance(sdk, run, capsys):
    """cid-1: order show accepts ORDER_ID or --client-id, and points closed lookups to orders --history."""
    assert run("--json", "order", "show", "--client-id", "my-cid-1") == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["order"]["client_id"] == "my-cid-1"
    assert sdk.paradex.requests_for("GET", "orders/by_client_id/my-cid-1")

    # Both or neither fails cleanly.
    assert run("order", "show") == 1
    capsys.readouterr()
    assert run("order", "show", "ord-1", "--client-id", "my-cid-1") == 1
    capsys.readouterr()

    # Closed / non-open client_id surfaces explicit orders --history guidance with zero silent fallback.
    sdk.paradex.overrides[("GET", "orders/by_client_id/closed-cid")] = httpx.Response(
        400,
        json={"error": "ORDER_IS_CLOSED", "message": "order is closed", "data": None},
    )
    assert run("order", "show", "--client-id", "closed-cid") == 1
    err = capsys.readouterr().err
    assert "orders --history --client-id closed-cid" in err
    assert sdk.paradex.requests_for("GET", "orders-history") == []


def test_order_cancel_by_client_id_and_mainnet_guard(sdk, run, capsys):
    """cid-2: order cancel --client-id hits DELETE orders/by_client_id/{id} and respects mainnet guard."""
    creds.save_credential(
        sdk.credentials, "mainnet", Credential(THROWAWAY_L2_ADDRESS, THROWAWAY_L2_KEY)
    )
    assert run("order", "cancel", "--client-id", "cid-9", env="mainnet") == 1
    assert "allow-mainnet" in capsys.readouterr().err
    assert sdk.paradex.requests == []

    assert run("order", "cancel") == 1
    capsys.readouterr()
    assert run("order", "cancel", "ord-1", "--client-id", "cid-9") == 1
    capsys.readouterr()

    assert run("--json", "order", "cancel", "--client-id", "cid-9") == 0
    out = json.loads(capsys.readouterr().out)
    assert out == {"client_id": "cid-9", "cancelled": True}
    assert sdk.paradex.requests_for("DELETE", "orders/by_client_id/cid-9")


def test_orders_history_paginates_and_filters_over_wire(sdk, run, capsys):
    """hist-1: orders --history paginates GET /orders-history with normalized filters."""
    sdk.paradex.routes[("GET", "orders-history")] = {
        "results": [
            {
                "id": "ord-h1",
                "client_id": "cid-h1",
                "market": "BTC-USD-PERP",
                "side": "BUY",
                "type": "LIMIT",
                "size": "0.01",
                "remaining_size": "0",
                "price": "48000",
                "avg_fill_price": "47995",
                "status": "CLOSED",
                "instruction": "POST_ONLY",
                "cancel_reason": "USER_CANCELED",
                "last_updated_at": 1_700_000_000_000,
            }
        ],
        "next": None,
    }

    assert (
        run(
            "orders",
            "--history",
            "--market",
            "BTC-USD-PERP",
            "--client-id",
            "cid-h1",
            "--status",
            "closed",
            "--side",
            "buy",
            "--start",
            "1700000000000",
            "--end",
            "1700000100000",
            "--limit",
            "10",
        )
        == 0
    )
    table = capsys.readouterr().out
    for token in ("ord-h1", "cid-h1", "47,995.0000", "CLOSED", "USER_CANCELED"):
        assert token in table, token

    req = sdk.paradex.requests_for("GET", "orders-history")[-1]
    assert req.params == {
        "market": "BTC-USD-PERP",
        "client_id": "cid-h1",
        "status": "CLOSED",
        "side": "BUY",
        "start_at": "1700000000000",
        "end_at": "1700000100000",
        "page_size": "10",
    }


def test_orders_rejects_history_filters_without_history_flag(sdk, run, capsys):
    """hist-2: history-only filter flags fail loudly when --history is omitted."""
    for extra in (
        ("--client-id", "cid-1"),
        ("--status", "closed"),
        ("--side", "buy"),
        ("--start", "1700000000000"),
    ):
        assert run("orders", *extra) == 1
        assert "--history" in capsys.readouterr().err

    assert run("orders", "--market", "BTC-USD-PERP") == 0
    assert sdk.paradex.requests_for("GET", "orders")


def test_funding_command_paginates_and_renders(sdk, run, capsys):
    """led-1: paradex-cli funding paginates GET /funding/payments and renders table + JSON."""
    sdk.paradex.routes[("GET", "funding/payments")] = {
        "results": [
            {
                "id": "fp-1",
                "market": "BTC-USD-PERP",
                "payment": "-1.2345",
                "index": "120.5",
                "fill_id": "fill-9",
                "created_at": 1_700_000_000_000,
            }
        ],
        "next": None,
    }

    assert run("funding", "--market", "BTC-USD-PERP", "--limit", "5") == 0
    out = capsys.readouterr().out
    assert "BTC-USD-PERP" in out
    assert "-1.2345" in out
    assert "fill-9" in out

    req = sdk.paradex.requests_for("GET", "funding/payments")[-1]
    assert req.params["market"] == "BTC-USD-PERP"
    assert req.params["page_size"] == "5"


def test_transfers_command_paginates_and_validates_status(sdk, run, capsys):
    """led-2: paradex-cli transfers validates --status and paginates GET /transfers."""
    sdk.paradex.routes[("GET", "transfers")] = {
        "results": [
            {
                "id": "tr-1",
                "kind": "DEPOSIT",
                "direction": "IN",
                "token": "USDC",
                "amount": "250",
                "status": "COMPLETED",
                "bridge": "l1",
                "external_txn_hash": "0xabc123",
                "created_at": 1_700_000_000_000,
            }
        ],
        "next": None,
    }

    assert run("transfers", "--status", "bogus") == 1
    assert "status" in capsys.readouterr().err.lower()

    assert run("transfers", "--status", "completed", "--limit", "5") == 0
    out = capsys.readouterr().out
    for token in ("DEPOSIT", "USDC", "250.0000", "COMPLETED", "0xabc123"):
        assert token in out, token

    req = sdk.paradex.requests_for("GET", "transfers")[-1]
    assert req.params["status"] == "COMPLETED"
    assert req.params["page_size"] == "5"


def test_order_management_degraded_responses_fail_cleanly(sdk, run, capsys):
    """deg-1: 5xx, non-JSON 200, and transport timeouts fail non-zero with zero substitute rows."""
    sdk.paradex.overrides[("GET", "orders-history")] = httpx.Response(
        200, text="<html>gateway</html>"
    )
    assert run("orders", "--history") == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "non-JSON" in captured.err

    sdk.paradex.overrides[("GET", "funding/payments")] = httpx.ReadTimeout("timed out")
    assert run("funding") == 1
    assert "timed out" in capsys.readouterr().err

    sdk.paradex.overrides[("GET", "transfers")] = httpx.Response(
        503, json={"error": "UNAVAILABLE", "message": "down", "data": None}
    )
    assert run("transfers") == 1
    assert "down" in capsys.readouterr().err


def test_order_management_docs_and_makefile_contract():
    """doc-1: Makefile wrappers dry-run cleanly and docs obey quasi-STE with zero em-dashes."""
    from pathlib import Path
    import subprocess

    root = Path(__file__).resolve().parents[2]
    project = root / "src" / "paradex_cli"

    def make_dry(target: str, **vars_map: str) -> str:
        cmd = ["make", "-C", str(project), "-n", target]
        cmd.extend(f"{k}={v}" for k, v in vars_map.items())
        res = subprocess.run(cmd, cwd=root, capture_output=True, text=True, check=True)
        return res.stdout + res.stderr

    assert "--instruction POST_ONLY" in make_dry(
        "order-plan",
        MARKET="BTC-USD-PERP",
        SIDE="buy",
        SIZE="0.01",
        PRICE="45000",
        INSTRUCTION="POST_ONLY",
    )
    assert "order modify ord-1 --price 49500" in make_dry(
        "order-modify", ORDER_ID="ord-1", PRICE="49500"
    )
    assert "order show --client-id cid-1" in make_dry("order-show", CLIENT_ID="cid-1")
    assert "order cancel --client-id cid-1 --allow-mainnet" in make_dry(
        "order-cancel", CLIENT_ID="cid-1", ALLOW_MAINNET="1"
    )
    assert "orders --history --client-id cid-1" in make_dry(
        "orders", HISTORY="1", CLIENT_ID="cid-1"
    )
    assert "funding --market BTC-USD-PERP --limit 10" in make_dry(
        "funding", MARKET="BTC-USD-PERP", LIMIT="10"
    )
    assert "transfers --status COMPLETED --limit 10" in make_dry(
        "transfers", STATUS="COMPLETED", LIMIT="10"
    )

    paradex_readme = (root / "src" / "paradex_cli" / "README.md").read_text(
        encoding="utf-8"
    )
    runbook = (root / "docs" / "runbooks" / "paradex-e2e.md").read_text(
        encoding="utf-8"
    )
    spec = (
        root / "docs" / "specs" / "paradex_cli" / "paradex-cli-order-management.md"
    ).read_text(encoding="utf-8")

    assert "\u2014" not in paradex_readme
    assert "\u2014" not in runbook
    assert "\u2014" not in spec
    for token in (
        "orders --history",
        "--instruction",
        "POST_ONLY",
        "IOC",
        "--client-id",
        "funding",
        "transfers",
    ):
        assert token in paradex_readme, token


def test_order_tables_preserve_exact_size_decimals():
    """ISS-7: orders, orders --history, and order show do not round away 5th-decimal sizes."""
    from paradex_cli.formatting import fmt_exact

    assert fmt_exact("0.00416") == "0.00416"
    assert fmt_exact("0.00622000") == "0.00622"
    assert fmt_exact("10.0000") == "10"
    assert fmt_exact(None) == "-"
    assert fmt_exact("") == "-"
