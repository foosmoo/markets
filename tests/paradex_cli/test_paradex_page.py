import json
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from paradex_cli import page
from paradex_cli.page import PageError, render_page, serve_page

PLAN = {
    "l1_address": "0x1111111111111111111111111111111111111111",
    "l2_address": "0x" + "ab" * 31 + "c",
    "asset": "usdc",
    "amount": "10",
    "decimals": 6,
    "blocked": None,
    "warnings": ["heads up"],
    "max_cost_eth": "0.0004",
    "overhead_usd": 0.38,
    "overhead_pct": 3.8,
    "observations": {"chain_id": 1},
    "steps": [
        {
            "label": "approve USDC",
            "function": "approve",
            "to": "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48",
            "data": "0x095ea7b3" + "00" * 32,
            "value": "0x0",
            "gas": 56361,
        },
        {
            "label": "deposit USDC",
            "function": "deposit",
            "to": "0xE3cbE3A636AB6A754e9e41B12b09d09Ce9E53Db3",
            "data": "0xe2bbb158" + "11" * 32,
            "value": "0x2aa1efb94e000",
            "gas": 300000,
        },
    ],
}


def test_render_page_embeds_the_plan_and_chain():
    html = render_page(PLAN, etherscan_base="https://etherscan.io/tx/")

    assert html.startswith("<!doctype html>")
    assert "0xe2bbb158" + "11" * 32 in html
    assert PLAN["l2_address"] in html
    assert '"0x1"' in html  # chain id as a JS string
    assert "https://etherscan.io/tx/" in html
    assert "heads up" in html
    # The page must not carry anything that could be mistaken for a key.
    assert "private" not in html.lower()


def test_render_page_escapes_script_closers():
    html = render_page({**PLAN, "amount": "</script><script>alert(1)</script>"})
    assert "</script><script>alert" not in html
    assert "\\u003c/script" in html


def test_render_page_refuses_blocked_or_chainless_plans():
    with pytest.raises(PageError, match="blocked"):
        render_page({**PLAN, "blocked": "not enough USDC"})

    without_chain = {**PLAN, "observations": {}}
    with pytest.raises(PageError, match="chain id"):
        render_page(without_chain)


def test_serve_page_accepts_a_result_from_the_page(capsys):
    def opener(url):
        def post():
            time.sleep(0.3)
            body = json.dumps(
                {"account": "0x1", "txs": [{"label": "deposit USDC", "hash": "0xabc"}]}
            )
            request = urllib.request.Request(
                url + "result",
                data=body.encode(),
                headers={"content-type": "application/json"},
            )
            urllib.request.urlopen(request, timeout=5).read()

        threading.Thread(target=post, daemon=True).start()

    payload = serve_page(
        "<html>ok</html>", port=0, open_browser=True, timeout=10, opener=opener
    )

    assert payload["txs"][0]["hash"] == "0xabc"
    assert "signing page: http://127.0.0.1:" in capsys.readouterr().out


def test_serve_page_returns_none_on_timeout(capsys):
    payload = serve_page("<html>ok</html>", port=0, open_browser=False, timeout=0.4)

    assert payload is None
    assert "signing page:" in capsys.readouterr().out


def test_rendered_script_has_no_unterminated_string_literals():
    """A newline inside a JS string silently kills the whole page."""
    html = render_page(PLAN)
    script = html.split("<script>", 1)[1].split("</script>", 1)[0]
    for number, line in enumerate(script.splitlines(), start=1):
        for quote in ("'", '"'):
            if line.count(quote) % 2:
                raise AssertionError(
                    f"line {number} has an odd number of {quote}: {line!r}"
                )


def test_page_pins_the_fee_fields_from_the_plan():
    plan = {
        **PLAN,
        "steps": [
            {
                **PLAN["steps"][1],
                "eip1559": True,
                "max_fee_per_gas": 211748642,
                "max_priority_fee_per_gas": 105874321,
            },
        ],
    }

    html = render_page(plan)

    assert "tx.maxFeePerGas" in html
    assert "maxPriorityFeePerGas" in html


def test_page_offers_reconnect_and_locks_send_after_sending():
    html = render_page(PLAN)

    assert "Reconnect wallet" in html
    assert 'id="walletline"' in html
    assert "done = true" in html
    # Send must stay disabled once a transaction has been submitted.
    assert "el('send').disabled = done || !(" in html


def test_page_can_switch_the_wallet_network():
    html = render_page(PLAN)

    assert 'id="switch"' in html
    assert "wallet_switchEthereumChain" in html
    assert "wallet_addEthereumChain" in html
    assert '"0xaa36a7"' in html  # Sepolia, the plan's chain
    assert "el('switch').addEventListener" in html


TESTNET_PLAN = {**PLAN, "observations": {"chain_id": 11155111}}


def test_page_is_marked_as_testnet():
    html = render_page(dict(TESTNET_PLAN), env="testnet")

    assert '<html lang="en" class="env-testnet">' in html
    assert (
        'class="env-mainnet"' not in html
    )  # the CSS mentions it; the page must not use it
    assert "SEPOLIA TESTNET" in html and "no real funds" in html


def test_page_is_marked_as_mainnet():
    html = render_page(dict(PLAN), env="mainnet")

    assert 'class="env-mainnet"' in html
    assert "MAINNET" in html
    assert "no real funds" not in html


def test_page_derives_the_badge_from_the_chain_when_env_is_absent():
    sepolia = render_page(dict(TESTNET_PLAN))
    mainnet = render_page(dict(PLAN))

    assert "SEPOLIA TESTNET" in sepolia and 'class="env-testnet"' in sepolia
    assert "MAINNET" in mainnet and 'class="env-mainnet"' in mainnet


def test_chain_wins_over_a_mismatched_env_label():
    """A testnet chain must never be presented as mainnet."""
    html = render_page(dict(TESTNET_PLAN), env="mainnet")

    assert 'class="env-testnet"' in html
    assert "no real funds" in html


def test_unknown_chain_falls_back_to_the_env_name():
    html = render_page({**PLAN, "observations": {"chain_id": 1234}}, env="nightly")

    assert "NIGHTLY" in html and "1234" in html


def test_send_is_gated_on_a_matching_account_not_merely_a_connected_one():
    """A mismatched account must not leave Send clickable."""
    html = render_page(PLAN)

    assert "!(accountOk && el('ack').checked && needed)" in html
    assert "let accountOk = false;" in html
    assert "accountOk = true;" in html
    assert "accountOk = false;" in html


def test_account_mismatch_says_how_to_recover():
    html = render_page(PLAN)

    assert "then click Reconnect wallet" in html


def _post_result(url, body):
    request = urllib.request.Request(
        url + "result",
        data=body,
        headers={"content-type": "application/json"},
    )
    urllib.request.urlopen(request, timeout=5).read()


def test_handler_serves_index_and_404s_unknown_paths():
    seen = {}

    def opener(url):
        def run():
            time.sleep(0.2)
            seen["root"] = urllib.request.urlopen(url, timeout=5).read()
            seen["index"] = urllib.request.urlopen(url + "index.html", timeout=5).read()
            try:
                urllib.request.urlopen(url + "nope", timeout=5)
                seen["nope"] = 200
            except urllib.error.HTTPError as exc:
                seen["nope"] = exc.code
            _post_result(url, json.dumps({"ok": True}).encode())

        threading.Thread(target=run, daemon=True).start()

    payload = serve_page(
        "<html>ok</html>", port=0, open_browser=True, timeout=10, opener=opener
    )

    assert seen["root"] == b"<html>ok</html>"
    assert seen["index"] == b"<html>ok</html>"
    assert seen["nope"] == 404
    assert payload == {"ok": True}


def test_handler_rejects_posts_to_other_paths():
    seen = {}

    def opener(url):
        def run():
            time.sleep(0.2)
            request = urllib.request.Request(
                url + "wrong",
                data=b"{}",
                headers={"content-type": "application/json"},
            )
            try:
                urllib.request.urlopen(request, timeout=5)
                seen["wrong"] = 200
            except urllib.error.HTTPError as exc:
                seen["wrong"] = exc.code
            _post_result(url, json.dumps({"ok": True}).encode())

        threading.Thread(target=run, daemon=True).start()

    payload = serve_page(
        "<html>ok</html>", port=0, open_browser=True, timeout=10, opener=opener
    )

    assert seen["wrong"] == 404
    assert payload == {"ok": True}


def test_handler_treats_an_invalid_json_body_as_an_error_payload():
    def opener(url):
        def run():
            time.sleep(0.2)
            _post_result(url, b"{not json")

        threading.Thread(target=run, daemon=True).start()

    payload = serve_page(
        "<html>ok</html>", port=0, open_browser=True, timeout=10, opener=opener
    )

    assert payload == {"error": "invalid JSON"}


def test_serve_page_returns_none_on_keyboard_interrupt(monkeypatch):
    class InterruptingServer(ThreadingHTTPServer):
        def serve_forever(self, *args, **kwargs):
            raise KeyboardInterrupt

    monkeypatch.setattr(page, "ThreadingHTTPServer", InterruptingServer)

    assert serve_page("<html>ok</html>", port=0, open_browser=False, timeout=5) is None
