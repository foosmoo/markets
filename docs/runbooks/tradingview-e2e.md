# TradingView MCP client end-to-end runbook

Part of [the runbooks](README.md).

A person-driven journey through the real TradingView MCP server, in the order the
client is meant to be used. It complements the automated layers:

| Layer | Command | Touches the network |
| --- | --- | --- |
| Offline suite | `make test` | no |
| Live suite (opt-in) | `make -C src/tradingview e2e` | yes, the real account |
| This runbook | manual | yes, plus a browser login |

There is **no testnet**: everything here hits the real TradingView account. The
one step that cannot be automated is approving the OAuth login in the browser.

> **Call budget.** Every tool call counts against your TradingView plan — roughly
> 10/day (Essential/legacy), 20 (Plus), 50 (Premium), 500 (Ultimate), or 500/day
> with an AI subscription. The full journey is ~11 calls, which is over an
> Essential budget; the **smoke variant** below is ~4. Prefer fewer `--json`
> invocations — each is another call.

## 0. Prerequisites

- `make install` has run at the repo root (installs `mcp` and `keyring`).
- A **paid** TradingView plan is active, and you can log in to tradingview.com.
- A desktop session with a **Secret Service keyring** backend (the tokens are
  never written to disk):

  ```bash
  .venv/bin/python -c "import keyring; print(keyring.get_keyring())"
  # expect something other than keyring.backends.fail.Keyring
  ```

## 1. Offline sanity first

```bash
make -C src/tradingview test      # 26 passed, 1 skipped, no network
```

## 2. Login (no tool calls)

```bash
.venv/bin/tradingview auth login
```

Expected: the authorization URL is printed (and your browser opens); after you
click **Allow**, the terminal prints `logged in to https://mcp.tradingview.com/mcp`.
If no browser opens, open the printed URL yourself on the same machine — the
redirect returns to a loopback port the CLI is listening on.

```bash
.venv/bin/tradingview auth status
# authenticated to https://mcp.tradingview.com/mcp
# scope: mcp:read mcp:tools
# expires_in: ~3600s
```

Running `auth login` again should complete with no browser prompt (the stored
tokens are still valid).

## 3. Discovery (~1 call)

```bash
.venv/bin/tradingview tools list
.venv/bin/tradingview --json tools list   # one more call; machine-readable
```

Record the number of tools — the set is in beta and may differ from the docs.

## 4. Read-only smoke (~4 calls, the recommended first pass)

```bash
.venv/bin/tradingview search apple
.venv/bin/tradingview ohlcv NASDAQ:AAPL --interval 1D --count 30
.venv/bin/tradingview technicals NASDAQ:AAPL
MARKETS_E2E=1 make -C src/tradingview e2e
```

That exercises the whole path — auth, discovery, a wrapped tool, and the gated
live test — inside an Essential-sized budget.

## 5. Full journey (~11 calls)

```bash
.venv/bin/tradingview search apple
.venv/bin/tradingview ohlcv NASDAQ:AAPL --interval 1D --count 30
.venv/bin/tradingview technicals NASDAQ:AAPL
.venv/bin/tradingview symbol NASDAQ:AAPL --columns close,change,volume
.venv/bin/tradingview news NASDAQ:AAPL --limit 5
.venv/bin/tradingview screener --market america --limit 5
.venv/bin/tradingview call get_economic_symbols      # a tool with no typed wrapper
```

Each line should print a table (a `total:` line then rows for the screener). Add
`--json` before the subcommand to see the raw payload for one of them.

## 6. Negative paths (1–2 calls)

```bash
.venv/bin/tradingview call does_not_exist            # error: …, exits non-zero
.venv/bin/tradingview ohlcv FAKE:NOPE.X              # the server's own error, surfaced
```

Confirm no made-up data is printed and the exit code is non-zero. If you have
spare quota, push past the daily limit and record the exact error text: the
rate/plan-limit shape is not yet pinned down (the MCP transport flattens the HTTP
status into a JSON-RPC error, so the client matches on the message).

## 7. Clean up

```bash
.venv/bin/tradingview auth logout
.venv/bin/tradingview auth status      # not authenticated, exits 1
```

## Recovery notes

- **`auth login` hangs.** The loopback callback never fired — check you opened
  the URL on the same machine, and that no firewall blocks `127.0.0.1`.
- **`error: no OS keyring backend is available`.** The login refuses rather than
  writing tokens in plaintext; start a session with a Secret Service provider.
- **`error: not logged in; run \`tradingview auth login\``.** Expected when a
  data command runs with no stored tokens.
- **`error: … rate or plan limit …`.** The daily call budget is spent; wait for
  the reset or raise the plan limit.
- **`error: HTTP 404 Not Found` at login.** The authorization server rejected
  the dynamic client registration; capture the message and treat it as a bug.
