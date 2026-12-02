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

> **Call budget.** Every tool call counts against your TradingView plan —
> 10/day (Essential/legacy), 20 (Plus), 50 (Premium), 500 (Ultimate), or 500/day
> with the AI add-on. The full journey is ~11 calls, which is over an Essential
> budget; on Premium's 50 it leaves room for real work. The **smoke variant**
> below is ~4. Prefer fewer `--json` invocations — each is another call.
>
> The `x-ratelimit-limit` / `x-ratelimit-remaining` response headers are a
> short-window request counter, **not** the daily quota (`remaining` recovers
> within a session), so track your own call count. Premium also lists separate
> AI quotas — 250 AI screener scans and 200 AI alert generations — and whether
> MCP screener and alert calls draw on those or on the 50 MCP requests is not
> yet verified.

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

Discovery is automatic: the MCP endpoint answers 401 with a resource-metadata
URL (`https://mcp.tradingview.com/.well-known/oauth-protected-resource/mcp`), the
authorization-server metadata is read from
`https://www.tradingview.com/.well-known/oauth-authorization-server`, and the
client registers itself (dynamic client registration) before the browser step.

## 3. Discovery (~1 call)

```bash
.venv/bin/tradingview tools list
.venv/bin/tradingview --json tools list   # one more call; machine-readable
```

As of 2026-11-30 the server lists **38** tools, and the names are **prefixed**
(`mcp-tv-get-ohlcv`, `mcp-watchlist-list-watchlists`, …). The docs' unprefixed
names still resolve as aliases, but the client warns "Tool X not listed by
server" on every call, so prefer the prefixed name when using `call`.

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
.venv/bin/tradingview screener --market america --filters '{"index":"S&P 500"}' --limit 5
.venv/bin/tradingview call mcp-tv-get-economic-symbols   # a tool with no typed wrapper
```

Each line should print a table (a `total:` line then rows for the screener). Add
`--json` before the subcommand to see the raw payload for one of them. A tool
that fails answers `{"error": …, "success": false}` inside an otherwise
successful MCP result; the CLI prints `error: …` and exits non-zero. The screener
needs a filter, a preset or a symbolset — the wrapper checks that locally rather
than spending a call on a rejection.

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

## 8. Watching the call budget

The allowance depends on the plan and drifts, so set it once:

```bash
.venv/bin/tradingview budget config                  # plan -> AI add-on -> cap override
.venv/bin/tradingview budget show                    # what is stored, and where the cap came from
```

Then, before a session that will spend calls:

```bash
.venv/bin/tradingview budget usage                   # today's count vs the cap (UTC)
.venv/bin/tradingview --json budget usage            # count, cap, remaining, source, day
.venv/bin/tradingview --dry-run ohlcv NASDAQ:AAPL    # print the call; send nothing
.venv/bin/tradingview -H ohlcv NASDAQ:AAPL --count 30  # dates instead of epochs
```

`budget config` stores the plan, the AI add-on, the resulting cap and the time it
was set in `$XDG_STATE_HOME/tradingview/budget.json` (override
`$TRADINGVIEW_STATE_DIR`). The cap resolves as `--daily-cap`, then
`$TRADINGVIEW_DAILY_LIMIT`, then that file, then a default of 50; `budget show`
names the winner, and a configuration older than 90 days is flagged so the plan
numbers get re-checked. Without a terminal, pass `--plan` (with optional `--ai`
and `--daily-cap`) instead of answering the prompts.

`budget usage` counts only the calls **this package** made — calls from Claude,
ChatGPT or any other MCP client on the same account are invisible, so read it as
a lower bound, not a balance. A warning goes to stderr when a call crosses 80% of
the cap and again at the cap, but the call still runs: the ledger is an estimate,
so it never blocks. The ledger is
`$XDG_STATE_HOME/tradingview/usage.json`; deleting it just resets the count. The
reset is 00:00 **UTC** — 11:00 local for AEDT — so the budget's "today" can be
yesterday on your calendar.

## Recovery notes

- **`auth login` hangs.** The loopback callback never fired — check you opened
  the URL on the same machine, and that no firewall blocks `127.0.0.1`.
- **`error: no OS keyring backend is available`.** The login refuses rather than
  writing tokens in plaintext; start a session with a Secret Service provider.
- **`error: not logged in; run \`tradingview auth login\``.** Expected when a
  data command runs with no stored tokens.
- **`error: … rate or plan limit …`.** The daily call budget is spent; wait for
  the reset or raise the plan limit.
- **`Registration failed: 404` at login.** Discovery was blocked before the real
  registration endpoint was reached, so the SDK fell back to guessing
  `<server-origin>/register`. TradingView's edge answers **403 to requests with
  no User-Agent**; the client always sends `markets-tradingview/…`, so a
  recurrence means that edge rule changed — debug-log the failing URL.
- **`403 Forbidden` from CloudFront.** Same cause: the edge rejected a UA-less
  request. Look for a proxy or gateway that strips `User-Agent`.
