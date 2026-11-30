# Testnet end-to-end runbook

A person-driven journey through the real tools on Paradex **testnet**, in the
order they are meant to be used. It complements the automated layers:

| Layer | Command | Touches the network |
| --- | --- | --- |
| Offline suite | `make test` | no |
| Live suite (opt-in) | `make e2e` | yes, testnet / Binance / Yahoo |
| This runbook | manual | yes, plus a wallet signature for the deposit |

Everything here is **testnet** (`--env testnet`). It cannot move real funds. The
one step that cannot be automated is signing the deposit in your wallet.

## 0. Prerequisites

- `make install` has run at the repo root (creates `.venv`, installs the
  packages; `quickjs` builds from source).
- A **testnet** L2 credential is stored: `.venv/bin/paradex-cli --env testnet
  auth set --address 0x...` (the key is prompted for, hidden).
- The L1 wallet has some **Sepolia ETH** for gas and the message fee. Faucets
  are outside this repo.
- Optional: test USDC on Paradex testnet. The first credited deposit deploys the
  account and the auto-credit lands (about 100,000 USDC).

> Two Sepolia gotchas: the Paradex bridge services **its own** USDC
> (`0x29A873159D5e14AcBd63913D4A7E2df04570c666`), **not** canonical Circle USDC;
> and the L1 detail in `deposit status` needs an L1 address (from `--l1-address`
> or the store).

## 1. Offline sanity first

```bash
make test          # 300+ tests, the live ones skipped
```

If this is red, fix it before touching testnet; the automated layers are cheaper
than a manual run.

## 2. Authenticate

```bash
.venv/bin/paradex-cli --env testnet auth status --check
```

Expect your L2/L1 addresses and `auth check: OK`. A failure here is a bad or
mis-scoped key, not a testnet problem.

## 3. Read-only smoke (no writes, no funds move)

```bash
make -C src/paradex_cli system            # server state and time
make -C src/paradex_cli markets --market BTC-USD-PERP
make -C src/paradex_cli options UNDERLYING=BTC LIMIT=5   # empty book is expected
make -C src/paradex_cli account           # margin, collateral, account value
make -C src/paradex_cli balances
make -C src/paradex_cli deposit-check     # bridge preflight (uses the stored L1 address)
make -C src/paradex_cli deposit-plan AMOUNT=0.001 ASSET=eth
```

Notes:

- Testnet **options have no book**; the chain lists thousands of markets with
  marks/IVs only. That is expected, not a fault.
- `deposit check` reports `open`, `blocked`, or `not tested`; a bridge at its
  cap can block deposits even though it holds funds.
- `deposit plan` may be **BLOCKED** for too little ETH; that is a valid result.
  It never signs.

## 4. The live suite

```bash
make e2e            # sets MARKETS_E2E=1; runs each project's e2e tests
```

This places and cancels a real resting order on testnet (far below the mark, so
it cannot fill) and runs the read-only live checks. Skip this if you want to
keep testnet untouched and do the steps by hand instead.

## 5. The order journey (writes, testnet)

```bash
# Preview first: nothing is sent.
make -C src/paradex_cli order-plan MARKET=BTC-USD-PERP SIDE=buy SIZE=0.001 PRICE=mark

# Place: the preview and the submit share one validation path.
make -C src/paradex_cli order-place MARKET=BTC-USD-PERP SIDE=buy SIZE=0.001 PRICE=mark

make -C src/paradex_cli orders                      # list what rests
make -C src/paradex_cli order-show ORDER_ID=...
make -C src/paradex_cli order-cancel ORDER_ID=...   # or order-cancel-all
```

Use `--dry-run` on `order-modify` to preview a replacement. Every order carries
a `client_id` (shown in the output) that you can reuse via `--client-id` for a
safe retry. A main-signer key prints a warning that it can also withdraw; a
subkey does not.

## 6. The deposit journey (manual — the wallet signs)

```bash
# 1. Plan (read-only): choose a small first amount, e.g. 0.001 ETH or 1 USDC.
make -C src/paradex_cli deposit-plan AMOUNT=0.001 ASSET=eth

# 2. Serve the signing page and send the transactions from your wallet.
make -C src/paradex_cli deposit-page AMOUNT=0.001 ASSET=eth

# 3. Wait for the credit and confirm it on both sides.
make -C src/paradex_cli deposit-watch
make -C src/paradex_cli deposit-status L1=0x...     # L1 detail needs the address
```

Expected: the page connects your wallet, checks the account and network, and
sends `approve` (USDC only) then the deposit through Paraclear. The CLI then
warns if the deposit is under `--min-deposit` (the message fee dominates a tiny
deposit); treat that as information for a first probe.

Pin the fee fields (the plan already does) so the wallet cannot inflate them.
Start **small**: the first deposit is the probe.

## 7. Verify and clean up

```bash
make -C src/paradex_cli balances           # the credit should appear
make -C src/paradex_cli orders             # nothing left resting
```

`deposit status` shows both sides: the L1 hash, confirmations and the L1→L2
message nonce, next to the L2 status. A provider that has pruned the receipt
shows `N (receipt unavailable)` — the deposit is on chain, but that node can no
longer read its outcome.

## Recovery notes

- **Page did not open / nothing happened.** Look for a wallet popup behind the
  window; click Connect, then tick the box, then Send. The page holds no keys.
- **Wrong account or chain.** The page names the mismatch and keeps Send
  disabled; click Reconnect after switching in the wallet, and use the Switch
  button for the network.
- **Deposit shows `AVAILABLE` with no L2 hash.** The self-service reclaim
  (`depositCancelRequest`) reverts on this deployment, so a stuck deposit needs
  the operator. Use the smallest first amount for this reason.
- **Order rejected.** `order place` prints the API error verbatim and exits
  non-zero; the preview is a report, not a margin calculation.

## Other projects (optional)

```bash
make -C src/ibp run                # slice a Binance BTCUSDT window
make -C src/rebalance_arb run      # NDX rebalance scan (Yahoo/Wikipedia)
```

Both have opt-in live tests too (`make e2e`).
