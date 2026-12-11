# markets

Four Python 3.14 tools, all packages at the repository root (`src/<project>`, tests under `tests/<project>`) sharing one `.venv`.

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

### Testing lessons and known gaps

Learned the hard way on the first real deposit (2026-11-21):

- **Testnet is now the default first stop.** `--env testnet` switches both the Paradex API and the L1 side (Sepolia, chain `11155111`); bridge addresses come from that environment's `system/config`. A testnet run still needs a Sepolia endpoint and faucet funds, and the faucet's canonical Circle USDC is *not* the token the bridge services. The order lifecycle has an opt-in live e2e (`PARADEX_E2E=1`); the deposit flow still has no automated live test, so the first real deposit is still its first real proof.
- **Send the smallest meaningful amount first.** The tool warns below `--min-deposit` (default 5 USD) because the message fee dominates a small deposit; treat that as information, not a blocker, and expect the first deposit against a new service to be a probe.
- **The signing page's JavaScript is now executed by tests.** `test_paradex_page_js.py` runs the rendered script under `quickjs` with a DOM and wallet stub, drives connect/account/chain/send, and asserts what a user would see. The two bugs that were once caught by eye — a syntax error that left the page dead, and Send staying clickable with a mismatched account — now fail the suite: mutating the page to reintroduce either one was checked. The string assertions remain as cheap guards for specific expressions. `quickjs` is a test dependency and builds from source, so `make install` needs a C toolchain.
- **Unit tests only cover this side of the wire.** pytest pins calldata — including a fixture taken from a real credited transaction — and the plumbing, but nothing in it can validate what the counterparty does with a message. An opt-in, network-gated live end-to-end suite should be treated as required when automating a service for the first time.

Concrete findings worth keeping:

- **Deposits must route through Paraclear:** `depositWithMessage(token, amount, paraclear_address, [account])`. The plain `deposit` form addresses the account directly and never credits on Paradex — the deposit sits `AVAILABLE` with no L2 transaction.
- **The message fee is `DEPOSIT_FEE_GAS (20000) × gas price`**, floored at 0.000001 ETH. The old fixed 0.0002 ETH default was about 9× too high.
- **Pin `maxFeePerGas` and `maxPriorityFeePerGas`**, or the wallet may charge roughly 10× the price the plan assumed.
- **Paradex attributes the L1 hash of a credited deposit with a lag**, so `deposit status` can briefly show `l1=(none)` before it backfills.
- **The testnet auto-credit is 100,000 USDC**, not the 1,000,000 the docs state, and it arrives only once the account is deployed — which a first credit achieves. Sub-accounts need a deployed parent (`INVALID_PARENT_ACCOUNT`), so the documented "create a sub-account for more test funds" fallback is unavailable before that first credit.
- **Testnet options have marks, IVs and greeks but no book**: `bid`/`ask` are empty and open interest is 0, so limit orders rest unfilled and a market order has nothing to hit there. Perps *do* have books on testnet, but they are thin and the spreads are wide (BTC-USD-PERP has been quoted around 43k/48k), which is another reason the CLI stays limit-only.
- **The self-service reclaim does not work against this deployment.** `depositCancelRequest` reverts `NO_MESSAGE_TO_CANCEL` for messages the bridge demonstrably emitted, for two independent depositors, so recovering a stuck deposit depends on the operator.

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
- [v507 Empirical Tuning Study](docs/quant/risk/v507-tuning-study.md) (Stages 1–4 parameter calibration & `Auto (Volatility)` analysis)
- [v507 Forward Capital Allocation Playbook](docs/quant/risk/v507-forward-allocation.md) (6-regime forward deployment scenarios & sizing rules)

## paradex-cli

Command-line client for the [Paradex](https://app.paradex.trade) REST API, built on the official `paradex-py` SDK. It covers public market data and the account data behind an L2 key, and — since the order lifecycle landed — places and cancels **limit** orders. Writes refuse mainnet without `--allow-mainnet`.

```bash
# from the repository root
make install
make test
```

The package lives in `src/paradex_cli/` and its tests in `tests/paradex_cli/`, so functional and test code are no longer side by side. The package owns its make targets in `src/paradex_cli/Makefile` (tests, coverage, run, and the CLI wrappers); the root `Makefile` only creates the shared venv and aggregates. Coverage is configured in `pyproject.toml` (`source = src`, tests excluded), so a new module needs no entry. The CLI wrappers default to `PARADEX_ENV=testnet` (override with `PARADEX_ENV=mainnet`) and echo the command they run, so `make -C ...` doubles as a cheatsheet:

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

`make -C src/paradex_cli help` (or `make help-commands` at the root) lists the build and CLI targets.

Store the L2 credentials once. The private key is prompted for and hidden, and the file is written atomically with mode `0600`:

```bash
.venv/bin/paradex-cli auth set --address 0x...   # or: python -m paradex_cli auth set ...
```

Credentials live in `$XDG_CONFIG_HOME/paradex/credentials.json` (`~/.config/paradex/credentials.json` by default), one entry per environment holding the L2 key and both addresses:

```json
{"version": 2, "environments": {
  "mainnet": {"l1_address": "0x0e0D…", "l2_address": "0x4079…", "l2_private_key": "0x…"},
  "testnet": {"l1_address": "0x0F25…", "l2_address": "0x484b…", "l2_private_key": "0x…"}}}
```

### Naming: mainnet, not prod

Paradex is an API, where `prod` reads naturally; its L1 is Ethereum, where the same thing is `mainnet` and `testnet`. The two vocabularies disagree and there is no tidy resolution, so the tool picks **`mainnet` / `testnet`** and documents the seam. The SDK's `prod` literal and Paradex's own hostnames (`api.prod.paradex.trade`) are kept behind one translation (`paradex_client.sdk_env`), so a raw SDK error may still say `prod` even though the CLI does not.

The store format moved from version 1 (which keyed the live environment as `prod`) to version 2 (`mainnet`). A version 1 store is **not** rewritten silently: every command refuses it with a message naming the fix. Run the migration once:

```bash
.venv/bin/paradex-cli auth migrate --dry-run   # report only
.venv/bin/paradex-cli auth migrate             # rename in place, mode 0600 preserved
```

`--env prod` no longer works; it fails with a pointer to `mainnet` rather than aliasing, so the rename cannot go unnoticed. `testnet` and `nightly` are unchanged.

`auth set --l1-address 0x...` records the address; L1 commands then default it, so `deposit status` needs no flags. `auth import --from .env.testnet` migrates an existing dotenv file into the store, merging when the file holds only some fields. The `.env*` files the repo ignores are no longer used by the tool. `PARADEX_CREDENTIALS` points at a different file, `PARADEX_ENV` picks the default environment, and `--env mainnet|testnet|nightly`, `--credentials PATH`, `--json`, and `--timeout SECONDS` override per invocation, and are accepted **before or after** any subcommand (`--env testnet account` or `account --env testnet`).

### Writing to mainnet needs an explicit flag

Writes refuse to run against mainnet unless `--allow-mainnet` is passed: a testnet mistake costs nothing, a mainnet one does not. Testnet needs no flag, and reads are never guarded. The writes are `deposit page`, `order place`, `order cancel` and `order cancel-all`, and each carries the flag. Cancelling is guarded too, even though it is risk-reducing; revisit if that friction ever matters.

**Credential storage is interim (TODO).** The L2 private key is stored in plaintext, protected only by file mode `0600`. That is acceptable only while the account holds a small balance: an L2 key can trade and, if it is the main key, withdraw/transfer funds. Planned remediation:

- Preferred: support Paradex **read-only tokens** (GET-only JWTs from the UI's Read-only tab) so no signing key is stored at all.
- Otherwise keep the key out of `~/.config`: OS keyring (`python-keyring`), 1Password CLI (`op read`), or an encrypted store (`age`/`sops`).
- For signing keys, use a **subkey** rather than the main key, with an IP allowlist where possible.

| Command | Description |
| --- | --- |
| `auth set --address 0x... [--check]` | Store (or replace) the L2 key for the selected environment |
| `auth status [--check]` | Show the stored address, masked key, and file mode |
| `auth clear [--all]` | Remove one environment, or the whole file |
| `auth migrate [--dry-run]` | Rename a version 1 store's `prod` key to `mainnet` (refuses an ambiguous store) |
| `markets [--market M] [--kind PERP,SPOT] [--base BTC,ETH]` | List markets and their contract parameters |
| `summary [--market ALL] [--kind ...] [--base ...]` | Mark price, BBO, 24h change/volume, open interest, funding |
| `bbo MARKET` | Best bid and offer |
| `orderbook MARKET [--depth N]` | Order-book snapshot |
| `klines MARKET [--resolution 1,3,5,15,30,60] [--start ...] [--end ...] [--days N]` | OHLCV candles; times accept ISO 8601 or unix milliseconds |
| `account` | Margin, collateral, and account value summary |
| `balances` | Token balances |
| `positions [--market M] [--all]` | Open positions (closed only with `--all`) |
| `orders [--market M]` | Open orders |
| `order plan --market M --side buy\|sell --size N [--price P\|mark]` | Validate a limit order and print the preview; sends nothing |
| `order place --market M --side buy\|sell --size N [--price P\|mark] [--client-id ID] [--reduce-only] [--allow-mainnet]` | Same checks, then submit the limit order |
| `order modify ORDER_ID --market M --side buy\|sell --size N [--price P\|mark] [--dry-run] [--allow-mainnet]` | Replace an open limit order; `--dry-run` previews only |
| `order show ORDER_ID` | One order's market, side, size, price and status |
| `order cancel ORDER_ID [--allow-mainnet]` | Cancel one order |
| `order cancel-all [--market M] [--allow-mainnet]` | Cancel every open order, optionally for one market |
| `fills [--market M] [--limit N] [--start ...] [--end ...]` | Recent fills, newest pages first |
| `system [--config]` | System status, server time, and optionally chain config |
| `options list [--underlying BTC,ETH] [--type C,P] [--expiry DATE] [--min-dte N] [--max-dte N] [--strike MIN-MAX] [--sort expiry\|strike\|symbol] [--limit N]` | Filter the option chain (11k+ markets on testnet) |
| `options show SYMBOL` | Mark, IV, greeks and contract facts for one option |
| `deposit plan --l1-address 0x... --amount 500 [--asset auto,usdc,eth]` | Build the unsigned approve/deposit transactions and check balances and gas |
| `deposit check [--l1-address 0x...]` | Probe both bridges for deposit readiness before you sign anything |
| `deposit page ... [--allow-mainnet]` | Same checks, then serve a local page that signs the transactions with your wallet |
| `deposit status [--l1-address 0x...]` | L2 account state and transfers; with `--l1-address`, also the L1 wallet and each transfer's L1 confirmations and L1→L2 message nonce |
| `deposit watch [--watch-timeout S] [--interval S]` | Poll until the deposit lands on L2 or the timeout expires |

Every command prints a table (or key/value block) by default; add `--json` for the raw API payload. `auth status --check` makes one authenticated request and exits non-zero if the key is rejected.

### Placing and cancelling orders

`order` is the first write capability. It is **limit-only** on purpose: testnet options have marks and IVs but no book at all, so a market order there would have nothing to hit; testnet perps do have books, but they are thin and wide (BTC-USD-PERP has been quoted around 43k/48k). A `--type market` request is rejected with that reason.

- `order plan` runs the same validation as `order place` and prints the preview — market, side, size, price, notional, the client id, and the account's free collateral — without sending anything. `order place` then submits exactly what the preview showed. There is no flag that skips the preview; the two-command split is the gate.
- `--size` is in the market's own size units, checked against the market's `order_size_increment` and `max_order_size`; `--price` is checked against `price_tick_size`. `--price mark` uses the current mark price and the preview says the price came from the mark. The **minimum notional** is left to the API: it is defined against the mark (or spot), not the limit price, so a local check would reject valid resting orders.
- `order modify ORDER_ID ...` replaces an open order atomically with the same validation as `place`. It replaces the whole order, not a partial patch, and `--dry-run` prints what would be sent.
- Every submit carries a `client_id`: generated and printed when omitted, or supply `--client-id` to reuse one across a retry. `--reduce-only` is passed through.
- On mainnet, `order place`, `order cancel` and `order cancel-all` need `--allow-mainnet` (see the guard above); the reads — `order plan` and `order show` — never do.
- Every order command reports the signing key kind. When the stored key is the account's **main signer**, it warns that the key can also withdraw and transfer, and continues. It never blocks, and no key material is printed. A registered subkey reports no warning.
- `order modify` is not implemented; cancel and replace covers it for now. Market orders, stop/TP/SL and MMP are out of scope.

`order place` does not calculate margin — the free-collateral figure is a report, not a guarantee. If Paradex rejects the order, the API error is printed and the exit code is non-zero. The live end-to-end test (`PARADEX_E2E=1`) places and cancels a real resting order on testnet.

### Funding the account

`deposit plan` never holds an Ethereum key. It reads the bridge contracts from `/system/config`, checks the L1 wallet, and prints the exact transactions to sign in your wallet (MetaMask, GreyPaw, Rabby and other EIP-1193 wallets) or the Paradex UI. The destination is the bridge contract with your L2 address as the `l2Recipient` argument — sending funds straight to the L2 address on Ethereum loses them.

- `--asset auto` (the default) uses USDC when the wallet has enough. If it does not, the plan is blocked with the shortfall and instructions to swap; the tool does not perform swaps. `--asset eth` uses the ETH bridge instead.
- The USDC path emits `approve` (skipped when the allowance already covers the amount) followed by the deposit. Both need a little ETH: gas, plus the L1→L2 message fee, which defaults to the bridge's own `DEPOSIT_FEE_GAS × gas price` (floored at 0.000001 ETH, capped at 0.01) — the exact figure the Paradex UI sends. `--msg-fee` overrides it.
- Paradex is a clearing appchain, so a deposit must be addressed to the **Paraclear** contract with your account carried in the message: `depositWithMessage(token, amount, paraclear_address, [your_l2_account])`. That is what the Paradex UI sends, byte for byte — and it applies to native ETH too, which the bridge takes via its placeholder token address. Addressing your account directly instead leaves the deposit queued forever with no L2 transaction; the plain `deposit` forms remain as fallbacks.
- Simulation cannot distinguish the two: the plain form and the routed form both succeed on-chain, and only a real credit proves which one worked. The routed form has since credited on testnet for both USDC-shape tokens and native ETH (0.001 ETH, 2026-11-22), so the routing is confirmed rather than inferred.
- Option discovery is client-side filtering of `/markets`: the chain is large enough (11,508 options across 27 underlyings on testnet) that names cannot be typed from memory. Nothing in discovery needs collateral.
- L1 commands pick their RPC from the environment (`mainnet` → Ethereum mainnet, `testnet` → Sepolia), so `--env testnet deposit check` talks to Sepolia.
- Sepolia has two tokens called USDC. The Paradex bridge services only its own (`0x29A873159D5e14AcBd63913D4A7E2df04570c666`), not the canonical Circle one (`0x1c7D4B196Cb0C7B01d743Fbc6116a902379C7238`); depositing the wrong one is rejected.
- Gas is simulated. While an approve is still pending the deposit simulation reverts, so the plan falls back to a conservative 300,000 limit and says so; re-run after the approve to confirm.
- A warning is printed when less than `--min-eth-reserve` (default `0.01`) ETH would remain.
- Every plan reports the estimated overhead in USD and as a share of the deposit, using Paradex's ETH mark price. It warns when the share exceeds `--max-fee-pct` (default `2`) or when the deposit is below `--min-deposit` (default `5` USD), because the message fee dominates tiny deposits.
- `--allowance AMOUNT` approves a standing USDC allowance instead of exactly the deposit amount, so repeated deposits during a trial do not each pay for an approve. The plan is skipped when the current allowance already covers it.
- `--strict` turns any warning into a blocker, and every plan prints a note that the deposit is controlled by the stored L2 key.
- The plan pins `maxFeePerGas` and `maxPriorityFeePerGas` on each step, so the wallet cannot inflate the fee past the quoted overhead; the tip keeps a 0.1 gwei floor because node suggestions can be negligible and leave a transaction unminned.
- `--json` exposes each step as `to`/`data`/`value`, ready for a wallet or a signing page.

Run `deposit check` first. A bridge that exists can still refuse every deposit — the USDC bridge can hold tens of millions and reject deposits when it sits at its configured cap — so the preflight reads each bridge's identity, per-token cap and balance, counts recent deposit events, and simulates a deposit from `--l1-address`. It reports `open`, `blocked` or `not tested` and exits non-zero when the asset you asked about (`--asset`, default USDC) is not usable. It distinguishes a bridge fault from your own shortfall: too little ETH or token means `not tested`, not `blocked`.

`deposit page` runs the same checks and then serves a local (`127.0.0.1`) page that sends `approve`, waits for the receipt, sends `deposit`, and posts the transaction hashes back to the CLI. The page bakes in the plan, checks the connected account and network, and holds no keys; `--out PATH` also writes it to disk for inspection.

Because the two sides settle differently, `deposit status` shows both: the L1 hash, its confirmation count, and the L1→L2 message nonce the bridge emitted, next to the L2 status (and the L2 transaction hash once one exists). L1 detail needs an L1 address — `--l1-address`, or the one stored for the environment — and without either it makes no Ethereum calls at all, so nothing leaks to a third-party RPC and a dead endpoint cannot stall it.

L1 confirmations come from an independent node, and public nodes sometimes prune old receipts. When one has, the row says `N (receipt unavailable)` rather than pretending the deposit is unmined: the transaction is on chain, but that node can no longer read its outcome or the message nonce.

Use `deposit watch` (or `deposit status`) to confirm the credit. The first credit deploys the account (status leaves `UNSPECIFIED`); withdrawals are initiated on L2 and take hours to prove, and a subkey cannot withdraw.
