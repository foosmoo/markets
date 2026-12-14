# Spec: Execute the signing page's JavaScript in tests

- **Slug:** signing-page-js-test
- **Project:** paradex-cli
- **Date:** 2026-11-28
- **Status:** built and verified (259 tests, 94% coverage)
- **PR:** standalone test-only change.

## Request

The signing page's JavaScript is executed by no test. It is guarded by a
quote-balance invariant and by string assertions, and two real bugs there — a
syntax error that left the page dead, and Send staying clickable with a
mismatched account — were caught by eye. `AGENTS.md` requires executable logic to
be executed in tests. Run the real script against a DOM and wallet stub, drive
the logic, and assert what a user would see.

## Scope

**In scope**

- A hermetic test that extracts the `<script>` from a rendered page and runs it
  under `quickjs` with stubs for `document`, `window`, `fetch`, `setTimeout` and
  `window.ethereum`.
- Drive the synchronous decisions (`applyAccount`, `refreshSend`) and the async
  run (`refresh`, `send`) by draining the promise queue.
- Assert the transaction built per step, the `/result` post, the no-wallet state,
  and the mismatch/wrong-chain states.
- `quickjs` as a pinned test dependency.

**Out of scope / non-goals**

- A browser or an in-app visual test; this is the logic layer only.
- Testing the HTML/CSS layout or the server (`test_paradex_page.py` covers it).
- Changing the page's behaviour. If a test finds a bug, that is a separate fix.
- Replacing the existing string assertions; they stay as cheap guards.

## Open questions

| Question | Resolution |
| --- | --- |
| Which engine? | `quickjs`, chosen over `py-mini-racer` (old release, uncertain microtask driving) and `js2py` (ES5 only; the page uses async/await). Builds from source; the project already has compiled deps. |
| Driver for async? | QuickJS exposes `execute_pending_job`; drain until settled. |
| Timers? | `setTimeout` is stubbed and never auto-run; the receipt stub resolves immediately, so `waitReceipt` does not need the real timer. |
| Does running the page risk a network call? | No — `fetch` and the provider are stubs. |

## Acceptance criteria

Prefixes: `js-*`, `suite-1`.

Sources: `PRJ-exec` executable logic must be executed; `B5` suite stays green;
`X` elicited by the observed bugs.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| js-1 | Given a rendered page, when its script is evaluated, then it parses and runs and exposes `applyAccount` and `send`. | PRJ-exec | `test_page_script_evaluates` | pass |
| js-2 | Given the planned wallet on the right chain, when the ack is ticked, then Send is enabled exactly then, not before. | B5 | `test_matching_account_enables_send_only_after_ack` | pass |
| js-3 | Given a different connected account, when the ack is ticked, then Send stays disabled and the mismatch is named. | PRJ-exec, X | `test_mismatched_account_keeps_send_disabled` | pass |
| js-4 | Given the wrong chain, when the page settles, then it offers the switch and keeps Send disabled. | B5, X | `test_wrong_chain_offers_switch_and_disables_send` | pass |
| js-5 | Given a valid plan, when Send runs, then one transaction is built per step with gas and EIP-1559 fields, and the hashes are posted to `/result`. | PRJ-exec | `test_send_builds_one_transaction_per_step_and_reports_the_hashes` | pass |
| js-6 | Given no injected wallet, when the page loads, then Connect is disabled and the page says so. | B5 | `test_no_wallet_disables_connect_and_says_so` | pass |
| js-7 | Given either historic bug reintroduced (Send enabled on a mismatch, or a syntax error), when the suite runs, then the relevant tests fail. | PRJ-exec | mutation check (manual evidence) | pass |
| suite-1 | Given the change, when `make test` runs, then the whole suite passes, offline, and `make coverage` still runs. | B5 | `make test`, `make coverage` | pass |

**Recorded as not applicable**

- *Network*: stubbed; the live deposit path is covered by the deposit e2e gap,
  not here.
- *Secrets*: nothing stored or printed.
- *Environment-specific*: the page is chain-driven, and both mainnet and testnet
  chains are exercised.

## Test plan

- New `test_paradex_page_js.py`; `quickjs` added to `requirements.txt`.
- Mutation evidence: temporarily set `accountOk` true at the top of
  `applyAccount` (the historic mismatch bug) and separately break the script's
  syntax; confirm the expected tests fail; restore.
- Offline; no other dependencies.

## Risks and deferred work

- `quickjs` builds from source, so `make install` needs a C toolchain.
- The harness mirrors the parts of the DOM/provider the page uses; a new API call
  in the page would need a stub addition (and would fail loudly, not silently).
- The engine runs the logic but not browser-specific quirks (extension
  behaviour, injected-provider timing); that remains a manual check.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| js-1..6 | `make test` | pass — 259 passed |
| js-7 | mutation runs (mismatch, syntax) | pass — mismatch mutation failed js-3 and js-4; syntax mutation failed all six; restored |
| suite-1 | `make test`, `make coverage` | pass — 259 passed, 1 skipped; 94% total; `paradex_page` 100% |

## Build log

- Phase 1-2: approach chosen after confirming no Node/JS engine was installed and
  that `quickjs` runs the page's async logic via `execute_pending_job`.
