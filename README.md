# markets

Five Python 3.14 tools, all packages under `src/` with tests under `tests/`, sharing one `.venv`.

## Development

```bash
# from the repository root
make install      # create .venv, install requirements and the packages (editable)
make test         # run every project's tests
make coverage     # per-project line coverage
```

CI runs on Python 3.14 for pull requests and pushes to `develop` and `main`: `make install` + `make test`, a `pre-commit` lint job, plus **bandit** (SAST) and **gitleaks** (secrets, full history). Dependencies are audited with **pip-audit** (`.github/workflows/audit.yml`) on PRs, pushes and a daily schedule. Dependabot alerts and security updates are also enabled.

Install the git hooks once per clone:

```bash
pip install pre-commit   # or: pipx install pre-commit
pre-commit install
pre-commit run --all-files
```

The hooks are whitespace/EOF/YAML hygiene plus `ruff` (lint) and `ruff format`.

## Testing

`make test` runs the offline suite (unit + integration) for every package.
`make e2e` runs the opt-in live tests against real services — Paradex **testnet**,
Binance, Yahoo and the TradingView MCP server — gated by `MARKETS_E2E=1`. The
manual, human-side journeys are in [`docs/runbooks/`](docs/runbooks/), one
runbook per project.

## rebalance-arb

Projects Nasdaq-100 weights at the next quarterly rebalance and flags names with large expected index flows, plus earnings collisions around the trade date. The package lives in `src/quant/rebalance_arb/` and its tests in `tests/quant/rebalance_arb/`.

```bash
# from the repository root
make install
make -C src/quant/rebalance_arb test
make -C src/quant/rebalance_arb run
```

`scanner.py` options (pass via `.venv/bin/rebalance-arb ...` or `python -m rebalance_arb ...`):

- `--as-of YYYY-MM-DD` scans the first rebalance trading on or after this date (default: today)
- `--min-change 0.10` sets the minimum projected weight change, in percentage points
- `--max-candidates 15` caps how many names are enriched with earnings, volatility and EPS
- `--mock-catalysts` includes placeholder catalysts, labelled `[MOCK]`

How it works:

- Rebalance dates come from the NYSE calendar (`exchange_calendars`): reference date is the last trading day of Feb/May/Aug/Nov, trade date is the close before the third-Friday effective date.
- Projected weights apply the [NDX methodology](https://indexes.nasdaqomx.com/docs/methodology_NDX.pdf) to each security's price x min(shares outstanding, 3x float): company-level 24%/20% and 4.5%/48%/40% constraints every quarter (share classes combined), plus security-level 15%/14% and top-5 40%/38.5% constraints in December.
- Before the reference date, prices are the latest close and the report is marked PRELIMINARY.

Limitations:

- Shares come from Yahoo, not Nasdaq's published Index Shares, so all weights are estimates.
- Current weights are QQQ's reported top 10 holdings; the rest are estimated (`est.`) and capped at the smallest reported weight.
- Any failed data fetch marks the report DEGRADED and lists the failures; no substitute data is used.

## ibp

Slices Binance BTCUSDT 5-minute klines into US, APAC, London, and CME fixing sessions. The package lives in `src/quant/ibp/` and its tests in `tests/quant/ibp/`. Downloaded klines (monthly gzipped CSVs) and run snapshots land in the repository-root `data/`, which is gitignored; override with `IBP_DATA_DIR`.

```bash
# from the repository root
make install
make -C src/quant/ibp test
make -C src/quant/ibp run
```

Only NYSE sessions appear in the daily table: holidays are skipped, 13:00 early closes shorten US_RTH, and each overnight gap runs from the previous NYSE session's close. If that session's klines are incomplete the gap is left blank.

## tvc

A personal, read-only client for the official [TradingView MCP
server](https://www.tradingview.com/mcp/docs) (`https://mcp.tradingview.com/mcp`).
It logs in with a TradingView account over OAuth 2.1 — the browser flow, with the
tokens held in the **OS keyring**, never on disk — and exposes the server's
read-only tools through a `tvc` CLI. The package lives in
`src/clients/tvc/` and its tests in `tests/clients/tvc/`.

We *consume* an MCP, not build one, so nothing is named after the protocol; the
wire work rides on the official MCP Python SDK (`mcp`).

```bash
# from the repository root
make install
make -C src/clients/tvc test
```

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

Every command prints a table by default; add `--json` for the raw payload.
Global flags (`--url`, `--json`, `--daily-cap`, `--dry-run`, `-H/--human`) are accepted
**before or after** the subcommand. `call <tool> --args <json>` reaches any tool
the server exposes, so the typed wrappers (`ohlcv`, `search`, `symbol`,
`technicals`, `screener`, `news`) are a convenience, not a gate.

Notes:

- **Personal use, on demand.** The TradingView terms forbid bulk downloads,
  storing data into a dataset, automated trading and sharing the data; the tool
  fetches, prints and discards, and v1 is read-only (no watchlist or alert
  writes).
- Call volume counts against the TradingView plan's daily limit, and the wire
  exposes no balance (the `x-ratelimit-*` headers are a short-window counter).
  Because the allowance varies by plan and drifts, it is **configured rather
  than hardcoded**: `tvc budget config` walks through plan → AI add-on →
  cap override and stores the answer at
  `$XDG_STATE_HOME/tradingview/budget.json` (`$TRADINGVIEW_STATE_DIR`
  overrides). The cap resolves as `--daily-cap`, then
  `$TRADINGVIEW_DAILY_LIMIT`, then that configuration, then 50; `budget show`
  names the source, and a configuration older than 90 days prints a re-run hint.
- The CLI records its own calls in the XDG state directory and `budget usage`
  reports them; warnings at 80% and at the cap go to stderr. The count covers
  **only calls this package makes**, so treat it as a lower bound.
- A rate or plan limit returned by the server is reported and exits non-zero
  rather than retrying.
- **Exit codes:** `0` on success, `1` for an application error (no credentials, a
  rejected tool, a rate limit), `2` for a usage error (unknown flag, missing
  argument).
- **Credentials are keyed by server URL**, so pointing `--url` somewhere else
  means logging in again for that endpoint.
- The budget day is **UTC**, so the count resets at 00:00 UTC — a different
  calendar day from AEDT, where that is 11:00 local.
- There is no testnet, so the opt-in live test (`MARKETS_E2E=1`) hits the real
  account and needs a prior `auth login`. The remaining OAuth and failure paths
  run offline against loopback fakes.

## risk-metric

Relative Risk Metric analysis: reimplements the saved Pine script "Relative Risk
Metric" (v507) as a pure function, sweeps its **anchor mode**, and reports era
spread, cycle readings, and **threshold-excess entry/exit signals**. It draws
the price-independent **baseline**, threshold guides, entry/exit weights, and an
optional **smoothed** line. It runs offline once bars are fetched, so anchors
and thresholds can be varied freely. The package lives in `src/quant/risk/` and
its tests in `tests/quant/risk/`.

Bounds around the `52`-week SMA use sqrt-damped log-power compression
(`upper^sf` and `lower^sqrt(sf)`), where `sf` decays on elapsed weeks from a
**time anchor**. Anchors accept ISO dates (`2016-04-04` is the BTC preset),
`chart-start` (first bar), `auto` (causal sliding `208`-bar RMS of
`ln(close / SMA)` for universal non-BTC scaling; on secular low-vol compounders
such as `SPX`/`QQQ`/`GOLD`, raise `--exit-threshold` toward `0.82–0.85` if
avoiding upward-drift trims), or `static` (`sf = 1.0`):

| Line | Meaning |
| --- | --- |
| Relative Risk Metric | the raw metric (`<= 0.24` entry, `>= 0.76` exit defaults) |
| Baseline | price-independent metric where `price == SMA` (`0.5` in `auto` mode) |
| Smoothed | an `EMA` or `SMA` of the metric (`--smoothing`, default `EMA(4)` when enabled; off by default) |
| Entry/Exit Weight | threshold-excess sizing `min(base · depth^exponent, cutoff · 100)` (`20%`, `0.75`, `0.20`) |

Price data is **pluggable** via `--source`:

| Source | Symbol form | Notes |
| --- | --- | --- |
| `tvc` (default) | `INDEX:BTCUSD` | TradingView MCP; deep history (2009+); needs a login |
| `binance` | `BTCUSDT` | public REST, no credentials; history starts Aug 2017 |
| `yahoo` | `BTC-USD` | via yfinance; deep history |
| `csv` | `--csv PATH` | a `date` column and a `close` (optional OHLCV) |

```bash
make -C src/quant/risk test
.venv/bin/risk-metric --source binance --symbol BTCUSDT --anchors 2016-04-04,auto,static
.venv/bin/risk-metric --source csv --csv data/btc-weekly.csv --smoothing ema --plot risk.png
```

The metric is defined by the saved script (v507); an opt-in live test
(`MARKETS_E2E=1`, `--source tvc`) pins all four series (raw metric, baseline,
smoothed line, and entry/exit weights) plus `Auto (Volatility)` mode against it.

Background research and operational notes live under [`docs/quant/risk/`](docs/quant/risk/v507-tuning-study.md):
- [Empirical Tuning Study](docs/quant/risk/v507-tuning-study.md) (Stages 1 to 4 parameter calibration and Auto Volatility analysis)
- [Forward Capital Allocation Playbook](docs/quant/risk/v507-forward-allocation.md) (six forward market scenarios and sizing rules)

## paradex-cli

Command-line client for the [Paradex](https://app.paradex.trade) REST API, built on the `paradex-py` SDK. It queries public market data, reads account state behind a Layer 2 (L2) key, plans key-free Ethereum (Layer 1, L1) deposits, and executes guarded **limit** orders.

```bash
# from the repository root
make install
make test
```

The package lives in `src/paradex_cli/` and its tests live in `tests/paradex_cli/`. Its build, coverage, and CLI wrapper targets live in `src/paradex_cli/Makefile`. The root `Makefile` creates the shared `.venv` and aggregates project targets. CLI wrappers default to `PARADEX_ENV=testnet` (override with `PARADEX_ENV=mainnet`) and echo each command before running:

```bash
make -C src/paradex_cli account
make -C src/paradex_cli options UNDERLYING=BTC MAX_DTE=30
make -C src/paradex_cli option SYMBOL=BTC-USD-11DEC26-55000-C
make -C src/paradex_cli order-plan MARKET=BTC-USD-PERP SIDE=buy SIZE=0.001 PRICE=mark
make -C src/paradex_cli order-place MARKET=BTC-USD-PERP SIDE=buy SIZE=0.001 PRICE=mark
make -C src/paradex_cli order-show ORDER_ID=...
make -C src/paradex_cli deposit-status
make -C src/paradex_cli cli ARGS="system --config"   # any invocation
```

Run `make -C src/paradex_cli help` (or `make help-commands` at the root) to list all package targets.

Store L2 credentials once. The CLI prompts for the private key without echoing it, stores the secret in your **OS keyring** (under service `markets.paradex`), and writes public addresses to disk atomically with mode `0600`:

```bash
.venv/bin/paradex-cli auth set --address 0x...   # or: python -m paradex_cli auth set ...
```

Public account metadata lives in `$XDG_CONFIG_HOME/paradex/credentials.json` (`~/.config/paradex/credentials.json` by default) at format version 3, with no private keys on disk:

```json
{"version": 3, "environments": {
  "mainnet": {"l1_address": "0x0e0D…", "l2_address": "0x4079…"},
  "testnet": {"l1_address": "0x0F25…", "l2_address": "0x484b…"}}}
```

### Environment Naming

Paradex API hostnames and `paradex-py` use `prod`, while Ethereum uses `mainnet` and `testnet`. This tool standardizes on **`mainnet` and `testnet`**. It keeps the SDK literal behind `client.sdk_env`, so raw SDK errors may still mention `prod`.

Version 3 stores public metadata on disk and keeps L2 private keys in the OS keyring (`markets.paradex`). Older version 1 (`prod` key, plaintext secrets) and version 2 (`mainnet` key, plaintext secrets) files are refused with an error naming `auth migrate` instead of rewriting them silently:

```bash
.venv/bin/paradex-cli auth migrate --dry-run   # preview renames and key moves
.venv/bin/paradex-cli auth migrate             # move keys to OS keyring and scrub disk
```

Passing `--env prod` or `PARADEX_ENV=prod` fails and points to `mainnet` instead of aliasing. `testnet` and `nightly` remain unchanged.

`auth set --l1-address 0x...` saves your Ethereum address so L1 commands use it automatically. `auth import --from .env.testnet` imports and merges values from a dotenv file. Override settings with `PARADEX_CREDENTIALS`, `PARADEX_ENV`, or `--env`, `--credentials`, `--json`, and `--timeout` (accepted before or after any subcommand).

### Mainnet Write Guard

Writes refuse to run against `mainnet` unless `--allow-mainnet` is passed. Testnet requires no flag, and read commands are never blocked. The nine guarded write commands are `auth subkey create`, `auth subkey rename`, `auth subkey cidrs`, `auth subkey revoke`, `deposit page`, `order place`, `order modify`, `order cancel`, and `order cancel-all`.

**Key storage and subkey guidance.** L2 private keys live in the OS keyring (`markets.paradex`) with zero plaintext secrets on disk. When no keyring backend is available or unlocked, authenticated commands fail loudly rather than writing plaintext keys. Create and activate a trade-only **subkey** (`paradex-cli auth subkey create --name cli --use`, adding `--scrub-main` to remove the **main signer** from the OS keyring) so trading commands instantiate `ParadexSubkey` (`can_withdraw=False`).

| Command | Description |
| --- | --- |
| `auth set --address 0x... [--subkey] [--check]` | Store or replace the main L2 key (or a pre-registered subkey) in the OS keyring |
| `auth status [--check]` | Show stored addresses, active key type, masked key, storage backend, and file mode |
| `auth clear [--all]` | Remove one environment or delete the credential file and keyring secrets |
| `auth migrate [--dry-run]` | Upgrade a version 1 or version 2 file to version 3 and OS keyring storage |
| `auth subkey list [--with-revoked]` | List registered subkeys and mark the locally active key |
| `auth subkey show PUBKEY` | Show status, timestamps, and IP allowlist for one subkey |
| `auth subkey create --name N [--cidr C] [--use] [--scrub-main] [--allow-mainnet]` | Generate, register, and store a trade-only subkey in the OS keyring |
| `auth subkey rename PUBKEY --name N [--allow-mainnet]` | Rename a registered subkey |
| `auth subkey cidrs PUBKEY (--cidr C \| --clear) [--allow-mainnet]` | Replace or clear the IP CIDR allowlist on a subkey |
| `auth subkey revoke PUBKEY [--allow-mainnet]` | Revoke a subkey on Paradex and delete it from the OS keyring |
| `auth subkey use (--public-key PUBKEY \| --main)` | Switch the active local signing key without a network call |
| `markets [--market M] [--kind PERP,SPOT] [--base BTC,ETH]` | List markets and contract parameters |
| `summary [--market ALL] [--kind ...] [--base ...]` | Show mark price, best bid/offer, volume, open interest, and funding |
| `bbo MARKET` | Show best bid and offer |
| `orderbook MARKET [--depth N]` | Show an order-book snapshot |
| `klines MARKET [--resolution 1,3,5,15,30,60] [--start ...] [--end ...] [--days N]` | Show OHLCV candles (ISO 8601 or unix milliseconds) |
| `account` | Show margin, collateral, and account value |
| `balances` | List token balances |
| `positions [--market M] [--all]` | List open positions (include closed with `--all`) |
| `orders [--market M] [--history] [--client-id ID] [--status OPEN\|CLOSED\|NEW] [--side buy\|sell] [--start ...] [--end ...] [--limit N]` | List open orders, or query closed and filled order history with `orders --history` |
| `order plan --market M --side buy\|sell (--size N \| --notional USD) [--price P\|mark] [--instruction GTC\|POST_ONLY\|IOC]` | Validate a limit order and print its preview and BBO spread without submitting |
| `order place --market M --side buy\|sell (--size N \| --notional USD) [--price P\|mark] [--instruction GTC\|POST_ONLY\|IOC] [--client-id ID] [--reduce-only] [--allow-mainnet]` | Validate and submit a limit order |
| `order modify ORDER_ID [--price P\|mark] [--size N \| --notional USD] [--instruction GTC\|POST_ONLY\|IOC] [--dry-run] [--allow-mainnet]` | Modify an open limit order's price, size, or USD notional (`--dry-run` previews only) |
| `order show (ORDER_ID \| --client-id ID)` | Show market, side, size, price, and status for one open order |
| `order cancel (ORDER_ID \| --client-id ID) [--allow-mainnet]` | Cancel one open order by server id or `--client-id` |
| `order cancel-all [--market M] [--allow-mainnet]` | Cancel all open orders, optionally for one market |
| `fills [--market M] [--limit N] [--start ...] [--end ...]` | List recent fills, newest first |
| `funding [--market M] [--limit N] [--start ...] [--end ...]` | List perpetual funding payments |
| `transfers [--status PENDING\|AVAILABLE\|COMPLETED\|FAILED] [--limit N] [--start ...] [--end ...]` | List account deposit, withdrawal, and transfer records |
| `system [--config]` | Show system status, server time, and optional chain config |
| `options list [--underlying BTC,ETH] [--type C,P] [--expiry DATE] [--min-dte N] [--max-dte N] [--strike MIN-MAX] [--sort expiry\|strike\|symbol] [--limit N]` | Filter the option chain (11,000+ markets on testnet) |
| `options show SYMBOL` | Show mark, implied volatility, greeks, and contract rules |
| `deposit plan --l1-address 0x... --amount 500 [--asset auto,usdc,eth]` | Build unsigned `approve` and `deposit` transactions with gas checks |
| `deposit check [--l1-address 0x...]` | Probe both L1 bridges before signing any approval |
| `deposit page ... [--allow-mainnet]` | Build the plan and serve a local wallet-signing page |
| `deposit status [--l1-address 0x...]` | Show L2 account state and transfers, plus L1 confirmations and message nonce when an L1 address is known |
| `deposit watch [--watch-timeout S] [--interval S]` | Poll until the deposit credits on L2 or times out |

Every command prints a table or key-value block by default; pass `--json` for raw output. `auth status --check` runs one authenticated request and exits non-zero if rejected.

### Order Lifecycle

Order commands are **limit-only** (`--type market` is rejected): testnet options have no order book, and testnet perps have thin, wide books.

- `order plan` and `order place` run the same validation path. `order plan` prints market, side, size, price, instruction, notional, best bid and offer (`bbo`) spread context, `client_id`, and free collateral without submitting.
- `--instruction` selects time-in-force execution: `GTC` (default), `POST_ONLY` (maker-only), or `IOC` (immediate-or-cancel). Previews fetch `/bbo/{market}` best-effort (`bbo_status`: `ok`, `empty`, or `unavailable`) and emit a non-blocking warning when a `POST_ONLY` limit price crosses the fetched best bid or ask.
- `--size` uses contract units checked against `order_size_increment` and `max_order_size`, or `--notional` (`NOTIONAL=USD` in `src/paradex_cli/Makefile`) converts a target USD dollar budget on `PERP` and `SPOT` markets by flooring `notional / price` down to `order_size_increment` so effective notional never exceeds the target (`OPTION` markets reject `--notional` and require `--size` in contracts). `--price` checks `price_tick_size`, and `--price mark` snaps the mark price to the nearest tick. Minimum notional stays server-side because Paradex evaluates it against mark or spot rather than limit price.
- `order modify ORDER_ID ...` fetches the open order, inherits any omitted `market`, `side`, `size`, `price`, `instruction`, and `REDUCE_ONLY` flag (accepting `--price`, `--size`, or `--notional`), signs a SNIP-12 `ModifyOrder` payload, and replaces the order atomically (`--dry-run` previews without submitting).
- Every submit carries a `client_id` (generated if omitted, or supplied via `--client-id` for safe retries) and supports `--reduce-only`. `order show --client-id ID` and `order cancel --client-id ID` operate on open orders by client id, while `orders --history` queries filled, cancelled, and expired orders.
- `order place`, `order modify`, `order cancel`, and `order cancel-all` require `--allow-mainnet` on `mainnet`. Read commands (`order plan`, `order show`, `orders --history`, `funding`, `transfers`) never do.
- Order commands check the signing key against `/onboarding`. A **main signer** triggers a non-blocking warning because it can also withdraw and transfer; a **subkey** prints no warning.
- Market orders, stop/TP/SL, and MMP are out of scope.

`order place` reports free collateral rather than calculating margin, and exits non-zero with the API error if Paradex rejects the order. The opt-in live test (`MARKETS_E2E=1`) places and cancels a resting testnet order.

### Deposit Planning and Verification

`deposit plan` never holds an Ethereum private key. It reads bridge addresses from `/system/config`, checks L1 balances, and emits unsigned transactions for your browser wallet. Send deposits through the bridge contract with your L2 address in the payload; sending funds directly to an L2 address on Ethereum loses them.

- `--asset auto` (default) chooses USDC when the wallet holds enough, otherwise blocking with the shortfall. `--asset eth` bridges native ETH instead.
- USDC deposits emit `approve` (when allowance is insufficient) and the bridge `deposit`. Both `deposit plan` and `deposit check` compute the L1-to-L2 **message fee** (the ETH fee for L1-to-L2 message delivery) dynamically via `DEPOSIT_FEE_GAS (20,000) * gas price`, floored at `0.000001` ETH (`--msg-fee` overrides it in `deposit plan`).
- Deposits must route through **Paraclear** (Paradex's L2 clearing contract) via `depositWithMessage(token, amount, paraclear_address, [your_l2_account])`, including native ETH via its placeholder token address. Sending plain `deposit` directly to an L2 address leaves deposits stuck `AVAILABLE` with no L2 credit.
- L1 commands select Ethereum `mainnet` or Sepolia (`testnet`) from `--env`. On Sepolia, the Paradex bridge accepts only its own USDC (`0x29A873159D5e14AcBd63913D4A7E2df04570c666`), not canonical Circle USDC (`0x1c7D4B196Cb0C7B01d743Fbc6116a902379C7238`).
- Plans warn when remaining ETH falls below `--min-eth-reserve` (`0.01` ETH), when overhead exceeds `--max-fee-pct` (`2%`), or when deposits fall below `--min-deposit` (`5` USD). `--strict` turns warnings into blockers, and `--allowance AMOUNT` approves a standing USDC allowance.
- Each step pins `maxFeePerGas` and `maxPriorityFeePerGas` (with a `0.1` gwei tip floor) so wallets do not inflate fees past the plan. `--json` outputs wallet-ready `to`, `data`, and `value` fields.

Run `deposit check` before approving an allowance. It checks each bridge's identity, balance, per-token cap, recent `LogDeposit` events, and simulated deposit, reporting `open`, `blocked`, or `not tested`. Wallet shortfalls report `not tested` instead of `blocked`.

`deposit page` serves a local (`127.0.0.1`) page that sends `approve`, waits for its receipt, sends `deposit`, and posts transaction hashes back to the CLI (`--out PATH` saves the HTML). `deposit status` combines L2 transfer state with L1 confirmations and the **message nonce** (the bridge's L1-to-L2 sequence number) whenever an L1 address is available (`--l1-address` or stored). When an RPC node has pruned old receipts, `deposit status` reports `N (receipt unavailable)` rather than claiming the transaction is unmined. Use `deposit watch` to poll until the L2 credit lands and deploys the account.

### Operational and Testing Notes

- **Testnet is the default first stop.** `--env testnet` targets Paradex testnet and Sepolia (chain `11155111`). The first credited deposit deploys the account and triggers an automatic credit of `100,000 USDC` (not `1,000,000`). Sub-accounts require a deployed parent (`INVALID_PARENT_ACCOUNT`).
- **Testnet book behavior.** Testnet options quote marks, IVs, and greeks with empty `bid`/`ask` books (`0` open interest). Testnet perps carry thin, wide books (for example `43k`/`48k` on `BTC-USD-PERP`), which reinforces the limit-only design.
- **L1 hash backfill lag and stuck deposits.** Paradex attributes L1 hashes to L2 deposits with a short delay, so `deposit status` can briefly show missing L1 hashes. On this deployment, `depositCancelRequest` reverts `NO_MESSAGE_TO_CANCEL`, so recovering a stuck `AVAILABLE` deposit requires operator intervention. Always probe with a small first deposit.
- **Signing-page JavaScript execution.** `test_paradex_page_js.py` executes the rendered script under `quickjs` with DOM and wallet stubs to catch syntax and account-mismatch bugs (`quickjs` compiles from source during `make install`).
- **Wire and live coverage.** Offline tests cover request encoding, real SDK HTTP transport (`httpx.MockTransport`), and console-script subprocesses, while `MARKETS_E2E=1` runs opt-in live checks against Paradex testnet. Live deposits still require manual wallet signing via [the Paradex testnet runbook](docs/runbooks/paradex-e2e.md).
