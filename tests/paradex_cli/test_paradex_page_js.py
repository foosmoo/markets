"""Execute the signing page's JavaScript, not just grep it.

The page's two historic bugs — a syntax error that left it dead, and Send
staying enabled on a mismatched account — were caught by eye because no test ran
the script. This module extracts the real ``<script>`` from a rendered page and
runs it under quickjs with a DOM/provider stub, then drives the logic and
asserts what a user would see.

Hermetic: no browser, no network. ``quickjs`` is a test dependency.
"""

from __future__ import annotations

import json
import re

import quickjs

from paradex_cli import page

PLAN = {
    "l1_address": "0x1111111111111111111111111111111111111111",
    "l2_address": "0x" + "ab" * 31 + "c",
    "asset": "usdc",
    "amount": "10",
    "decimals": 6,
    "blocked": None,
    "warnings": [],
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
            "eip1559": True,
            "max_fee_per_gas": 20_000_000_000,
            "max_priority_fee_per_gas": 1_000_000_000,
        },
        {
            "label": "deposit USDC",
            "function": "deposit",
            "to": "0xE3cbE3A636AB6A754e9e41B12b09d09Ce9E53Db3",
            "data": "0xe2bbb158" + "11" * 32,
            "value": "0x2aa1efb94e000",
            "gas": 300000,
            "eip1559": True,
            "max_fee_per_gas": 20_000_000_000,
            "max_priority_fee_per_gas": 1_000_000_000,
        },
    ],
}

TESTNET_PLAN = {**PLAN, "observations": {"chain_id": 11155111}}

PREAMBLE = r"""
var elements = {};
function makeEl(id) {
  return {
    id: id, textContent: '', className: '', disabled: false, checked: false,
    hidden: false, _handlers: {},
    addEventListener: function (event, handler) { this._handlers[event] = handler; },
    append: function () {},
  };
}
var document = {
  getElementById: function (id) { return elements[id] || (elements[id] = makeEl(id)); },
  createElement: function (tag) { return makeEl(tag); },
  querySelector: function (selector) { return elements[selector] || (elements[selector] = makeEl(selector)); },
};
var window = globalThis;
var timers = [];
function setTimeout(fn, ms) { timers.push(fn); return timers.length; }
var posts = [];
function fetch(url, opts) { posts.push({ url: url, opts: opts }); return Promise.resolve({ ok: true }); }
"""

PROVIDER = r"""
window.ethereum = {
  requests: [],
  handlers: {},
  on: function (event, handler) { this.handlers[event] = handler; },
  request: function (payload) {
    this.requests.push(payload);
    var method = payload.method;
    if (method === 'eth_accounts' || method === 'eth_requestAccounts') return Promise.resolve([PLAN.l1_address]);
    if (method === 'eth_chainId') return Promise.resolve(CHAIN_ID);
    if (method === 'eth_sendTransaction') return Promise.resolve('0xhash' + this.requests.length);
    if (method === 'eth_getTransactionReceipt') return Promise.resolve({ status: '0x1' });
    if (method === 'wallet_switchEthereumChain' || method === 'wallet_addEthereumChain') return Promise.resolve(null);
    return Promise.resolve(null);
  }
};
"""


class PageJs:
    """A rendered page's script, running against a DOM stub."""

    def __init__(self, plan: dict, *, install_wallet: bool = True):
        match = re.search(
            r"<script>(.*?)</script>", page.render_page(plan), re.S | re.IGNORECASE
        )
        assert match, "the rendered page has no script block"
        self.ctx = quickjs.Context()
        self.ctx.eval(PREAMBLE)
        self.ctx.eval(match.group(1))  # a syntax error fails here, on purpose
        if install_wallet:
            self.ctx.eval(PROVIDER)
            self.ctx.eval("refresh()")
            self.drain()

    def eval(self, source):
        return self.ctx.eval(source)

    def drain(self, limit: int = 1000) -> None:
        count = 0
        while self.ctx.execute_pending_job():
            count += 1
            if count > limit:
                raise AssertionError("microtask loop did not settle")

    def text(self, element: str) -> str:
        return self.eval(f"el({element!r}).textContent")

    def disabled(self, element: str) -> bool:
        return self.eval(f"el({element!r}).disabled")

    def requests(self) -> list[dict]:
        return json.loads(self.eval("JSON.stringify(window.ethereum.requests)"))


def test_page_script_evaluates():
    """The script parses and runs; this is the syntax-error guard."""
    js = PageJs(PLAN)

    assert js.eval("typeof applyAccount") == "function"
    assert js.eval("typeof send") == "function"


def test_matching_account_enables_send_only_after_ack():
    js = PageJs(PLAN)

    assert "Ready" in js.text("status")
    assert js.disabled("send") is True  # the acknowledgement is not ticked

    js.eval("el('ack').checked = true; refreshSend();")
    assert js.disabled("send") is False

    js.eval("el('ack').checked = false; refreshSend();")
    assert js.disabled("send") is True


def test_mismatched_account_keeps_send_disabled():
    """The historic bug: Send must stay disabled for a different wallet."""
    js = PageJs(PLAN)

    js.eval(
        "account = '0x2222222222222222222222222222222222222222'; applyAccount('0x1');"
    )
    js.eval("el('ack').checked = true; refreshSend();")

    assert "does not match" in js.text("status")
    assert js.disabled("send") is True


def test_wrong_chain_offers_switch_and_disables_send():
    js = PageJs(TESTNET_PLAN)

    js.eval("applyAccount('0x1'); el('ack').checked = true; refreshSend();")

    assert "wallet is on chain" in js.text("status")
    assert js.eval("el('switch').hidden") is False
    assert "Switch" in js.text("switch")
    assert js.disabled("send") is True


def test_send_builds_one_transaction_per_step_and_reports_the_hashes():
    js = PageJs(PLAN)
    js.eval("el('ack').checked = true; refreshSend();")

    js.eval("send()")
    js.drain()

    sends = [r for r in js.requests() if r["method"] == "eth_sendTransaction"]
    assert len(sends) == len(PLAN["steps"])
    first = sends[0]["params"][0]
    assert first["to"] == PLAN["steps"][0]["to"]
    assert first["data"] == PLAN["steps"][0]["data"]
    assert first["gas"] == hex(PLAN["steps"][0]["gas"])
    assert first["maxFeePerGas"] == hex(PLAN["steps"][0]["max_fee_per_gas"])
    assert first["maxPriorityFeePerGas"] == hex(
        PLAN["steps"][0]["max_priority_fee_per_gas"]
    )

    posted = json.loads(js.eval("JSON.stringify(posts)"))
    results = [p for p in posted if p["url"] == "/result"]
    assert len(results) == 1
    body = json.loads(results[0]["opts"]["body"])
    assert [tx["label"] for tx in body["txs"]] == [
        step["label"] for step in PLAN["steps"]
    ]
    assert all(tx["hash"].startswith("0xhash") for tx in body["txs"])


def test_no_wallet_disables_connect_and_says_so():
    js = PageJs(PLAN, install_wallet=False)

    assert "No wallet detected" in js.text("status")
    assert js.disabled("connect") is True
