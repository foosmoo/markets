"""Render and serve a local page that signs a deposit plan with an EVM wallet.

The page is a single self-contained HTML document with the plan baked in. It
uses the injected provider (``window.ethereum``) to send the approve and
deposit transactions in order and waits for each receipt. Nothing is signed
here: the wallet does that, and the private key never reaches this process.

Serving is deliberately local-only (``127.0.0.1``) and the result is posted
back to the CLI so it can print the transaction hashes.
"""

from __future__ import annotations

import json
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

DEFAULT_PAGE_TIMEOUT: float = 900.0

_PAGE_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Paradex deposit</title>
<style>
  :root { color-scheme: light dark; }
  body { font: 15px/1.5 ui-monospace, SFMono-Regular, Menlo, monospace;
         margin: 2rem auto; max-width: 60rem; padding: 0 1rem; }
  h1 { font-size: 1.2rem; }
  table { border-collapse: collapse; width: 100%; margin: 1rem 0; }
  th, td { text-align: left; padding: .35rem .5rem; border-bottom: 1px solid #8884; }
  td.num, th.num { text-align: right; }
  dl { display: grid; grid-template-columns: max-content 1fr; gap: .2rem 1rem; }
  dt { opacity: .7; }
  dd { margin: 0; overflow-wrap: anywhere; }
  .warn { border: 1px solid #c90; background: #c9000011; padding: .5rem .75rem; margin: .5rem 0; }
  .blocked { border: 1px solid #c33; background: #c3300011; padding: .5rem .75rem; }
  button { font: inherit; padding: .5rem .9rem; margin-right: .5rem; }
  pre { background: #8881; padding: .75rem; white-space: pre-wrap; }
  .hint { opacity: .7; }
</style>
</head>
<body>
<h1>Paradex deposit</h1>
<dl id="summary"></dl>
<div id="warnings"></div>
<table id="steps"><thead><tr>
  <th>Step</th><th>Contract</th><th class="num">Value (ETH)</th><th class="num">Gas</th>
</tr></thead><tbody></tbody></table>
<p><label><input type="checkbox" id="ack"> I have checked the destination address and the amount</label></p>
<button id="connect">Connect wallet</button>
<button id="send" disabled>Send transactions</button>
<pre id="log"></pre>
<p class="hint">Keep this tab open until every transaction is confirmed. The wallet signs; this page holds no keys.</p>
<script>
const PLAN = __PLAN_JSON__;
const CHAIN_ID = __CHAIN_ID__;
const ETHERSCAN = __ETHERSCAN__;
let account = null;

const el = (id) => document.getElementById(id);
function log(message) { el('log').textContent += message + "\\n"; }

function weiToEth(hex) {
  try { return (BigInt(hex) / 10n ** 12n).toString() / 1e6; } catch (e) { return hex; }
}

function render() {
  const rows = [
    ["network", "chain " + PLAN.observations.chain_id],
    ["l1 wallet", PLAN.l1_address],
    ["l2 recipient", PLAN.l2_address],
    ["asset", PLAN.asset.toUpperCase()],
    ["amount", PLAN.amount],
    ["max cost", PLAN.max_cost_eth + " ETH"],
  ];
  if (PLAN.overhead_usd !== null && PLAN.overhead_usd !== undefined) {
    rows.push(["est. overhead", "$" + PLAN.overhead_usd.toFixed(2)
      + (PLAN.overhead_pct ? " (" + PLAN.overhead_pct.toFixed(1) + "% of the deposit)" : "")]);
  }
  const dl = el('summary');
  for (const [key, value] of rows) {
    const dt = document.createElement('dt'); dt.textContent = key;
    const dd = document.createElement('dd'); dd.textContent = value;
    dl.append(dt, dd);
  }

  const body = document.querySelector('#steps tbody');
  for (const step of PLAN.steps) {
    const tr = document.createElement('tr');
    const cells = [[step.label, ''], [step.to, ''],
      [weiToEth(step.value), 'num'], [step.gas.toLocaleString(), 'num']];
    for (const [text, cls] of cells) {
      const td = document.createElement('td');
      td.textContent = text;
      if (cls) td.className = cls;
      tr.append(td);
    }
    body.append(tr);
  }

  if (PLAN.blocked) {
    const box = document.createElement('div');
    box.className = 'blocked';
    box.textContent = 'BLOCKED: ' + PLAN.blocked;
    el('warnings').append(box);
  }
  for (const warning of PLAN.warnings) {
    const box = document.createElement('div');
    box.className = 'warn';
    box.textContent = warning;
    el('warnings').append(box);
  }
}

function refreshSend() {
  el('send').disabled = !(account && el('ack').checked && PLAN.steps.length);
}

async function connect() {
  if (!window.ethereum) { log('No injected wallet found. Install MetaMask and reload.'); return; }
  try {
    const accounts = await window.ethereum.request({ method: 'eth_requestAccounts' });
    account = accounts[0];
    const chainId = await window.ethereum.request({ method: 'eth_chainId' });
    log('connected ' + account);
    if (chainId.toLowerCase() !== CHAIN_ID) {
      log('wrong network: wallet is on ' + chainId + ', expected ' + CHAIN_ID);
      account = null;
    } else if (account.toLowerCase() !== PLAN.l1_address) {
      log('warning: connected account does not match the planned l1 wallet ' + PLAN.l1_address);
    }
  } catch (error) {
    log('connect failed: ' + error.message);
  }
  refreshSend();
}

async function receipt(hash) {
  for (;;) {
    const found = await window.ethereum.request({ method: 'eth_getTransactionReceipt', params: [hash] });
    if (found) { return found; }
    await new Promise((resolve) => setTimeout(resolve, 3000));
  }
}

async function send() {
  el('send').disabled = true;
  const sent = [];
  try {
    for (const step of PLAN.steps) {
      log('sending ' + step.label + ' ...');
      const hash = await window.ethereum.request({
        method: 'eth_sendTransaction',
        params: [{ from: account, to: step.to, data: step.data, value: step.value, gas: '0x' + step.gas.toString(16) }],
      });
      log(step.label + ' submitted ' + hash + (ETHERSCAN ? '\\n  ' + ETHERSCAN + hash : ''));
      const found = await receipt(hash);
      log(step.label + ' mined, status ' + found.status);
      if (found.status !== '0x1') { log(step.label + ' reverted; stopping.'); return; }
      sent.push({ label: step.label, hash });
    }
    log('all transactions confirmed');
    await fetch('/result', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ account: account, txs: sent }),
    });
    log('done - you can close this tab');
  } catch (error) {
    log('failed: ' + (error.message || error));
    el('send').disabled = false;
  }
}

render();
el('connect').addEventListener('click', connect);
el('ack').addEventListener('change', refreshSend);
el('send').addEventListener('click', send);
</script>
</body>
</html>
"""


class PageError(ValueError):
    """Raised when a page cannot be rendered or served."""


def render_page(plan: dict[str, Any], *, etherscan_base: str | None = None) -> str:
    """Return a self-contained HTML document that signs *plan*."""
    chain = plan.get("observations", {}).get("chain_id")
    if not chain:
        raise PageError("plan has no chain id; cannot render a signing page")
    if plan.get("blocked"):
        raise PageError(f"plan is blocked: {plan['blocked']}")

    plan_json = json.dumps(plan, sort_keys=True).replace("<", "\\u003c")
    return (
        _PAGE_TEMPLATE.replace("__PLAN_JSON__", plan_json)
        .replace("__CHAIN_ID__", json.dumps(hex(int(chain))))
        .replace("__ETHERSCAN__", json.dumps(etherscan_base or ""))
    )


def _handler_for(html: bytes, result: dict[str, Any], on_result: Any) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args: Any) -> None:  # keep the CLI output clean
            return

        def _send(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("content-type", content_type)
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
            if self.path in ("/", "/index.html"):
                self._send(200, html, "text/html; charset=utf-8")
            else:
                self._send(404, b"not found", "text/plain; charset=utf-8")

        def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
            if self.path != "/result":
                self._send(404, b"not found", "text/plain; charset=utf-8")
                return
            length = int(self.headers.get("content-length") or 0)
            raw = self.rfile.read(length) if length else b""
            try:
                result["payload"] = json.loads(raw or b"{}")
            except json.JSONDecodeError:
                result["payload"] = {"error": "invalid JSON"}
            self._send(200, b"ok", "text/plain; charset=utf-8")
            on_result()

    return Handler


def serve_page(
    html: str,
    *,
    host: str = "127.0.0.1",
    port: int = 0,
    open_browser: bool = True,
    timeout: float = DEFAULT_PAGE_TIMEOUT,
    opener: Any = None,
) -> dict[str, Any] | None:
    """Serve *html* on localhost until the page posts a result or times out.

    Returns the posted payload, or ``None`` if it timed out or was interrupted.
    """
    result: dict[str, Any] = {}
    server_box: dict[str, ThreadingHTTPServer] = {}

    def stop() -> None:
        server = server_box.get("server")
        if server is not None:
            threading.Thread(target=server.shutdown, daemon=True).start()

    handler_class = _handler_for(html.encode("utf-8"), result, stop)
    server = ThreadingHTTPServer((host, port), handler_class)
    server.daemon_threads = True
    server_box["server"] = server

    bound_port = server.server_address[1]
    url = f"http://{host}:{bound_port}/"
    print(f"signing page: {url}")

    timer = threading.Timer(timeout, stop)
    timer.daemon = True
    timer.start()
    if open_browser:
        (opener or webbrowser.open)(url)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        timer.cancel()
        server.server_close()

    return result.get("payload")


__all__ = ["DEFAULT_PAGE_TIMEOUT", "PageError", "render_page", "serve_page"]