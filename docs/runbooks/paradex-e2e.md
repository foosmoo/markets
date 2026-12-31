# Paradex Testnet End-to-End Runbook

Part of [the runbooks](README.md).

This runbook walks through a human-driven session on Paradex testnet. It complements the automated test layers:

| Layer | Command | Touches the network |
| --- | --- | --- |
| Offline suite | `make -C src/paradex test` | no |
| Live suite (opt-in) | `make -C src/paradex e2e` | yes, Paradex testnet and Sepolia RPC |
| This runbook | manual | yes, plus a wallet signature for deposits |

The package wrappers in `src/paradex/Makefile` default `PARADEX_ENV` to `testnet`. No real funds can move here.

## 0. Prerequisites

- Run `make install` at the repository root to create `.venv` (`quickjs` compiles from source).
- Verify an unlocked **OS keyring** (the operating system's encrypted credential service, such as Secret Service on Linux or Keychain on macOS, under service `markets.paradex`):

```bash
.venv/bin/python -c "import keyring; print(keyring.get_keyring())"
# expect an unlocked backend, not keyring.backends.fail.Keyring
```

- If you have an older version 1 or version 2 `credentials.json` file, migrate its keys to the OS keyring first:

```bash
make -C src/paradex auth-migrate DRY_RUN=1
make -C src/paradex auth-migrate
```

- Store your testnet Layer 2 (L2) Starknet address, Layer 1 (L1) Ethereum wallet address, and main L2 private key. To find them in the Paradex testnet web app (`app.testnet.paradex.trade`), connect your Sepolia wallet, open your Profile or Account menu in the top-right corner, and select Wallet. Copy the displayed Paradex (L2) address and main private key, then store them without echoing the key:

```bash
make -C src/paradex auth-set L2=0xYOUR_L2 L1=0xYOUR_L1
```

- Hold about 0.01 Sepolia ETH in that L1 wallet for gas and the **message fee** (the ETH fee paid for L1-to-L2 message delivery).

> Two Sepolia rules apply. First, the Paradex bridge accepts only its own test USDC token (0x29A873159D5e14AcBd63913D4A7E2df04570c666), not canonical Circle USDC. Second, storing `--l1-address` allows `deposit-check`, `deposit-plan`, and `deposit-status` to query L1 balances and receipts automatically.

## 1. Offline Sanity Check

Run the package offline suite before touching testnet:

```bash
make -C src/paradex test
```

Fix any offline failure first because automated checks are faster than manual runs.

## 2. Authentication Check

Verify your stored testnet credential and confirm it authenticates against Paradex:

```bash
make -C src/paradex auth
make -C src/paradex auth-check
```

Expect your L2 and L1 addresses, `key_type: main`, `token_usage: interactive`, `secret_storage: keyring (markets.paradex)`, file mode `-rw-------`, and `auth check: OK` with `token_usage interactive`. A failure points to a missing, locked, or mismatched key.

Interactive sessions (`interactive`, the default) route `bbo`, `orderbook`, and order preview quotes through `/interactive` to access retail RPI liquidity. Pass `PRO=1` (or `--pro` / `PARADEX_AUTH_MODE=pro`) to inspect standard API quotes and pro sessions instead:

```bash
make -C src/paradex bbo MARKET=BTC-USD-PERP PRO=1
```

## 3. Public and Pre-Deposit Read Checks

Run read-only public, account, and bridge checks before deploying an account or signing a deposit:

```bash
make -C src/paradex system CONFIG=1
make -C src/paradex markets KIND=PERP BASE=BTC,ETH
make -C src/paradex summary MARKET=BTC-USD-PERP
make -C src/paradex bbo MARKET=BTC-USD-PERP
make -C src/paradex orderbook MARKET=BTC-USD-PERP DEPTH=5
make -C src/paradex klines MARKET=BTC-USD-PERP RESOLUTION=60 DAYS=1
make -C src/paradex funding-data MARKET=BTC-USD-PERP DAYS=1 LIMIT=5
make -C src/paradex trades MARKET=BTC-USD-PERP LIMIT=5
make -C src/paradex options UNDERLYING=BTC MAX_DTE=30 LIMIT=5
make -C src/paradex option SYMBOL=BTC-USD-26DEC26-100000-C
make -C src/paradex account
make -C src/paradex balances
make -C src/paradex deposit-check
make -C src/paradex deposit-plan AMOUNT=0.001 ASSET=eth
```

Notes:

- Replace `SYMBOL=...` in `option` with a live symbol from `options` if that expiry has rolled off.
- On an unfunded account, `account` reports status UNSPECIFIED with zero collateral and `balances` is empty.
- Testnet options quote marks, implied volatilities (IVs), and greeks, while their order books stay empty.
- `deposit-check` reports open, blocked, or not tested for each bridge. Pass `ASSET=eth` if your Sepolia wallet holds ETH without test USDC. `deposit-plan` exits non-zero with BLOCKED when Sepolia ETH is too low, without signing anything.

## 4. Manual Deposit Flow

Skip to Section 5 if `account` already shows status ACTIVE with funded collateral and you do not need to re-verify wallet signing.

Plan a small probe deposit first, sign it in your browser wallet, and watch for the L2 credit:

```bash
make -C src/paradex deposit-plan AMOUNT=0.001 ASSET=eth
make -C src/paradex deposit-page AMOUNT=0.001 ASSET=eth
make -C src/paradex deposit-watch
make -C src/paradex deposit-status
make -C src/paradex account
make -C src/paradex balances
```

Notes:

- The signing page (`http://127.0.0.1:8865` on testnet) connects your wallet, verifies the account and chain, and routes deposits through **Paraclear** (Paradex's L2 clearing contract).
- The plan pins `maxFeePerGas` and `maxPriorityFeePerGas` so the wallet cannot inflate gas fees.
- `deposit-plan` warns when a deposit sits below `--min-deposit` (5 USD) because the message fee dominates small deposits. Treat that warning as normal for a first probe.
- The first credited deposit deploys the Paradex account (status moves from UNSPECIFIED to ACTIVE) and triggers an automatic test credit of roughly 100,000 USDC.
- `deposit-status` displays L1 confirmations and the **message nonce** (the bridge's L1-to-L2 sequence number) beside the L2 transfer status. When an RPC node has pruned old receipts, confirmations read `N (receipt unavailable)`.

## 5. Trading Subkey Lifecycle

Create and verify a scoped **subkey** (a trade-only Starknet L2 key without withdrawal or transfer permissions). The `subkey-create` wrapper invokes `paradex auth subkey create`:

```bash
make -C src/paradex subkey-create NAME=testnet-cli PRESERVE_SIGNER=1
make -C src/paradex auth-check
make -C src/paradex subkeys
make -C src/paradex auth-keys
make -C src/paradex auth-keys WITH_REVOKED=1
make -C src/paradex subkey-show PUBKEY=0xSUBKEY_PUBKEY
make -C src/paradex subkey-rename PUBKEY=0xSUBKEY_PUBKEY NAME=testnet-trading
make -C src/paradex subkey-use MAIN=1
make -C src/paradex subkey-use PUBKEY=0xSUBKEY_PUBKEY
```

Substitute the `public_key` printed by `subkey-create` into `PUBKEY=0x...`. Pass `PRESERVE_SIGNER=1` here because `auth subkey create` activates the subkey and scrubs the main key by default, whereas server-side subkey updates and Section 8 require the main signer. Outside this runbook, run `.venv/bin/paradex --env testnet auth clear signer` once you no longer need the main signer in the OS keyring.

`auth-keys` audits both Starknet subkeys and REST API tokens or long-lived JWTs (metadata only, never printing raw token secrets) and works even when the active local key is a trade-only subkey. Revoking a REST token removes it server-side from `GET account/tokens` immediately, whereas `WITH_REVOKED=1` retains revoked subkeys and surfaces any unrevoked expired tokens.

## 6. Order Lifecycle and Ledger Checks

Pick a limit price roughly half of the current `BTC-USD-PERP` mark price (shown as `40000` and `40100` below) with `INSTRUCTION=POST_ONLY` so the order rests instead of filling immediately:

```bash
# Preview contract-sized and USD notional orders with live BBO, margin, and fee context.
make -C src/paradex order-plan MARKET=BTC-USD-PERP SIDE=buy SIZE=0.001 PRICE=mark
make -C src/paradex order-plan MARKET=BTC-USD-PERP SIDE=buy NOTIONAL=100 PRICE=40000 INSTRUCTION=POST_ONLY
make -C src/paradex order-plan MARKET=BTC-USD-PERP SIDE=buy SIZE=0.001 PRICE=40000 MARGIN_MODE=portfolio PRO=1

# Place a resting order with an explicit client_id, inspect, modify, and cancel it.
make -C src/paradex order-place MARKET=BTC-USD-PERP SIDE=buy NOTIONAL=100 PRICE=40000 INSTRUCTION=POST_ONLY CLIENT_ID=runbook-1
make -C src/paradex orders
make -C src/paradex order-show CLIENT_ID=runbook-1
make -C src/paradex order-modify ORDER_ID=ORDER_ID PRICE=40100 DRY_RUN=1
make -C src/paradex order-modify ORDER_ID=ORDER_ID PRICE=40100
make -C src/paradex order-modify ORDER_ID=ORDER_ID NOTIONAL=150
make -C src/paradex order-cancel CLIENT_ID=runbook-1

# Confirm closed order history and inspect account ledgers.
make -C src/paradex orders HISTORY=1 CLIENT_ID=runbook-1 LIMIT=5
make -C src/paradex positions ALL=1
make -C src/paradex fills LIMIT=10
make -C src/paradex funding LIMIT=10
make -C src/paradex transfers LIMIT=10
```

Verify each behavior as you go:

- Under the active subkey, `order-plan` and `order-place` show `key kind       subkey` (suppressing the main-signer withdrawal warning) and `token usage    interactive`.
- `NOTIONAL=100` floors the contract size down to `order_size_increment` so effective notional never exceeds 100 USD.
- Previews include **Best Bid and Offer** (BBO) context (`ok`, `empty`, or `unavailable`) and warn if a `POST_ONLY` price crosses the fetched best ask or bid.
- `order-plan` and `order-modify DRY_RUN=1` include SDK-backed margin mode, initial and maintenance margin deltas, post-trade free collateral, mode-aware fee estimates, and signed limit-vs-mid bps. Pass `MARGIN_MODE=cross` or `MARGIN_MODE=portfolio` to override auto detection from `GET /v1/account/margin`. Live `order-place` and `order-modify` skip this preview fan-out.
- `order-modify` inherits omitted fields from the open order, signs a SNIP-12 `ModifyOrder` payload, and supports both `PRICE=...` and `NOTIONAL=...` updates.
- Pass a fresh `CLIENT_ID=...` if you repeat the cycle, because `order-show CLIENT_ID=...` queries open orders only.

### Guarded L2 Fund Move Preflight

While `PRESERVE_SIGNER=1` from Section 5 keeps the testnet main signer in the OS keyring, run the three read-only L2 fund-move preflight plans:

```bash
make -C src/paradex withdraw-plan L1=0x0F2598F9Ba9a44A5782cA23B6b15A2535C9Cb218 AMOUNT=1
make -C src/paradex transfer-plan TO=0x0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcde AMOUNT=1
make -C src/paradex paraclear-deposit-plan AMOUNT=1
make -C src/paradex paraclear-deposit-plan ALL=1
```

Replace the placeholder `L1` and `TO` addresses with real test destinations before running a live `submit`. Both `withdraw-plan` and `transfer-plan` verify Paraclear balance, API `free_collateral`, and L2 fee estimates without submitting. `paraclear-deposit-plan` inspects L2 wallet ERC-20 USDC balance outside Paraclear and exits 1 with `BLOCKED` if the wallet balance is below `AMOUNT` (or equal to 0 when `ALL=1` / `--all` is passed).

## 7. Guardrail and Negative-Path Checks

Run these checks to confirm local safety guards and error paths exit non-zero without guessing or substituting data:

```bash
# Mainnet write guard blocks writes without ALLOW_MAINNET=1 before reading keys.
make -C src/paradex order-cancel-all PARADEX_ENV=mainnet
make -C src/paradex transfer-submit TO=0x0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcde AMOUNT=1 PARADEX_ENV=mainnet

# Legacy 'prod' environment name is refused in favor of 'mainnet'.
make -C src/paradex system PARADEX_ENV=prod

# USD notional sizing is refused on OPTION contracts (replace with a live option symbol).
make -C src/paradex order-plan MARKET=BTC-USD-26DEC26-100000-C SIDE=buy NOTIONAL=100 PRICE=500

# Closed client_id on open-order lookup fails and points to orders --history.
make -C src/paradex order-show CLIENT_ID=runbook-1
```

## 8. Automated Live Suite and Cleanup

Run the opt-in live tests for `paradex` (this avoids touching other monorepo services such as paid TradingView quota), then verify zero test orders remain open:

```bash
make -C src/paradex e2e
make -C src/paradex orders
make -C src/paradex auth-keys
# Optional: revoke the runbook subkey when finished (reverts local active key to main).
make -C src/paradex subkey-revoke PUBKEY=0xSUBKEY_PUBKEY
```

`make -C src/paradex e2e` executes the 14 default testnet live checks (public system, markets, options, historical `funding-data`, recent `trades`, account, bridge preflight, `auth keys` audit, `order plan` margin and fee preview, L2 fund-move `plan` preflights, resting order place/cancel, subkey lifecycle, `POST_ONLY` partial `order modify` with `client_id` and history, and notional sizing; optional IOC fill and `PARADEX_E2E_FUND_SUBMIT=1` fund submit checks remain opt-in).

## Recovery Notes

- **OS keyring unavailable or locked.** Authenticated commands fail with `CredentialError` rather than falling back to plaintext keys. Unlock Secret Service or Keychain and retry.
- **Version 1 or version 2 store refused.** Run `make -C src/paradex auth-migrate` to move keys into the OS keyring and upgrade `credentials.json` to version 3.
- **Account status is UNSPECIFIED on orders or subkeys.** Complete Section 4 so the first credited deposit deploys the Paradex account.
- **Signing page did not open or paused.** Check behind the active window for a hidden wallet popup, or open `http://127.0.0.1:8865` manually (`NO_OPEN=1`). Click Connect, tick the confirmation box, and click Send.
- **Wrong account or network in the wallet.** The signing page disables Send when the connected account or chain disagrees with the plan. Switch accounts or networks in your wallet and click Reconnect.
- **Deposit stays AVAILABLE with no L2 credit.** Run `deposit status` to check `l2 wallet usdc`. If ERC-20 USDC is sitting in your L2 account wallet outside Paraclear (for example from a plain StarkGate deposit), recover it self-service with `paraclear-deposit plan --all` and `paraclear-deposit submit --all` (add `--allow-mainnet` on mainnet; `ALL=1` in Make wrappers). If the bridge message never minted tokens on L2, `depositCancelRequest` reverts on this deployment and operator help is still required. Always probe with a small first deposit.
- **`subkey-cidrs` or `CIDR=...` fails with HTTP 403.** Paradex rejects CIDR allowlists when account-level IP restrictions are not enabled on the account.
- **Order rejected or filled immediately.** `order-place` prints the API rejection verbatim and exits non-zero. Use `INSTRUCTION=POST_ONLY` and a resting price away from mark when testing order modification and cancellation.
