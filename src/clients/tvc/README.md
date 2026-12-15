# tvc

![functional](../../../docs/assets/badges/functional.svg)

Ready for day-to-day read-only use: documented CLI, OAuth keyring auth, daily budget tracking, degraded-path tests, and opt-in live coverage.

A personal, read-only client for the official [TradingView MCP server](https://www.tradingview.com/mcp/docs) (`https://mcp.tradingview.com/mcp`).

It logs in with a TradingView account over OAuth 2.1 using the browser flow. Tokens are held in the **OS keyring**, never on disk. The CLI exposes the server's read-only tools via the `tvc` command.

Package: `src/clients/tvc/`. Tests: `tests/clients/tvc/`.

This package consumes an MCP server rather than building one, so nothing is named after the protocol. Transport uses the official MCP Python SDK (`mcp`).

```bash
# from the repository root
make install
make -C src/clients/tvc test
```

## Usage

```bash
.venv/bin/tvc auth login          # opens the browser; tokens -> OS keyring
.venv/bin/tvc auth status
.venv/bin/tvc tools list
.venv/bin/tvc search apple
.venv/bin/tvc ohlcv NASDAQ:AAPL --interval 1D --count 100
.venv/bin/tvc technicals NASDAQ:AAPL
.venv/bin/tvc screener --market america --filters '{"index":"S&P 500"}' --limit 10
.venv/bin/tvc news NASDAQ:AAPL
.venv/bin/tvc call mcp-tv-get-economic-calendar --args '{"countries":"US"}'
.venv/bin/tvc budget config        # plan, AI add-on, cap -> stored locally
.venv/bin/tvc budget show          # the stored settings, and where the cap came from
.venv/bin/tvc budget usage         # today's MCP call count against the cap
.venv/bin/tvc --dry-run ohlcv NASDAQ:AAPL   # print the call; send nothing
.venv/bin/tvc -H ohlcv NASDAQ:AAPL --count 5  # dates, not epoch seconds
```

Every command prints a table by default. Add `--json` for the raw payload. Global flags (`--url`, `--json`, `--daily-cap`, `--dry-run`, `-H/--human`) are accepted **before or after** the subcommand. `call <tool> --args <json>` reaches any tool the server exposes, so the typed wrappers (`ohlcv`, `search`, `symbol`, `technicals`, `screener`, `news`) are a convenience, not a gate.

## Notes

- **Personal use, on demand.** The TradingView terms forbid bulk downloads, storing data into a dataset, automated trading, and sharing the data. This tool fetches, prints, and discards. v1 is read-only (no watchlist or alert writes).
- **Configured daily budget.** Call volume counts against the TradingView plan's daily limit. The wire exposes no balance (`x-ratelimit-*` headers are a short-window counter). Run `tvc budget config` to store plan, AI add-on, and cap override at `$XDG_STATE_HOME/tradingview/budget.json` (`$TRADINGVIEW_STATE_DIR` overrides). The cap resolves as `--daily-cap`, then `$TRADINGVIEW_DAILY_LIMIT`, then that configuration, then `50`. `budget show` names the source, and a configuration older than 90 days prints a re-run hint.
- **Usage ledger.** The CLI records its own calls in the XDG state directory and `budget usage` reports them. Warnings at 80% and at the cap go to stderr. The count covers **only calls this package makes**, so treat it as a lower bound.
- **Rate limits.** A rate or plan limit returned by the server is reported and exits non-zero rather than retrying.
- **Exit codes:** `0` on success, `1` for an application error (no credentials, a rejected tool, a rate limit), `2` for a usage error (unknown flag, missing argument).
- **Credentials are keyed by server URL.** Pointing `--url` somewhere else means logging in again for that endpoint.
- **Budget day is UTC.** The count resets at 00:00 UTC (11:00 AEDT).
- **Testing.** There is no testnet, so the opt-in live test (`MARKETS_E2E=1`) hits the real account and needs a prior `auth login`. Remaining OAuth and failure paths run offline against loopback fakes.

## Related docs

- Runbook: [`docs/runbooks/tradingview-e2e.md`](../../../docs/runbooks/tradingview-e2e.md)
- Specs: [`docs/specs/clients/tvc/`](../../../docs/specs/clients/tvc/)
