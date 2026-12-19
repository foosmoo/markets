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
<html lang="en" class="__BODY_CLASS__">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Paradex deposit</title>
<style>
  :root { color-scheme: light dark; }
  body { font: 15px/1.5 ui-monospace, SFMono-Regular, Menlo, monospace;
         margin: 2rem auto; max-width: 62rem; padding: 0 1rem; }
  h1 { font-size: 1.15rem; }
  #status { padding: .8rem 1rem; margin: 1rem 0; border: 1px solid #8886;
            border-radius: 6px; background: #8881; font-weight: 600; }
  .envbar { color: #fff; padding: .45rem .8rem; border-radius: 6px;
            font-weight: 700; letter-spacing: .06em; display: inline-block; }
  body.env-mainnet .envbar { background: #1d4ed8; }
  body.env-testnet .envbar { background: #b45309; }
  body.env-testnet #status { border-color: #b45309; }
  body.env-testnet dl { border-left: 4px solid #b45309; padding-left: .75rem; }
  body.env-testnet table { border-top: 2px solid #b45309; }
  #status.ok { border-color: #2a2; background: #2a200011; }
  #status.warn2 { border-color: #c90; background: #c9000011; }
  #status.bad { border-color: #c33; background: #c3300011; }
  table { border-collapse: collapse; width: 100%; margin: 1rem 0; }
  th, td { text-align: left; padding: .35rem .5rem; border-bottom: 1px solid #8884; }
  td.num, th.num { text-align: right; }
  dl { display: grid; grid-template-columns: max-content 1fr; gap: .2rem 1rem; }
  dt { opacity: .7; }
  dd { margin: 0; overflow-wrap: anywhere; }
  .warn { border: 1px solid #c90; background: #c9000011; padding: .5rem .75rem; margin: .4rem 0; }
  .muted { opacity: .75; }
  button { font: inherit; padding: .55rem .95rem; margin: .5rem .5rem .5rem 0; }
  button:disabled { opacity: .5; }
  pre { background: #8881; padding: .75rem; white-space: pre-wrap; }
</style>
</head>
<body>
<div class="envbar">__ENV_BADGE__</div>
<h1>Paradex deposit &mdash; <span id="headline"></span></h1>
<div id="status">Loading...</div>
<dl id="summary"></dl>
<div id="warnings"></div>
<table id="steps"><thead><tr>
  <th>Step</th><th>Contract</th><th class="num">Value (ETH)</th><th class="num">Gas</th>
</tr></thead><tbody></tbody></table>
<p id="walletline" class="muted">No wallet connected.</p>
<p class="muted">Click Connect wallet once, then tick the box and click Send. Your wallet will ask
you to approve each step below, in order. If nothing seems to happen, look for a wallet popup
behind this window. Use Reconnect wallet if you switched accounts.</p>
<p><label><input type="checkbox" id="ack"> I have checked the destination address and the amount</label></p>
<button id="connect">Connect wallet</button>
<button id="switch" hidden>Switch network</button>
<button id="send" disabled>Send transactions</button>
<pre id="log"></pre>
<p class="muted">Keep this tab open until every transaction is confirmed.
This page holds no keys; the wallet signs.</p>
<script>
const PLAN = __PLAN_JSON__;
const CHAIN_ID = __CHAIN_ID__;
const ETHERSCAN = __ETHERSCAN__;
let account = null;
let accountOk = false;  // connected, on the right chain, and the planned wallet
let done = false;

const NETWORKS = {
  "0x1": { name: "Ethereum", rpc: ["https://ethereum-rpc.publicnode.com"],
    explorer: ["https://etherscan.io"], currency: { name: "Ether", symbol: "ETH", decimals: 18 } },
  "0xaa36a7": { name: "Sepolia", rpc: ["https://ethereum-sepolia-rpc.publicnode.com"],
    explorer: ["https://sepolia.etherscan.io"], currency: { name: "Sepolia Ether", symbol: "ETH", decimals: 18 } },
};

const el = (id) => document.getElementById(id);
function log(message) { el('log').textContent += message + "\\n"; }
function short(value) { return value ? value.slice(0, 6) + "..." + value.slice(-4) : "(none)"; }
function setStatus(text, kind) { el('status').textContent = text; el('status').className = kind || ""; }

function weiToEth(hex) {
  try { return (BigInt(hex) / 10n ** 12n).toString() / 1e6; } catch (e) { return hex; }
}

function render() {
  el('headline').textContent = PLAN.asset.toUpperCase() + " " + PLAN.amount;
  const rows = [
    ["network", "chain " + PLAN.observations.chain_id],
    ["l1 wallet", PLAN.l1_address],
    ["l2 recipient", PLAN.l2_address],
    ["amount", PLAN.amount + " " + PLAN.asset.toUpperCase()],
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
    box.className = 'warn';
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
  const needed = PLAN.steps.length;
  const connected = Boolean(account);
  el('connect').textContent = connected ? 'Reconnect wallet' : 'Connect wallet';
  el('walletline').textContent = connected
    ? 'Wallet connected: ' + account
    : 'No wallet connected.';
  // Once anything has been submitted the plan is spent; a reconnect must not
  // be able to re-enable Send and deposit twice.
  el('send').disabled = done || !(accountOk && el('ack').checked && needed);
  el('send').textContent = done
    ? 'Sent'
    : 'Send ' + needed + ' transaction' + (needed === 1 ? '' : 's');
}

function applyAccount(chainId) {
  accountOk = false;
  if (!account) {
    setStatus('Wallet detected. Click "Connect wallet" and approve the request in your wallet.', 'warn2');
    return;
  }
  const target = NETWORKS[CHAIN_ID];
  if (String(chainId).toLowerCase() !== CHAIN_ID) {
    setStatus('Connected ' + short(account) + ' but the wallet is on chain ' + chainId
      + '; this plan needs ' + (target ? target.name : CHAIN_ID) + '.', 'bad');
    el('switch').hidden = false;
    el('switch').textContent = 'Switch to ' + (target ? target.name : CHAIN_ID);
    account = null;
    return;
  }
  el('switch').hidden = true;
  if (account.toLowerCase() !== PLAN.l1_address) {
    setStatus('Connected ' + short(account) + ', which does not match the planned wallet '
      + short(PLAN.l1_address) + '. Switch accounts in your wallet, then click Reconnect wallet.', 'bad');
    return;
  }
  accountOk = true;
  setStatus('Ready: ' + short(account) + ' on chain ' + CHAIN_ID
    + '. Tick the box, then click Send.', 'ok');
}

async function refresh() {
  if (!window.ethereum) {
    setStatus('No wallet detected. Open this page in a browser where your wallet extension is installed.', 'bad');
    el('connect').disabled = true;
    refreshSend();
    return;
  }
  el('connect').disabled = false;
  try {
    const accounts = await window.ethereum.request({ method: 'eth_accounts' });
    const chainId = await window.ethereum.request({ method: 'eth_chainId' });
    account = accounts[0] || null;
    applyAccount(chainId);
  } catch (error) {
    setStatus('Could not read the wallet: ' + error.message, 'bad');
  }
  refreshSend();
}

async function switchNetwork() {
  const target = NETWORKS[CHAIN_ID];
  try {
    await window.ethereum.request({ method: 'wallet_switchEthereumChain', params: [{ chainId: CHAIN_ID }] });
  } catch (error) {
    const unknown = error && (error.code === 4902 || error.code === -32603);
    if (!unknown || !target) { setStatus('Switch failed: ' + (error.message || error), 'bad'); return; }
    setStatus('Adding ' + target.name + ' to your wallet...', 'warn2');
    try {
      await window.ethereum.request({ method: 'wallet_addEthereumChain',
        params: [{ chainId: CHAIN_ID, chainName: target.name, rpcUrls: target.rpc,
          blockExplorerUrls: target.explorer, nativeCurrency: target.currency }] });
    } catch (addError) {
      setStatus('Could not add ' + target.name + ': ' + (addError.message || addError), 'bad');
      return;
    }
  }
  await refresh();
}

async function connect() {
  if (!window.ethereum) {
    setStatus('No wallet detected. Open this page in a browser where your wallet extension is installed.', 'bad');
    return;
  }
  setStatus('Waiting for your wallet to approve the connection...', 'warn2');
  try {
    const accounts = await window.ethereum.request({ method: 'eth_requestAccounts' });
    const chainId = await window.ethereum.request({ method: 'eth_chainId' });
    account = accounts[0] || null;
    log('connected ' + account);
    applyAccount(chainId);
  } catch (error) {
    setStatus('Connect failed: ' + error.message, 'bad');
    log('connect failed: ' + error.message);
  }
  refreshSend();
}

function waitReceipt(hash, attempts) {
  return new Promise((resolve) => {
    let tries = 0;
    function poll() {
      window.ethereum.request({ method: 'eth_getTransactionReceipt', params: [hash] })
        .then((found) => {
          if (found) { resolve(found); return; }
          tries += 1;
          if (tries >= attempts) { resolve(null); return; }
          setTimeout(poll, 3000);
        })
        .catch(() => resolve(null));
    }
    poll();
  });
}

async function postResult(payload) {
  try {
    await fetch('/result', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(payload),
    });
    log('handed the transaction hashes to the CLI');
  } catch (error) {
    log('could not reach the CLI: ' + error.message);
  }
}

async function send() {
  el('send').disabled = true;
  const total = PLAN.steps.length;
  const sent = [];
  try {
    for (let index = 0; index < total; index += 1) {
      const step = PLAN.steps[index];
      const isLast = index === total - 1;
      setStatus('Step ' + (index + 1) + ' of ' + total + ': ' + step.label
        + ' - approve the prompt in your wallet.', 'warn2');
      log('sending ' + step.label + ' ...');
      const tx = { from: account, to: step.to, data: step.data, value: step.value,
        gas: '0x' + step.gas.toString(16) };
      if (step.eip1559) {
        tx.maxFeePerGas = '0x' + step.max_fee_per_gas.toString(16);
        tx.maxPriorityFeePerGas = '0x' + step.max_priority_fee_per_gas.toString(16);
      }
      const hash = await window.ethereum.request({ method: 'eth_sendTransaction', params: [tx] });
      sent.push({ label: step.label, hash });
      done = true;
      refreshSend();
      log(step.label + ' submitted ' + hash);
      if (ETHERSCAN) { log('  ' + ETHERSCAN + hash); }

      if (isLast) {
        setStatus('Step ' + (index + 1) + ' of ' + total + ': ' + step.label + ' submitted ('
          + short(hash) + '). Handing off to the CLI, which checks the chain directly.', 'warn2');
        await postResult({ account: account, txs: sent });
        setStatus('Submitted. The CLI is confirming on chain; see your terminal.', 'ok');
        const found = await waitReceipt(hash, 60);
        if (found) { log(step.label + ' mined, status ' + found.status); }
        return;
      }

      setStatus('Step ' + (index + 1) + ' of ' + total + ': ' + step.label + ' submitted ('
        + short(hash) + '); waiting for it to be mined.', 'warn2');
      const found = await waitReceipt(hash, 100);
      if (!found) {
        setStatus(step.label + ' was not seen on chain within a few minutes; it may have been '
          + 'dropped before broadcast. Nothing further was sent.', 'bad');
        log(step.label + ' not seen after several minutes');
        await postResult({ account: account, txs: sent, note: step.label + ' not mined' });
        return;
      }
      log(step.label + ' mined, status ' + found.status);
      if (found.status !== '0x1') {
        setStatus(step.label + ' reverted on chain; nothing further was sent.', 'bad');
        await postResult({ account: account, txs: sent, note: step.label + ' reverted' });
        return;
      }
    }
  } catch (error) {
    setStatus('Failed: ' + (error.message || error), 'bad');
    log('failed: ' + (error.message || error));
    refreshSend();
  }
}

render();
if (window.ethereum && window.ethereum.on) {
  window.ethereum.on('accountsChanged', refresh);
  window.ethereum.on('chainChanged', refresh);
}
el('connect').addEventListener('click', connect);
el('switch').addEventListener('click', switchNetwork);
el('ack').addEventListener('change', refreshSend);
el('send').addEventListener('click', send);
refresh();
</script>
</body>
</html>
"""


class PageError(ValueError):
    """Raised when a page cannot be rendered or served."""


NETWORK_LABELS: dict[int, str] = {
    1: "MAINNET",
    11155111: "SEPOLIA TESTNET",
}


def render_page(
    plan: dict[str, Any],
    *,
    etherscan_base: str | None = None,
    env: str | None = None,
) -> str:
    """Return a self-contained HTML document that signs *plan*."""
    chain = plan.get("observations", {}).get("chain_id")
    if not chain:
        raise PageError("plan has no chain id; cannot render a signing page")
    if plan.get("blocked"):
        raise PageError(f"plan is blocked: {plan['blocked']}")

    plan_json = json.dumps(plan, sort_keys=True).replace("<", "\\u003c")
    # The chain you sign on decides this, not the env label: a mismatch between
    # the two should not be able to describe a testnet plan as mainnet.
    chain_id = int(chain)
    is_testnet = chain_id != 1
    label = NETWORK_LABELS.get(chain_id) or (
        f"{env.upper()} \u00b7 CHAIN {chain_id}" if env else f"CHAIN {chain_id}"
    )
    badge = f"{label} \u2014 no real funds" if is_testnet else label
    return (
        _PAGE_TEMPLATE.replace("__PLAN_JSON__", plan_json)
        .replace("__CHAIN_ID__", json.dumps(hex(int(chain))))
        .replace("__ETHERSCAN__", json.dumps(etherscan_base or ""))
        .replace("__BODY_CLASS__", "env-testnet" if is_testnet else "env-mainnet")
        .replace("__ENV_BADGE__", badge)
    )


def _handler_for(
    html: bytes, result: dict[str, Any], on_result: Any
) -> type[BaseHTTPRequestHandler]:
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
    label: str | None = None,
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
    print(f"signing page: {url}" + (f"  ({label})" if label else ""), flush=True)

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
