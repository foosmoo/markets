"""Wire-contract integration: the real SDK over httpx.MockTransport.

These tests do not stub the client. They monkeypatch the CLI's factories (via
the ``sdk`` fixture) to hand back real ``ParadexApiClient``/``ParadexL2`` objects
wired to a mock transport, so the assertions are about the actual requests the
SDK emits: paths, query parameters, the bearer token from a real ``/auth``
handshake, and the signed order body. Offline; no production code changes.
"""

from __future__ import annotations

import httpx

from tests.paradex_cli.fakes import AUTH_TOKEN


def test_public_reads_hit_the_expected_paths(sdk, run, monkeypatch):
    """wire-1: each public command issues the SDK's request for that endpoint."""
    monkeypatch.delenv("PARADEX_AUTH_MODE", raising=False)
    assert run("markets", "--market", "BTC-USD-PERP") == 0
    assert run("summary", "--market", "BTC-USD-PERP") == 0
    assert run("bbo", "BTC-USD-PERP") == 0
    assert run("orderbook", "BTC-USD-PERP") == 0
    assert run("bbo", "BTC-USD-PERP", "--pro") == 0
    assert run("orderbook", "BTC-USD-PERP", "--pro") == 0
    assert run("klines", "BTC-USD-PERP") == 0
    assert run("system") == 0

    paths = sdk.paradex.paths()
    for expected in (
        "markets",
        "markets/summary",
        "bbo/BTC-USD-PERP/interactive",
        "orderbook/BTC-USD-PERP/interactive",
        "bbo/BTC-USD-PERP",
        "orderbook/BTC-USD-PERP",
        "markets/klines",
        "system/state",
        "system/time",
    ):
        assert expected in paths, expected

    assert (
        sdk.paradex.requests_for("GET", "markets")[0].params["market"] == "BTC-USD-PERP"
    )


def test_authenticated_reads_carry_a_token_from_a_real_handshake(sdk, run, monkeypatch):
    """auth-1 + wire-2: a real /auth round trip, then Bearer on every call."""
    monkeypatch.delenv("PARADEX_AUTH_MODE", raising=False)
    for command in ("account", "balances", "positions", "orders", "fills"):
        assert run(command) == 0, command

    handshakes = [r for r in sdk.paradex.requests if r.path.startswith("auth/")]
    assert handshakes and all(r.method == "POST" for r in handshakes)
    assert all(r.params == {"token_usage": "interactive"} for r in handshakes)

    for path in ("account", "balance", "positions", "orders", "fills"):
        recorded = sdk.paradex.requests_for("GET", path)
        assert recorded, path
        assert recorded[0].bearer == AUTH_TOKEN, path


def test_markets_renders_the_served_payload(sdk, run, capsys):
    """wire-3: the existing render path consumes the real response."""
    assert run("markets", "--market", "BTC-USD-PERP") == 0

    assert "BTC-USD-PERP" in capsys.readouterr().out


def test_order_plan_reads_then_previews_without_submitting(sdk, run, capsys):
    """write-1: plan reads its inputs, prints the preview, submits nothing."""
    assert (
        run(
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.001",
            "--price",
            "50000",
        )
        == 0
    )

    assert "plan only" in capsys.readouterr().out
    assert not sdk.paradex.requests_for("POST", "orders")
    assert {"markets", "account", "onboarding"} <= set(sdk.paradex.paths())


def test_order_place_posts_a_signed_order(sdk, run):
    """write-2: exactly one POST /orders, carrying the built fields and a signature."""
    assert (
        run(
            "order",
            "place",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.001",
            "--price",
            "50000",
        )
        == 0
    )

    posts = sdk.paradex.requests_for("POST", "orders")
    assert len(posts) == 1
    body = posts[0].json
    assert body["market"] == "BTC-USD-PERP"
    assert body["side"] == "BUY"
    assert body["size"] == "0.001"
    assert body["price"] == "50000"
    assert body["instruction"] == "GTC"
    assert body["type"] == "LIMIT"
    assert body["client_id"]
    assert body["signature"]
    assert posts[0].bearer == AUTH_TOKEN


def test_api_error_is_surfaced(sdk, run, capsys):
    """deg-1: a 5xx fails non-zero with the error surfaced."""
    sdk.paradex.overrides[("GET", "markets")] = httpx.Response(
        500, json={"error": "BOOM", "message": "server exploded", "data": None}
    )

    assert run("markets") != 0
    assert "error" in capsys.readouterr().err.lower()


def test_malformed_json_is_an_error(sdk, run, capsys):
    """deg-2/resp-1: a non-JSON body fails non-zero and renders no substitute data."""
    sdk.paradex.overrides[("GET", "markets")] = httpx.Response(
        200, text="<html>not json</html>"
    )

    assert run("markets") != 0
    captured = capsys.readouterr()
    assert "BTC-USD-PERP" not in captured.out
    assert "non-JSON" in captured.err


def test_non_json_on_an_authenticated_command(sdk, run, capsys):
    """resp-2: the schema-loaded account path also fails cleanly."""
    sdk.paradex.overrides[("GET", "account")] = httpx.Response(
        200, text="<html>not json</html>"
    )

    assert run("account") != 0
    assert "non-JSON" in capsys.readouterr().err


def test_deposit_plan_encodes_the_routed_call(sdk, l1, run, capsys):
    """dep-1: the plan is built from the served config and encodes depositWithMessage."""
    import json

    assert (
        run(
            "--json",
            "deposit",
            "plan",
            "--l1-address",
            "0x0f2598f9ba9a44a5782ca23b6b15a2535c9cb218",
            "--amount",
            "10",
            "--asset",
            "usdc",
        )
        == 0
    )

    payload = json.loads(capsys.readouterr().out)
    calldata = "".join(step.get("data", "") for step in payload["steps"])
    assert "be58b18e" in calldata  # depositWithMessage selector
    assert any(method == "eth_chainId" for method, _ in l1.calls)


def test_deposit_status_parses_a_receipt(sdk, l1, run, capsys):
    """dep-2: confirmations and the message nonce come from the receipt log."""
    import json

    from tests.paradex_cli.fakes import l1_receipt

    l1.receipts["0xl1tx"] = l1_receipt(nonce=34474, block=988)
    sdk.paradex.routes[("GET", "transfers")] = {
        "results": [
            {
                "id": "t1",
                "kind": "DEPOSIT",
                "status": "COMPLETED",
                "token": "USDC",
                "amount": "10",
                "external_txn_hash": "0xl1tx",
                "created_at": 1_700_000_000_000,
            }
        ]
    }

    assert (
        run(
            "--json",
            "deposit",
            "status",
            "--l1-address",
            "0x0f2598f9ba9a44a5782ca23b6b15a2535c9cb218",
        )
        == 0
    )

    payload = json.loads(capsys.readouterr().out)
    detail = payload["l1_transfers"]["0xl1tx"]
    assert detail["state"] == "mined"
    assert detail["message_nonce"] == 34474
    assert detail["block"] == 988
