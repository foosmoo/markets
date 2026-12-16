# Spec: Opt-in live end-to-end suite across the monorepo

- **Slug:** live-e2e
- **Project:** all three packages
- **Date:** 2026-11-30
- **Status:** built and verified (live run against testnet, Binance and Yahoo)
- **PR:** standalone; extends the existing gated Paradex order test.

## Request

The only live coverage is the Paradex order place/cancel test. The README calls
the live layer out as the missing one, and the deposit flow in particular has
never had an automated test; its first real run *was* the test. Extend the
opt-in, network-gated suite to the read-only paths of all three tools, under a
single gate and a `make e2e` target, so a person can run the real thing on
demand without touching the offline suite.

## Scope

**In scope**

- One umbrella gate: `MARKETS_E2E=1` enables every live test. `PARADEX_E2E=1`
  stays a working alias for the existing Paradex test.
- `make e2e` (root) runs the live suite per project; each package Makefile gets
  an `e2e` target that runs only that project's `-m e2e` tests with the gate set.
- Paradex read-only live tests: `system`, `markets`, `options list`, `account`,
  `deposit check`, `deposit plan` (no signing, no writes).
- ibp live test: fetch a small Binance kline window and slice it.
- rebalance-arb live test: fetch the NDX constituents and a daily price.
- Live tests skip cleanly when the gate is unset (so `make test` is unaffected)
  and, for Paradex, when no stored testnet credential exists.

**Out of scope / non-goals**

- Automating a funded deposit: signing needs a wallet and an L1 key, so the
  actual deposit stays a manual step (documented separately).
- Writes beyond the existing order place/cancel test.
- Running live tests in CI (they need the network, funds and credentials).
- Changing any production behaviour.

## Open questions

| Question | Resolution |
| --- | --- |
| One gate or many? | One umbrella `MARKETS_E2E=1`; `PARADEX_E2E` remains as an alias. |
| Which live paths? | Read-only for all three; the existing Paradex order write stays. |
| Credential-less machine? | Paradex live tests skip when the testnet credential is missing. |
| CI? | Never; `make test` keeps them skipped. `make e2e` is a person's command. |

## Acceptance criteria

Prefixes: `live-*`, `suite-1`.

Sources: `PRJ-e2e` a live integration layer exists; `PRJ-env` environment-specific
behaviour exercised; `X` elicited.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| live-1 | Given the gate is unset, when `make test` runs, then every live test is skipped and the offline suite is unchanged. | B5 | `make test` | pass |
| live-2 | Given `MARKETS_E2E=1`, when the Paradex read-only tests run, then `system`, `markets`, `options list` and `account` succeed against testnet. | PRJ-e2e | `test_paradex_live_readonly.py` | pass |
| live-3 | Given `MARKETS_E2E=1` and stored testnet credentials, when the deposit read-only tests run, then `deposit check` and `deposit plan` return a usable result (open or a named reason), without signing. | PRJ-e2e | `test_deposit_check_and_plan_are_readonly_live` | pass |
| live-4 | Given `MARKETS_E2E=1`, when the ibp live test runs, then a small Binance window is fetched and sliced into a non-empty session table. | PRJ-e2e | `test_ibp_fetches_and_slices_live` | pass |
| live-5 | Given `MARKETS_E2E=1`, when the rebalance live test runs, then the NDX constituents and a daily price are fetched. | PRJ-e2e | `test_rebalance_fetches_constituents_and_prices_live` | pass |
| live-6 | Given `make e2e`, when it runs, then it sets the gate and runs the `e2e` markers per project. | PRJ-e2e | `make -n e2e` + manual | pass |
| suite-1 | Given the change, when `make test` and `make coverage` run, then the whole offline suite passes and coverage still runs. | B5 | `make test`, `make coverage` | pass |

**Recorded as not applicable**

- *Secrets*: tests use the existing local store; nothing new is stored or printed.
- *Degraded paths*: separate; a live check cannot force them.
- *Idempotency*: read-only, except the pre-existing order write which cancels.

## Test plan

- `tests/paradex_cli/test_paradex_live.py`: `live-2`, `live-3`; reuses the
  stored testnet credential and skips if absent.
- `tests/paradex_cli/test_paradex_e2e.py`: gate updated to accept the umbrella
  env (its order write stays, `live-3`'s sibling).
- `tests/quant/ibp/test_ibp_live.py`: `live-4`.
- `tests/quant/rebalance_arb/test_rebalance_live.py`: `live-5`.
- `pytest.mark.e2e` on each; root and per-package `e2e` make targets.
- No new dependency.

## Risks and deferred work

- Live tests are subject to the services' availability and to testnet state
  (e.g. a bridge at its cap makes `deposit check` report blocked; still a valid
  result, asserted as such).
- Yahoo/Wikipedia/Binance can change shape; a failure is the point of the layer.
- The funded deposit remains manual; a runbook is a separate follow-up.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| live-1 | `make test` | pass: 8 live tests skipped, offline suite unchanged |
| live-2..5 | `make e2e` | pass: paradex 6 (order write + 5 read-only), rebalance 1, ibp 1 |
| live-6 | `make -n e2e`, `make e2e` | pass |
| suite-1 | `make test`, `make coverage` | pass |

## Build log

- Phase 1-2: scoped from the README's "live layer is missing" gap; one umbrella
  gate chosen over per-project gates.
- Build: `tests/e2e_gate.py` (shared gate), `test_paradex_live.py`,
  `test_ibp_live.py`, `test_rebalance_live.py`; the order test reuses the gate.
  Per-package `e2e` targets and a root `make e2e`; the marker text now names
  `MARKETS_E2E`.
- Live run: `make e2e` passed on all three (6 + 1 + 1). The deposit plan can
  legitimately come back BLOCKED (the testnet wallet holds ~0.049 ETH), so the
  test accepts open-or-named-reason; ibp uses a 7-day window because a shorter
  one leaves `build_daily_session_table` with no complete session.
