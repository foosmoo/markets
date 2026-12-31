# paradex

![functional](../../docs/assets/badges/functional.svg)

Usable end-to-end for its intended scope: OS keyring auth, subkeys, guarded limit-order lifecycle, and L1-to-L2 deposits are documented, covered by offline and degraded-path tests, and verified live on Paradex testnet via the runbook.

Command-line client for the [Paradex](https://app.paradex.trade) REST API, built on the paradex-py SDK. It queries public market data, reads account state behind a Layer 2 (L2) key, plans key-free Ethereum (Layer 1, L1) deposits, executes guarded **limit** orders, and runs guarded L2 USDC fund moves (`withdraw`, `transfer`, and `paraclear-deposit`).

This package exists because the official tradeparadex tools split administration (paradex-cli) and AI-agent access (mcp-paradex-py) without covering OS keyring storage, mainnet write guards, key-free L1 deposits, atomic order modify, or Python 3.14. See [why the paradex package exists](../../docs/paradex/upstream-comparison.md) for the full comparison and links to open backlog issues.

## Getting Started

```bash
# from the repository root
make install
make test
```

The package lives in src/paradex/ and its tests live in tests/paradex/. Its build, coverage, and CLI wrapper targets live in src/paradex/Makefile. The root Makefile creates the shared .venv and aggregates project targets. CLI wrappers default to `PARADEX_ENV=testnet` (override with `PARADEX_ENV=mainnet`) and echo each command before running:

```bash
make -C src/paradex account
make -C src/paradex subkeys
make -C src/paradex options UNDERLYING=BTC MAX_DTE=30
make -C src/paradex option SYMBOL=BTC-USD-11DEC26-55000-C
make -C src/paradex order-plan MARKET=BTC-USD-PERP SIDE=buy SIZE=0.001 PRICE=mark
make -C src/paradex order-place MARKET=BTC-USD-PERP SIDE=buy SIZE=0.001 PRICE=mark
make -C src/paradex order-show ORDER_ID=...
make -C src/paradex deposit-status
make -C src/paradex cli ARGS="system --config"   # any invocation
```

Run `make -C src/paradex help` (or `make help-commands` at the root) to list all package targets.

Store L2 credentials once. The CLI prompts for the private key without echoing it, stores the secret in your **OS keyring** (under service markets.paradex), and writes public addresses to disk atomically with mode 0600. See [key management and security](../../docs/paradex/key-management.md) for what the keyring protects and how to limit blast radius with trade-only subkeys before storing mainnet keys:

```bash
.venv/bin/paradex auth set --address 0x<YOUR_L2_ADDRESS>   # or: python -m paradex auth set ...
```

Public account metadata lives in $XDG_CONFIG_HOME/paradex/credentials.json (~/.config/paradex/credentials.json by default) at format version 3, with no private keys on disk:

```json
{"version": 3, "environments": {
  "mainnet": {"l1_address": "0x<MAINNET_L1_ETH_ADDRESS>", "l2_address": "0x<MAINNET_L2_ADDRESS>"},
  "testnet": {"l1_address": "0x<TESTNET_L1_ETH_ADDRESS>", "l2_address": "0x<TESTNET_L2_ADDRESS>"}}}
```

## Environment Naming

Paradex API hostnames and paradex-py use prod, while Ethereum uses mainnet and testnet. This tool standardizes on **mainnet and testnet**. It keeps the SDK literal behind `client.sdk_env`, so raw SDK errors may still mention prod.

Version 3 stores public metadata on disk and keeps L2 private keys in the OS keyring (markets.paradex). Older version 1 (prod key, plaintext secrets) and version 2 (mainnet key, plaintext secrets) files are refused with an error naming `auth migrate` instead of rewriting them silently:

```bash
.venv/bin/paradex auth migrate --dry-run   # preview renames and key moves
.venv/bin/paradex auth migrate             # move keys to OS keyring and scrub disk
```

Passing `--env prod` or `PARADEX_ENV=prod` fails and points to mainnet instead of aliasing. The testnet and nightly environments remain unchanged.

## Configuration and Overrides

### Optional Credential Helpers

Only your L2 address and L2 private key are required for authenticated commands. Two optional helpers reduce repetitive flags or import an existing dotenv file:

- **Default L1 address (`auth set --l1-address 0x<YOUR_L1_ETH_ADDRESS>`).** Saves one default public Ethereum address per environment (one for mainnet, one for testnet) so L1 commands use it automatically. Only one default address is stored per environment; pass `--l1-address 0x<YOUR_L1_ETH_ADDRESS>` to use a different wallet for a single command without changing the saved default. If no L1 address is stored or passed:
  - `deposit plan` and `deposit page` exit with an error asking for `--l1-address`.
  - `deposit check` checks bridge state only and skips wallet simulations.
  - `deposit status` shows L2 account state and transfers only, without L1 confirmations or message nonces.
- **Dotenv import (`auth import --from .env.testnet`).** Imports values from an existing dotenv file (key into the OS keyring, public addresses into credentials.json) and merges with any existing entry for that environment. The file can contain partial fields (such as only an L1 address) when an L2 credential is already stored. If you do not have a dotenv file, skip this command and use `auth set`.

### Runtime Overrides

Override defaults per invocation with environment variables or global CLI flags (accepted before or after any subcommand):

- Environment variables: PARADEX_ENV (mainnet, testnet, or nightly), PARADEX_CREDENTIALS (path to credentials.json), and PARADEX_AUTH_MODE (interactive or pro).
- Global flags: `--env`, `--credentials`, `--interactive`, `--pro`, `--json`, and `--timeout`.

## Interactive and Pro Authentication

The paradex CLI defaults to stateless **interactive** mode (`token_usage=interactive`), routing bbo, orderbook, and order preview quotes to `/bbo/{market}/interactive` and `/orderbook/{market}/interactive`. Interactive sessions access Paradex's **Retail Price Improvement** (RPI) maker liquidity and zero interactive taker fees, subject to a 300ms speed bump and retail rate limits (3 orders/s, 30 orders/min). Switch to standard API (pro) mode with `--pro`, `PARADEX_AUTH_MODE=pro`, or `PRO=1` in Make wrappers (nothing is stored on disk; precedence is `--interactive`/`--pro` > PARADEX_AUTH_MODE > interactive). Both `auth status` and order previews report token_usage.

## Mainnet Write Guard

Writes refuse to run against mainnet unless `--allow-mainnet` is passed. Testnet requires no flag, and read commands are never blocked. The twelve guarded write commands are `auth subkey create`, `auth subkey rename`, `auth subkey cidrs`, `auth subkey revoke`, `deposit page`, `order place`, `order modify`, `order cancel`, `order cancel-all`, `withdraw submit`, `transfer submit`, and `paraclear-deposit submit`.

**Key storage and subkey guidance.** L2 private keys live in the OS keyring (markets.paradex) with zero plaintext secrets on disk. When no keyring backend is available or unlocked, authenticated commands fail loudly rather than writing plaintext keys. Running `paradex auth subkey create --name cli` generates a trade-only **subkey**, activates it, and scrubs the **main signer** from the OS keyring by default (pass `--preserve-signer` to keep it, or run `paradex auth clear signer` later) so trading commands instantiate ParadexSubkey (`can_withdraw=False`). See [key management and security](../../docs/paradex/key-management.md) for the threat model, blast-radius controls, and safe keyring inspection commands.

## Commands

| Command | Description |
| --- | --- |
| `auth set --address 0x<YOUR_L2_ADDRESS> [--subkey] [--check]` | Store or replace the main L2 key (or a pre-registered subkey) in the OS keyring |
| `auth status [--check]` | Show stored addresses, active key type, masked key, storage backend, and file mode |
| `auth clear (signer [--force] \| env \| all)` | Remove only the main signer, one environment, or the credential file and all keyring secrets |
| `auth migrate [--dry-run]` | Upgrade a version 1 or version 2 file to version 3 and OS keyring storage |
| `auth keys [--kind all\|subkey\|jwt\|api_key] [--with-revoked]` | Audit registered subkeys and REST API tokens or JWTs (metadata only) |
| `auth subkey list [--with-revoked]` | List registered subkeys and mark the locally active key |
| `auth subkey show PUBKEY` | Show status, timestamps, and IP allowlist for one subkey |
| `auth subkey create --name N [--cidr C] [--no-use] [--preserve-signer] [--allow-mainnet]` | Generate, register, activate a trade-only subkey, and scrub the main signer by default |
| `auth subkey rename PUBKEY --name N [--allow-mainnet]` | Rename a registered subkey |
| `auth subkey cidrs PUBKEY (--cidr C \| --clear) [--allow-mainnet]` | Replace or clear the IP CIDR allowlist on a subkey |
| `auth subkey revoke PUBKEY [--allow-mainnet]` | Revoke a subkey on Paradex and delete it from the OS keyring |
| `auth subkey use (--public-key PUBKEY \| --main)` | Switch the active local signing key without a network call |
| `markets [--market M] [--kind PERP,SPOT] [--base BTC,ETH]` | List markets and contract parameters |
| `summary [--market ALL] [--kind ...] [--base ...]` | Show mark price, best bid/offer, volume, open interest, and funding |
| `bbo MARKET` | Show best bid and offer |
| `orderbook MARKET [--depth N]` | Show an order-book snapshot |
| `klines MARKET [--resolution 1,3,5,15,30,60] [--start ...] [--end ...] [--days N]` | Show OHLCV candles (ISO 8601 or unix milliseconds) |
| `funding-data MARKET [--start ...] [--end ...] [--days N] [--limit N]` | Show public historical funding rates (default 7 days, limit 50) |
| `trades MARKET [--start ...] [--end ...] [--days N] [--limit N]` | Show recent public trades (default limit 50) |
| `account` | Show margin, collateral, and account value |
| `balances` | List token balances |
| `positions [--market M] [--all]` | List open positions (include closed with `--all`) |
| `orders [--market M] [--history] [--client-id ID] [--status OPEN\|CLOSED\|NEW] [--side buy\|sell] [--start ...] [--end ...] [--limit N]` | List open orders, or query closed and filled order history with `orders --history` |
| `order plan --market M --side buy\|sell (--size N \| --notional USD) [--price P\|mark] [--instruction GTC\|POST_ONLY\|IOC] [--margin-mode auto\|cross\|portfolio]` | Validate a limit order and print its preview, BBO spread, SDK margin, and fee estimate without submitting |
| `order place --market M --side buy\|sell (--size N \| --notional USD) [--price P\|mark] [--instruction GTC\|POST_ONLY\|IOC] [--client-id ID] [--reduce-only] [--allow-mainnet]` | Validate and submit a limit order |
| `order modify ORDER_ID [--price P\|mark] [--size N \| --notional USD] [--instruction GTC\|POST_ONLY\|IOC] [--dry-run] [--margin-mode auto\|cross\|portfolio] [--allow-mainnet]` | Modify an open limit order's price, size, or USD notional (`--dry-run` previews margin and fees without submitting) |
| `order show (ORDER_ID \| --client-id ID)` | Show market, side, size, price, and status for one open order |
| `order cancel (ORDER_ID \| --client-id ID) [--allow-mainnet]` | Cancel one open order by server id or `--client-id` |
| `order cancel-all [--market M] [--allow-mainnet]` | Cancel all open orders, optionally for one market |
| `fills [--market M] [--limit N] [--start ...] [--end ...]` | List recent fills, newest first |
| `funding [--market M] [--limit N] [--start ...] [--end ...]` | List perpetual funding payments |
| `transfers [--status PENDING\|AVAILABLE\|COMPLETED\|FAILED] [--limit N] [--start ...] [--end ...]` | List account deposit, withdrawal, and transfer records |
| `system [--config]` | Show system status, server time, and optional chain config |
| `options list [--underlying BTC,ETH] [--type C,P] [--expiry DATE] [--min-dte N] [--max-dte N] [--strike MIN-MAX] [--sort expiry\|strike\|symbol] [--limit N]` | Filter the option chain (11,000+ markets on testnet) |
| `options show SYMBOL` | Show mark, implied volatility, greeks, and contract rules |
| `deposit plan --l1-address 0x<YOUR_L1_ETH_ADDRESS> --amount 500 [--asset auto,usdc,eth]` | Build unsigned approve and deposit transactions with gas checks |
| `deposit check [--l1-address 0x<YOUR_L1_ETH_ADDRESS>]` | Probe both L1 bridges before signing any approval |
| `deposit page ... [--allow-mainnet]` | Build the plan and serve a local wallet-signing page |
| `deposit status [--l1-address 0x<YOUR_L1_ETH_ADDRESS>]` | Show L2 account state and transfers, plus L1 confirmations and message nonce when an L1 address is known |
| `deposit watch [--watch-timeout S] [--interval S]` | Poll until the deposit credits on L2 or times out |
| `withdraw plan --l1-address 0x<L1> --amount <USDC>` | Preflight an L2-to-L1 USDC withdrawal and estimate L2 fee without submitting |
| `withdraw submit --l1-address 0x<L1> --amount <USDC> [--allow-mainnet]` | Sign and submit Stage-1 L2 withdrawal to the StarkGate bridge |
| `transfer plan --to 0x<L2> --amount <USDC>` | Preflight a Paraclear L2 USDC transfer and estimate fee without submitting |
| `transfer submit --to 0x<L2> --amount <USDC> [--allow-mainnet]` | Sign and submit a Paraclear L2 USDC transfer |
| `paraclear-deposit plan (--amount <USDC> \| --all)` | Preflight an L2 ERC-20 USDC sweep into Paraclear without submitting |
| `paraclear-deposit submit (--amount <USDC> \| --all) [--allow-mainnet]` | Sign and submit an L2 ERC-20 USDC sweep into Paraclear |

Every command prints a table or key-value block by default; pass `--json` for raw output. Run `auth status --check` to make one authenticated request and exit non-zero if rejected.

## Order Lifecycle

Order commands are **limit-only** (`--type market` is rejected): testnet options have no order book, and testnet perps have thin, wide books.

- `order plan` and `order place` run the same validation path. `order plan` prints market, side, size, price, instruction, notional, best bid and offer (bbo) spread context, client_id, and free collateral without submitting.
- `--instruction` selects time-in-force execution: GTC (default), POST_ONLY (maker-only), or IOC (immediate-or-cancel). Previews fetch `/bbo/{market}` best-effort (bbo_status: ok, empty, or unavailable) and emit a non-blocking warning when a POST_ONLY limit price crosses the fetched best bid or ask.
- `--size` uses contract units checked against order_size_increment and max_order_size, or `--notional` (`NOTIONAL=USD` in src/paradex/Makefile) converts a target USD dollar budget on PERP and SPOT markets by flooring `notional / price` down to order_size_increment so effective notional never exceeds the target (OPTION markets reject `--notional` and require `--size` in contracts). `--price` checks price_tick_size, and `--price mark` snaps the mark price to the nearest tick. Minimum notional stays server-side because Paradex evaluates it against mark or spot rather than limit price.
- `order modify ORDER_ID ...` fetches the open order, inherits any omitted market, side, size, price, instruction, and REDUCE_ONLY flag (accepting `--price`, `--size`, or `--notional`), signs a SNIP-12 ModifyOrder payload, and replaces the order atomically (`--dry-run` previews without submitting).
- Every submit carries a client_id (generated if omitted, or supplied via `--client-id` for safe retries) and supports `--reduce-only`. `order show --client-id ID` and `order cancel --client-id ID` operate on open orders by client id, while `orders --history` queries filled, cancelled, and expired orders.
- `order place`, `order modify`, `order cancel`, and `order cancel-all` require `--allow-mainnet` on mainnet. Read commands (`order plan`, `order show`, `orders --history`, `funding`, `transfers`) never do.
- Order commands check the signing key against `/onboarding`. A **main signer** triggers a non-blocking warning because it can also withdraw and transfer; a **subkey** prints no warning.
- Market orders, stop/TP/SL, and MMP are out of scope.

- `order plan` and `order modify --dry-run` run SDK-backed margin and fee previews via `paradex_py.margin` and symbol-batched `/v2/markets` endpoints (live `order place` and live `order modify` skip this fan-out to keep submission fast). `--margin-mode` (`MARGIN_MODE=` in src/paradex/Makefile) selects `auto` (reads `GET /v1/account/margin`), `cross`, or `portfolio` with no silent fallback across methodologies. Unsupported states (`SPOT`, isolated active markets, multi-underlying portfolio margin) report `margin_status: unsupported` and failed fetches report `unavailable` with null values instead of zeroed numbers.
- Previews simulate the post-fill net position (removing the target `order_id` first on `order modify --dry-run`) to show before, after, and delta Initial Margin Requirement (IMR), Maintenance Margin Requirement (MMR), portfolio delta, and post-trade free collateral. Fee estimates are mode-aware (`interactive_fee` in interactive mode; `account/info` tier or `api_fee` in pro mode, with option fee caps and floors) and include signed limit-vs-mid basis points from BBO without calling orderbook.
- `order place` reports free collateral rather than calculating margin, and exits non-zero with the API error if Paradex rejects the order. The opt-in live test (`MARKETS_E2E=1`) places and cancels a resting testnet order.

## Deposit Planning and Verification

`deposit plan` never holds an Ethereum private key. It reads bridge addresses from `/system/config`, checks L1 balances, and emits unsigned transactions for your browser wallet. Send deposits through the bridge contract with your L2 address in the payload; sending funds directly to an L2 address on Ethereum loses them.

- `--asset auto` (default) chooses USDC when the wallet holds enough, otherwise blocking with the shortfall. `--asset eth` bridges native ETH instead.
- USDC deposits emit approve (when allowance is insufficient) and the bridge deposit. Both `deposit plan` and `deposit check` compute the L1-to-L2 **message fee** (the ETH fee for L1-to-L2 message delivery) dynamically via `DEPOSIT_FEE_GAS (20,000) * gas price`, floored at 0.000001 ETH (`--msg-fee` overrides it in `deposit plan`).
- Deposits must route through **Paraclear** (Paradex's L2 clearing contract) via `depositWithMessage(token, amount, paraclear_address, [your_l2_account])`, including native ETH via its placeholder token address. Sending plain deposit directly to an L2 address leaves deposits stuck AVAILABLE with no L2 credit.
- L1 commands select Ethereum mainnet or Sepolia (testnet) from `--env`. On Sepolia, the Paradex bridge accepts only its own USDC (0x29A873159D5e14AcBd63913D4A7E2df04570c666), not canonical Circle USDC (0x1c7D4B196Cb0C7B01d743Fbc6116a902379C7238).
- Plans warn when remaining ETH falls below `--min-eth-reserve` (0.01 ETH), when overhead exceeds `--max-fee-pct` (2%), or when deposits fall below `--min-deposit` (5 USD). `--strict` turns warnings into blockers, and `--allowance AMOUNT` approves a standing USDC allowance.
- Each step pins maxFeePerGas and maxPriorityFeePerGas (with a 0.1 gwei tip floor) so wallets do not inflate fees past the plan. `--json` outputs wallet-ready to, data, and value fields.

Run `deposit check` before approving an allowance. It checks each bridge's identity, balance, per-token cap, recent LogDeposit events, and simulated deposit, reporting open, blocked, or not tested. Wallet shortfalls report not tested instead of blocked.

`deposit page` serves a local (127.0.0.1) page that sends approve, waits for its receipt, sends deposit, and posts transaction hashes back to the CLI (`--out PATH` saves the HTML). `deposit status` combines L2 transfer state with L1 confirmations and the **message nonce** (the bridge's L1-to-L2 sequence number) whenever an L1 address is available (`--l1-address` or stored). When an RPC node has pruned old receipts, `deposit status` reports N (receipt unavailable) rather than claiming the transaction is unmined. When a `DEPOSIT` transfer shows status `AVAILABLE`, `deposit status` also probes the L2 wallet ERC-20 USDC balance outside Paraclear and prints a `paraclear-deposit plan --all` recovery hint only when funds are present (reporting `l2 note` if the RPC probe is unavailable). Use `deposit watch` to poll until the L2 credit lands and deploys the account.

## Guarded L2 Fund Moves

Outbound L2 USDC fund moves require the main Starknet signer in the OS keyring (markets.paradex). Trade-only subkeys and scrubbed stores fail loudly before preparing or submitting any transaction.

- Re-import loop: run `paradex auth set --address 0x<YOUR_L2_ADDRESS>` to temporarily load the main signer, run your `plan` and `submit` commands, and then run `paradex auth clear signer`. Re-importing the main signer for the same account preserves an existing valid active subkey so daily trading stays on ParadexSubkey.
- USDC lookup by symbol: token resolution reads the `USDC` entry from `/system/config` `bridged_tokens` rather than indexing element zero (which is ETH on live Paradex). Amounts are scaled with exact `Decimal` math (6 decimals for ERC-20 or bridge, 8 decimals for Paraclear). Non-positive, `NaN`, or excess-precision inputs fail before any RPC call.
- Account compatibility: inspects Cairo 0 (Argent v0.2/v0.3 proxy) and Cairo 1 (Argent v0.4.0 single-owner and v0.5.0 multi-owner) contracts. Active guardian multisig accounts and EVM-native EIP-191 signers fail loudly.
- Preflight and guards: `plan` subcommands verify balances, API `free_collateral` (for `withdraw` and `transfer`), and L2 fee estimates without submitting. `submit` subcommands require `--allow-mainnet` on mainnet, rerun preflight, sign InvokeV3, poll for terminal execution status (retrying transient `-32603` RPC lag), and print a reminder to run `paradex auth clear signer`.
- Withdraw Stage 2: `withdraw submit` executes Stage 1 on L2 (`initiate_token_withdraw` on StarkGate v2 or `initiate_withdraw` on v1). Complete the Stage-2 Ethereum L1 claim in app.paradex.trade after Starknet L1 finality.
- Recovery sweep: `paraclear-deposit` is for recovering L2 ERC-20 USDC held outside Paraclear (for example after a plain StarkGate deposit). Pass `--all` (`ALL=1` in src/paradex/Makefile) to sweep the full L2 wallet USDC balance without entering an exact amount.

## Operational and Testing Notes

- **Testnet is the default first stop.** `--env testnet` targets Paradex testnet and Sepolia (chain 11155111). The first credited deposit deploys the account and triggers an automatic credit of 100,000 USDC (not 1,000,000). Sub-accounts require a deployed parent (INVALID_PARENT_ACCOUNT).
- **Testnet book behavior.** Testnet options quote marks, IVs, and greeks with empty bid/ask books (0 open interest). Testnet perps carry thin, wide books (for example 43k/48k on BTC-USD-PERP), which reinforces the limit-only design.
- **L1 hash backfill lag and stuck deposits.** Paradex attributes L1 hashes to L2 deposits with a short delay, so `deposit status` can briefly show missing L1 hashes. If a plain StarkGate deposit minted ERC-20 USDC to your L2 account wallet outside Paraclear, `deposit status` reports `l2 wallet usdc` and you can recover it self-service with `paraclear-deposit plan --all` and `paraclear-deposit submit --all` (add `--allow-mainnet` on mainnet). If a deposit never minted on L2 and remains stuck at the bridge, `depositCancelRequest` reverts NO_MESSAGE_TO_CANCEL and operator intervention is required. Always probe with a small first deposit.
- **Signing-page JavaScript execution.** test_paradex_page_js.py executes the rendered script under quickjs with DOM and wallet stubs to catch syntax and account-mismatch bugs (quickjs compiles from source during `make install`).
- **Wire and live coverage.** Offline tests cover request encoding, real SDK HTTP transport (httpx.MockTransport), and console-script subprocesses, while `MARKETS_E2E=1` runs opt-in live checks against Paradex testnet. Live deposits still require manual wallet signing via [the Paradex testnet runbook](../../docs/runbooks/paradex-e2e.md).

## Related docs

- Key management and security: [docs/paradex/key-management.md](../../docs/paradex/key-management.md)
- Rationale and upstream comparison: [docs/paradex/upstream-comparison.md](../../docs/paradex/upstream-comparison.md)
- Runbook: [docs/runbooks/paradex-e2e.md](../../docs/runbooks/paradex-e2e.md)
- Specs: [docs/specs/paradex/](../../docs/specs/paradex/)
