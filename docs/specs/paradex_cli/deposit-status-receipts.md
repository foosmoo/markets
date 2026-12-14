# Spec: Deposit status when the node has pruned a receipt

- **Slug:** deposit-status-receipts
- **Project:** paradex-cli
- **Date:** 2026-11-28
- **Status:** built and verified (262 tests, 94% coverage)
- **PR:** standalone bug fix; independent of the order work already merged.

## Request

`deposit status` prints **"not mined"** for the two mainnet deposits that were
credited days ago. Confirmed live: both txs are on Ethereum mainnet (block
~26,486,300) and `eth_getTransactionByHash` returns them, but the public RPC
(`ethereum-rpc.publicnode.com`) returns **no receipt** for them — it keeps
receipts only for recent blocks. `transaction_detail` treats a missing receipt as
"not mined", so a node that cannot see an old receipt makes a confirmed deposit
look unmined. That is the degraded-path failure `AGENTS.md` warns about: missing
data is being turned into a confident, wrong answer.

Related docs drift, found in the same check: the README and a code comment say L1
work is opt-in via `--l1-address`, but `_resolve_l1_address` falls back to the
address stored for the environment, so a bare `deposit status` **does** make
Ethereum calls when the store has an L1 address.

## Scope

**In scope**

- `paradex_l1.transaction_detail` returns a `state`:
  `mined` (receipt present), `receipt-unavailable` (no receipt, but the tx is on
  chain per `eth_getTransactionByHash`), `pending` (no receipt, tx in mempool),
  `not-found` (neither).
- `transaction_detail` makes the `eth_getTransactionByHash` fallback **only** when
  the receipt is absent, so the normal path is unchanged.
- For `receipt-unavailable`, confirmations are computed from the tx's block
  number; the message nonce is reported as unknown (it lives in the receipt logs).
- `_confirmations` renders each state truthfully and never says "not mined" for a
  transaction the node can see is on chain.
- README and the code comment reconciled: L1 work happens when an L1 address is
  known (flag or store), not strictly when the flag is past.
- A test that would have caught this: a fake RPC with no receipt but a mined tx.

**Out of scope / non-goals**

- Changing when `deposit status` makes L1 calls (store-supplied default stays).
- Reworking `verify_hashes` (the `deposit page` path); it already distinguishes
  pending from not-found.
- Archive-node configuration, provider choice, or retries.
- Recovering the stuck 10 USDC deposit itself (operator-side).

## Open questions

| Question | Resolution |
| --- | --- |
| Is "no receipt" always "not mined"? | No. Providers prune old receipts; the tx can still be mined. |
| Can we read status/logs without a receipt? | No. We can prove it is on chain from `blockNumber`, but not the outcome or the message nonce. Say so. |
| Extra RPC call on the happy path? | No — the fallback only runs when the receipt is missing. |
| Change the default L1 gating? | No; document the store fallback instead. |

## Acceptance criteria

Prefixes: `tx-*` transaction detail, `conf-*` rendering, `cli-1`, `doc-1`,
`suite-1`.

Sources: `B3` error paths; `PRJ-degraded` degraded dependencies must be tested;
`PRJ-exec` real logic executed; `X` elicited by the live observation.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| tx-1 | Given a receipt, when `transaction_detail` runs, then state is `mined`, with the block, confirmations and message nonce as before. | B4 | `test_transaction_detail_reads_a_receipt` | pass |
| tx-2 | Given no receipt but a tx with a block number, when it runs, then state is `receipt-unavailable`, `mined` is true, and confirmations come from that block. | PRJ-degraded | `test_transaction_detail_reports_a_pruned_receipt_as_on_chain` | pass |
| tx-3 | Given no receipt and a tx with a null block number, when it runs, then state is `pending` and `mined` is false. | B3 | `test_transaction_detail_reports_a_mempool_transaction_as_pending` | pass |
| tx-4 | Given neither a receipt nor a transaction, when it runs, then state is `not-found` and `mined` is false. | B3 | `test_transaction_detail_reports_a_missing_transaction` | pass |
| tx-5 | Given a receipt, when it runs, then it never asks `eth_getTransactionByHash` (no extra call on the happy path). | B4 | `test_transaction_detail_does_not_look_up_a_mined_tx_twice` | pass |
| conf-1 | Given a mined detail, when `_confirmations` renders, then it is the number, not "not mined". | B4 | `test_confirmations_renders_a_mined_number` | pass |
| conf-2 | Given a `receipt-unavailable` detail, when it renders, then it names the limitation (e.g. `13 (receipt unavailable)`) and never says "not mined". | PRJ-degraded | `test_confirmations_names_a_missing_receipt` | pass |
| conf-3 | Given `pending` or `not-found`, when it renders, then it says `pending` or `not found` respectively. | B3 | `test_confirmations_renders_pending_and_not_found` | pass |
| cli-1 | Given an L1 hash the node has pruned, when `deposit status` runs, then the deposit is shown as on chain with an unavailable receipt, not as "not mined". | PRJ-degraded | `test_deposit_status_marks_a_pruned_receipt` | pass |
| doc-1 | Given the README, when read, then it states that L1 detail needs an L1 address (flag or store) and explains the pruned-receipt wording. | X | `test_readme_explains_l1_gating_and_receipts` | pass |
| suite-1 | Given the change, when `make test` runs, then the whole suite passes and no unrelated test was weakened. | B5 | `make test`, `make coverage` | pass |

**Recorded as not applicable**

- *Secrets*: no storage change.
- *Environment-specific*: the bug is provider-dependent, not env-dependent; the
  fake covers the pruned case for both.
- *Executable logic*: the rendering is asserted on the string it produces and the
  data it returns, driven by command tests.

**Manual verification**

- `migrate-1`-style live check: re-run `deposit status` on mainnet (the store has
  the L1 address) and confirm the two credited deposits no longer read
  "not mined", and that the stuck deposit also shows its real state rather than a
  false one. Named because it depends on the live RPC's pruning behaviour, which
  a test cannot reproduce faithfully.

## Test plan

- `test_paradex_l1.py`: `tx-1..5`, `conf-1..3` with a tiny fake RPC.
- `test_paradex_cli.py`: `cli-1`, `doc-1` with the existing fakes.
- Update `test_transaction_detail_reports_an_unmined_transaction` to the new
  `state` shape — a rename, not a weakening; add the pending and pruned cases.
- No network; no new dependencies.

## Risks and deferred work

- The tx-by-hash fallback is one more call per **missing** receipt only.
- A `receipt-unavailable` row cannot show the outcome (reverted vs succeeded) or
  the message nonce; that is an honest limit, not a guess.
- Providers vary: some keep receipts forever, some prune aggressively. The
  wording is provider-neutral.
- The `verify_hashes` path still reports "not found" for a pruned receipt; it is
  outside this fix, but the same wording question applies there if it bites.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| tx-1..5, conf-1..3, cli-1, doc-1 | `make test` | pass — 262 passed |
| manual | live `deposit status` on mainnet | pass — the credited deposits now read `43412 (receipt unavailable)`, not "not mined" |
| suite-1 | `make test`, `make coverage` | pass — 262 passed, 1 skipped; 94% total; `paradex_l1` 100% |

## Build log

- Phase 1-2: framed from the live observation that two credited deposits showed
  "not mined"; direct RPC checks confirmed pruned receipts rather than unmined
  transactions.
- Build: `transaction_detail` states test-first (`tx-1..5`), then `_confirmations`
  (`conf-1..3`), then the CLI-level pruned-receipt case (`cli-1`), then the docs.
  The old "unmined transaction" assertion was rewritten to the new `state` shape
  and the pending/pruned cases were added — a rename, not a weakening.
- The same PR carries the doc-accuracy housekeeping requested alongside the fix:
  `AGENTS.md` no longer calls the CLI read-only; the README's guard list now
  names the order writes; "every testnet book is empty" is corrected to
  "options have no book, perps have thin wide ones"; and the stale "testnet e2e
  is the missing layer" bullet is rewritten for the Sepolia-capable tool.
- Live: re-ran `deposit status` on mainnet; all three deposits now show real
  confirmations with `(receipt unavailable)`, including the stuck 10 USDC one.
