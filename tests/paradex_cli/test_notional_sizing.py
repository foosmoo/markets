"""CLI, wire-contract, BBO, and documentation tests for Track 4 notional sizing."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess

import httpx


def test_cli_order_plan_and_place_with_notional_over_wire(sdk, run, capsys):
    """not-3: order plan previews --notional without submitting; order place submits floored size."""
    # 710 / 47333.3 = 0.01500001... -> floors to 0.015 on BTC-USD-PERP (increment 0.001)
    assert (
        run(
            "--json",
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--notional",
            "710",
            "--price",
            "47333.3",
        )
        == 0
    )
    planned = json.loads(capsys.readouterr().out)
    assert planned["size"] == "0.015"
    assert planned["size_source"] == "notional"
    assert planned["requested_notional"] == "710"
    assert planned["notional"] == "709.9995"
    assert sdk.paradex.requests_for("POST", "orders") == []

    # Human output shows "(from notional 710)" alongside the snapped size.
    assert (
        run(
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--notional",
            "710",
            "--price",
            "47333.3",
        )
        == 0
    )
    human = capsys.readouterr().out
    assert "0.015" in human and "from notional 710" in human

    # Mainnet write guard still blocks order place --notional without --allow-mainnet.
    assert (
        run(
            "order",
            "place",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--notional",
            "710",
            "--price",
            "47333.3",
            env="mainnet",
        )
        == 1
    )
    assert "allow-mainnet" in capsys.readouterr().err
    assert sdk.paradex.requests_for("POST", "orders") == []

    # Testnet order place --notional --price mark submits exact floored size over HTTP.
    sdk.paradex.routes[("GET", "markets/summary")] = {
        "results": [{"symbol": "BTC-USD-PERP", "mark_price": "48000.04"}]
    }
    # mark snaps to 48000.0; 1000 / 48000 = 0.020833... -> floors to 0.020
    assert (
        run(
            "--json",
            "order",
            "place",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--notional",
            "1000",
            "--price",
            "mark",
        )
        == 0
    )
    placed = json.loads(capsys.readouterr().out)
    assert placed["size"] == "0.020"
    assert placed["price"] == "48000.0"
    assert placed["notional"] == "960.0000"
    post = sdk.paradex.requests_for("POST", "orders")[-1]
    assert post.json["size"] == "0.020"
    assert post.json["price"] == "48000.0"

    # Rejects OPTION markets and --size + --notional conflicts before submitting.
    sdk.paradex.routes[("GET", "markets")] = {
        "results": [
            {
                "symbol": "BTC-USD-24SEP27-100000-C",
                "asset_kind": "OPTION",
                "order_size_increment": "0.001",
                "price_tick_size": "1",
                "min_notional": "20",
                "max_order_size": "100",
            }
        ]
    }
    assert (
        run(
            "order",
            "place",
            "--market",
            "BTC-USD-24SEP27-100000-C",
            "--side",
            "buy",
            "--notional",
            "500",
            "--price",
            "925",
        )
        == 1
    )
    assert "OPTION" in capsys.readouterr().err

    assert (
        run(
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.01",
            "--notional",
            "500",
            "--price",
            "50000",
        )
        == 1
    )
    assert "either --size or --notional" in capsys.readouterr().err


def test_cli_order_modify_with_notional_resizes_open_order(sdk, run, capsys):
    """modn-1: order modify --notional resizes an open order at inherited or updated price."""
    # FakeParadex GET orders/<id> returns BUY 0.01 @ 50000 POST_ONLY + REDUCE_ONLY.
    # 1275 / 50000 = 0.0255 -> floors to 0.025 (1250 USD).
    assert (
        run(
            "--json",
            "order",
            "modify",
            "ord-open",
            "--notional",
            "1275",
            "--dry-run",
        )
        == 0
    )
    dry = json.loads(capsys.readouterr().out)
    assert dry["size"] == "0.025"
    assert dry["size_source"] == "notional"
    assert dry["requested_notional"] == "1275"
    assert dry["price"] == "50000"
    assert dry["notional"] == "1250.000"
    assert sdk.paradex.requests_for("PUT", "orders/ord-open") == []

    # Live modify with --notional and updated --price submits PUT with floored size.
    assert (
        run(
            "--json",
            "order",
            "modify",
            "ord-open",
            "--notional",
            "900",
            "--price",
            "42000",
        )
        == 0
    )
    # 900 / 42000 = 0.021428... -> floors to 0.021 (882 USD); 42000 < ask 48000 so no crossing.
    modified = json.loads(capsys.readouterr().out)
    assert modified["size"] == "0.021"
    assert modified["price"] == "42000"
    put_body = sdk.paradex.requests_for("PUT", "orders/ord-open")[-1].json
    assert put_body["id"] == "ord-open"
    assert put_body["size"] == "0.021"
    assert put_body["price"] == "42000"

    # Passing both --size and --notional fails before PUT.
    put_count = len(sdk.paradex.requests_for("PUT", "orders/ord-open"))
    assert (
        run(
            "order",
            "modify",
            "ord-open",
            "--size",
            "0.01",
            "--notional",
            "500",
        )
        == 1
    )
    assert "either --size or --notional" in capsys.readouterr().err
    assert len(sdk.paradex.requests_for("PUT", "orders/ord-open")) == put_count


def test_bbo_preview_spread_and_post_only_crossing_warning(sdk, run, capsys):
    """bbo-1: preview renders bid/ask/spread/bps and warns when POST_ONLY crosses BBO."""
    sdk.paradex.routes[("GET", "bbo/BTC-USD-PERP/interactive")] = {
        "market": "BTC-USD-PERP",
        "bid": "47280",
        "bid_size": "0.5",
        "ask": "47320",
        "ask_size": "0.25",
    }

    # Resting POST_ONLY buy below ask: bbo_status ok, no crossing warning.
    assert (
        run(
            "--json",
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--notional",
            "500",
            "--price",
            "47250",
            "--instruction",
            "POST_ONLY",
        )
        == 0
    )
    resting = json.loads(capsys.readouterr().out)
    assert resting["bbo_status"] == "ok"
    assert resting["bbo"]["bid"] == "47280"
    assert resting["bbo"]["ask"] == "47320"
    assert resting["bbo"]["spread"] == "40"
    assert resting["bbo"]["spread_bps"] == "8.46"
    assert resting["post_only_crosses"] is False
    assert resting["bbo_warning"] is None

    # Crossing POST_ONLY buy at ask: non-blocking warning in both JSON and human output.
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
            "47320",
            "--instruction",
            "POST_ONLY",
        )
        == 0
    )
    crossing = json.loads(capsys.readouterr().out)
    assert crossing["post_only_crosses"] is True
    assert "POST_ONLY" in crossing["bbo_warning"]

    assert (
        run(
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.01",
            "--price",
            "47320",
            "--instruction",
            "POST_ONLY",
        )
        == 0
    )
    human = capsys.readouterr().out
    assert "47280 / 47320" in human
    assert "8.46 bps" in human
    assert "POST_ONLY buy price 47320" in human


def test_bbo_empty_and_degraded_fetches_do_not_invent_quotes_or_block_orders(
    sdk, run, capsys
):
    """bbo-2: empty (0/0) or failed BBO fetches report degraded status without blocking explicit-price orders."""
    # Empty testnet book (0 / 0)
    sdk.paradex.routes[("GET", "bbo/BTC-USD-PERP/interactive")] = {
        "market": "BTC-USD-PERP",
        "bid": "0",
        "bid_size": "0",
        "ask": "0",
        "ask_size": "0",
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
            "--notional",
            "500",
            "--price",
            "45000",
        )
        == 0
    )
    empty = json.loads(capsys.readouterr().out)
    assert empty["bbo_status"] == "empty"
    assert empty["bbo"]["bid"] is None
    assert empty["bbo"]["ask"] is None
    assert empty["bbo"]["spread"] is None

    # Degraded BBO (503, non-JSON 200, and timeout) does not block explicit --price order place.
    for failure in (
        httpx.Response(
            503, json={"error": "DOWN", "message": "bbo down", "data": None}
        ),
        httpx.Response(200, text="<html>cdn</html>"),
        httpx.ReadTimeout("bbo timed out"),
    ):
        sdk.paradex.overrides[("GET", "bbo/BTC-USD-PERP/interactive")] = failure
        assert (
            run(
                "--json",
                "order",
                "place",
                "--market",
                "BTC-USD-PERP",
                "--side",
                "buy",
                "--notional",
                "500",
                "--price",
                "45000",
            )
            == 0
        )
        payload = json.loads(capsys.readouterr().out)
        assert payload["bbo_status"] == "unavailable"
        assert payload["bbo"] is None
        assert payload["bbo_error"]
        assert payload["result"]["id"] == "ord-1"

    # Required endpoints (/markets, /account, POST /orders) still fail hard with exit code 1.
    sdk.paradex.overrides.pop(("GET", "bbo/BTC-USD-PERP/interactive"), None)
    sdk.paradex.overrides[("GET", "markets")] = httpx.ReadTimeout("markets timed out")
    assert (
        run(
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--notional",
            "500",
            "--price",
            "45000",
        )
        == 1
    )
    assert "markets timed out" in capsys.readouterr().err


def test_notional_docs_and_makefile_contract():
    """doc-1: Makefile NOTIONAL wrappers dry-run cleanly and docs obey quasi-STE with zero em-dashes."""
    root = Path(__file__).resolve().parents[2]
    project = root / "src" / "paradex_cli"

    def make_dry(target: str, **vars_map: str) -> str:
        cmd = ["make", "-C", str(project), "-n", target]
        cmd.extend(f"{k}={v}" for k, v in vars_map.items())
        res = subprocess.run(cmd, cwd=root, capture_output=True, text=True, check=True)
        return res.stdout + res.stderr

    assert "--notional 710" in make_dry(
        "order-plan",
        MARKET="BTC-USD-PERP",
        SIDE="buy",
        NOTIONAL="710",
        PRICE="mark",
    )
    assert "--notional 710" in make_dry(
        "order-place",
        MARKET="BTC-USD-PERP",
        SIDE="buy",
        NOTIONAL="710",
        PRICE="45000",
    )
    assert "--notional 1200" in make_dry(
        "order-modify",
        ORDER_ID="ord-1",
        NOTIONAL="1200",
    )

    paradex_readme = (root / "src" / "paradex_cli" / "README.md").read_text(
        encoding="utf-8"
    )
    runbook = (root / "docs" / "runbooks" / "paradex-e2e.md").read_text(
        encoding="utf-8"
    )
    spec = (
        root / "docs" / "specs" / "paradex_cli" / "paradex-cli-notional-sizing.md"
    ).read_text(encoding="utf-8")

    assert "\u2014" not in paradex_readme
    assert "\u2014" not in runbook
    assert "\u2014" not in spec
    for token in ("--notional", "NOTIONAL=", "bbo"):
        assert token.lower() in paradex_readme.lower(), token
