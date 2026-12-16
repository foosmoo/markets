# Paradex Testnet End-to-End Runbook

Part of [the runbooks](README.md).

This runbook walks through a human-driven session on Paradex **testnet**. It complements the automated test layers:

| Layer | Command | Touches the network |
| --- | --- | --- |
| Offline suite | `make test` | no |
| Live suite (opt-in) | `make e2e` | yes, testnet, Binance, and Yahoo |
| This runbook | manual | yes, plus a wallet signature for deposits |

All commands below target **testnet** (`--env testnet`). No real funds can move here. Signing a deposit in a browser wallet is the only step that stays manual.

## Prerequisites

- Run `make install` at the repository root to create `.venv` (`quickjs` builds from source).
- Store a **testnet** Layer 2 (L2) credential with `.venv/bin/paradex-cli --env testnet auth set --address 0x...`. The CLI prompts for the private key without echoing it.
- Hold some **Sepolia ETH** in your Layer 1 (L1) Ethereum wallet for gas and the **message fee** (the ETH fee sent to cover L1-to-L2 message delivery). Faucets sit outside this repository.
- Optional: test USDC on Paradex testnet. The first credited deposit deploys the Paradex account and triggers an automatic test credit of about `100,000 USDC`.

> Two Sepolia rules apply. First, the Paradex bridge accepts only its own USDC token (`0x29A873159D5e14AcBd63913D4A7E2df04570c666`), not canonical Circle USDC. Second, L1 detail in `deposit status` requires an L1 address from `--l1-address` or the credential store.

## Offline Sanity Check

Run the offline suite before touching testnet:

```bash
make test          # runs offline unit and integration tests; skips live e2e
```

Fix any offline failure first because automated checks are faster than manual runs.

## Authentication Check

Verify your stored testnet credential against the API:

```bash
.venv/bin/paradex-cli --env testnet auth status --check
```

Expect your L2 and L1 addresses plus `auth check: OK`. A failure here points to a bad or mismatched key. To trade with a scoped **subkey** (a trade-only Starknet key without withdrawal rights), run `.venv/bin/paradex-cli --env testnet auth subkey create --name testnet-cli --use`.

## Read-Only Smoke Checks

Run read-only public, account, and deposit checks before placing orders or signing deposits:

```bash
make -C src/paradex_cli system            # server state and time
make -C src/paradex_cli markets MARKET=BTC-USD-PERP
make -C src/paradex_cli options UNDERLYING=BTC LIMIT=5   # empty book is expected
make -C src/paradex_cli account           # margin, collateral, account value
make -C src/paradex_cli balances
make -C src/paradex_cli deposit-check     # bridge preflight using stored L1 address
make -C src/paradex_cli deposit-plan AMOUNT=0.001 ASSET=eth
```

Notes:

- Testnet **options have no order book**. The chain lists thousands of contracts with marks and implied volatilities (IVs) only.
- `deposit check` reports `open`, `blocked`, or `not tested`. A bridge at its deposit cap blocks new deposits even when it holds funds.
- `deposit plan` may report `BLOCKED` when ETH is too low. That outcome is valid and nothing is signed.

## Automated Live Suite

Run the opt-in live test suite across all monorepo packages:

```bash
make e2e            # sets MARKETS_E2E=1; runs each project's live tests
```

This target places and cancels a real resting order on testnet far below the mark price so it cannot fill. It also runs the read-only live checks. Skip this step if you prefer manual checks only.

## Order Lifecycle Checks

Preview, submit, inspect, and cancel a resting limit order on testnet:

```bash
# Preview first; no order is sent. Pass SIZE=0.001 or NOTIONAL=100 (on PERP/SPOT).
make -C src/paradex_cli order-plan MARKET=BTC-USD-PERP SIDE=buy SIZE=0.001 PRICE=mark
make -C src/paradex_cli order-plan MARKET=BTC-USD-PERP SIDE=buy NOTIONAL=100 PRICE=mark

# Place the order using the same validation path as order-plan.
make -C src/paradex_cli order-place MARKET=BTC-USD-PERP SIDE=buy SIZE=0.001 PRICE=mark

make -C src/paradex_cli orders                      # list open orders
make -C src/paradex_cli order-show ORDER_ID=...
make -C src/paradex_cli order-modify ORDER_ID=... PRICE=mark DRY_RUN=1
make -C src/paradex_cli order-modify ORDER_ID=... NOTIONAL=150 DRY_RUN=1
make -C src/paradex_cli order-cancel ORDER_ID=...   # or order-cancel-all
make -C src/paradex_cli orders HISTORY=1 LIMIT=10   # closed and filled order history
make -C src/paradex_cli funding LIMIT=10
make -C src/paradex_cli transfers LIMIT=10
```

Pass `NOTIONAL=USD` (`--notional`) instead of `SIZE=N` on `PERP` and `SPOT` markets to floor a target USD budget down to `order_size_increment`. Previews also display live `bbo` spread context (`ok`, `empty`, or `unavailable`) and warn when a `POST_ONLY` price crosses the fetched best bid or ask. Pass `DRY_RUN=1` to `order-modify` to preview a price, size, or notional update without re-entering unchanged fields. Set `INSTRUCTION=POST_ONLY` or `INSTRUCTION=IOC` on `order-plan` and `order-place` when you need maker-only or immediate-or-cancel execution. Each order carries a `client_id` value that you can reuse with `CLIENT_ID=...` (`--client-id`) for safe retries, `order-show`, `order-cancel`, or `orders HISTORY=1`. A main signer key prints a warning because it can also withdraw funds. A registered **subkey** (a trade-only L2 key without withdrawal permissions) prints no warning.

## Manual Deposit Flow

Plan a small probe deposit first, sign it in your browser wallet, and watch for the L2 credit:

```bash
# 1. Plan the deposit (read-only): pick a small probe amount such as 0.001 ETH.
make -C src/paradex_cli deposit-plan AMOUNT=0.001 ASSET=eth

# 2. Serve the local signing page and approve the wallet prompts.
make -C src/paradex_cli deposit-page AMOUNT=0.001 ASSET=eth

# 3. Watch for the L2 credit and check both L1 and L2 state.
make -C src/paradex_cli deposit-watch
make -C src/paradex_cli deposit-status L1=0x...     # L1 detail needs an L1 address
```

The signing page connects your wallet, verifies the account and network, and sends `approve` (for USDC) followed by a deposit routed through **Paraclear** (Paradex's L2 clearing contract). The planner warns when a deposit sits below `--min-deposit` because the message fee dominates small deposits. Treat that warning as guidance for a small first probe.

The plan pins `maxFeePerGas` and `maxPriorityFeePerGas` so the wallet cannot inflate transaction fees. Start small because the first deposit acts as a live probe.

## Verification and Cleanup

Confirm the updated balance and verify no test orders remain open:

```bash
make -C src/paradex_cli balances           # confirm the new credit appears
make -C src/paradex_cli orders             # confirm no test orders remain open
```

`deposit status` shows both sides together: the L1 transaction hash, confirmation count, and **message nonce** (the bridge's L1-to-L2 sequence number) next to the L2 transfer status. When an RPC node has pruned old receipts, the confirmation column displays `N (receipt unavailable)`. That label means the transaction is on chain, but the node can no longer read its receipt or message nonce.

## Recovery Notes

- **Page did not open or paused.** Check behind the active window for a hidden wallet popup. Click Connect, tick the confirmation box, and click Send. The page never holds private keys.
- **Wrong account or network.** The page disables Send when the connected account or network disagrees with the plan. Switch accounts in your wallet and click Reconnect, or click Switch network.
- **Deposit stays `AVAILABLE` with no L2 hash.** Self-service reclaim (`depositCancelRequest`) reverts on this deployment. Recovering a stuck deposit requires operator help, so always probe with a small amount first.
- **Order rejected.** `order place` prints the API rejection verbatim and exits non-zero. The preview reports free collateral rather than computing margin.
