# Spec: Order modify, a size bound, and make wrappers

- **Slug:** order-modify-and-wrappers
- **Project:** paradex-cli
- **Date:** 2026-11-28
- **Status:** built and verified (280 tests on top of the merged fix and JS-test PRs, 94% coverage)
- **PR:** standalone; builds on the merged order lifecycle.

## Request

Three follow-ups to the order lifecycle that the first build deliberately left
out, now that it is in use:

1. `order modify` — replace an open limit order atomically. The first build
   deferred it because cancel-and-replace covers the need, but the SDK exposes
   `modify_order` and the guard/preview machinery already exists, so the cost is
   small. It is a **direct write with `--dry-run`** (decided), not a second
   plan/place pair: `--dry-run` validates and prints the resulting order,
   otherwise it submits.
2. A local `max_order_size` check, so an obviously oversized order is rejected
   before it reaches the API.
3. `make` wrappers for the order commands, so the CLI cheatsheet covers them like
   every other command.

## Scope

**In scope**

- `order modify ORDER_ID --market M --side buy|sell --size N [--price P|mark]
  [--client-id ID] [--reduce-only] [--type limit] [--dry-run] [--allow-mainnet]`.
- It shares `_build_order_context` with `place`, so the same validation, client
  id handling, key-kind report and preview apply.
- `max_order_size` enforced in `validate_size`, naming the bound.
- `make` targets: `order-plan`, `order-place`, `order-show`, `order-cancel`,
  `order-cancel-all`, `order-modify`, each echoing its command and passing
  `ALLOW_MAINNET=1` through where relevant.
- README and `make help-commands` updated.

**Out of scope / non-goals**

- A local `min_notional` check. The API defines it as `size*mark` for futures and
  `size*spot` for options, not `size*limit_price`; guessing the wrong price would
  reject valid resting orders (or accept invalid ones). The API rejection is
  already surfaced verbatim. Deferred with this reason.
- Market orders, stop/TP/SL, MMP, notional sizing — still deferred.
- Margin-aware preview; the free-collateral figure stays a report.
- Changing `place`/`cancel` behaviour.

## Open questions

| Question | Resolution |
| --- | --- |
| Modify shape? | Direct write plus `--dry-run` (decided by the user). |
| Does modify need market/side? | Yes: the SDK modifies a whole `Order`, so the replacement's market and side are explicit rather than inferred from a fetch. |
| Local notional check? | No — see the non-goal above. Only the size bound, which is price-independent. |
| Are wrappers worth testing? | Yes: `make -n` is executed and asserted, so the wrapper text is a tested artifact, not just prose. |

## Acceptance criteria

Prefixes: `mod-*` modify, `chk-*` the size bound, `mk-*` wrappers, `doc-1`,
`suite-1`.

Sources: `B3`/`B4`/`B6` baseline; `PRJ-degraded` errors surfaced; `PRJ-env` the
guard; `PRJ-exec` wrappers executed; `X` elicited.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| mod-1 | Given valid arguments and `--dry-run`, when `order modify` runs, then it prints the resulting order and `modify_order` is never called. | B6, X | `test_modify_dry_run_never_submits` | pass |
| mod-2 | Given valid arguments, when `order modify` runs, then `modify_order` is called once with the given id and a LIMIT/GTC order built from the arguments. | B6 | `test_modify_submits_once_with_the_order_id` | pass |
| mod-3 | Given a bad size, when `place` and `modify` both run, then they reject with the same message. | B4, X | `test_place_and_modify_validate_identically` | pass |
| mod-4 | Given mainnet without `--allow-mainnet`, when `modify` runs, then the guard refuses it and nothing is sent. | PRJ-env | `test_modify_is_guarded_on_mainnet` | pass |
| mod-5 | Given the API rejects the modification, when it runs, then the error is surfaced verbatim with a non-zero exit. | B3, PRJ-degraded | `test_modify_surfaces_api_errors` | pass |
| mod-6 | Given `--client-id` or no id, when the order is built, then the id is honoured or generated, as with `place`. | B6 | `test_modify_carries_a_client_id` | pass |
| chk-1 | Given a size above `max_order_size`, when validated, then it is rejected naming the bound. | B3 | `test_size_above_the_market_maximum_is_rejected` | pass |
| chk-2 | Given a size at or below the maximum, when validated, then it is accepted. | B4 | `test_size_at_the_maximum_is_accepted` | pass |
| mk-1 | Given `make -n order-plan MARKET=... SIDE=... SIZE=...`, when it runs, then it prints an `order plan` invocation with the arguments. | PRJ-exec | `test_make_order_plan_echoes_the_command` | pass |
| mk-2 | Given `make -n order-place ... ALLOW_MAINNET=1`, when it runs, then the printed command carries `--allow-mainnet`; without it, it does not. | PRJ-exec, PRJ-env | `test_make_order_place_passes_allow_mainnet` | pass |
| doc-1 | Given the README, when read, then `order modify` and the order `make` targets are documented. | X | `test_readme_documents_modify_and_wrappers` | pass |
| suite-1 | Given the change, when `make test` runs, then the whole suite passes and `make coverage` still runs. | B5 | `make test`, `make coverage` | pass |

**Recorded as not applicable**

- *Secrets*: no storage change; the key-kind report is reused.
- *Idempotency*: the client id is the retry handle, as for `place`.
- *Data correctness*: size is in the market's units; the max bound is in the
  same units.

## Test plan

- `test_paradex_orders.py`: `chk-1`, `chk-2`.
- `test_paradex_cli.py`: `mod-1..6` with the existing order fakes (extend
  `FakeApi` with `modify_order`).
- A small `test_commands_mk.py` (or additions to an existing module) that runs
  `make -f commands.mk -n <target>` via `subprocess` and asserts the echo.
- Offline; no new dependencies.

## Risks and deferred work

- `order modify` replaces the whole order; a user expecting a partial patch must
  pass the full replacement. Documented.
- The max-size check uses the market's `max_order_size` only; other limits
  (position, price bands) still come from the API.
- `min_notional` stays a server-side check by decision.
- Wrapper tests depend on `make` being installed; it already is for this repo.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| mod-1..6, chk-1..2, mk-1..2, doc-1 | `make test` | pass |
| suite-1 | `make test`, `make coverage` | pass — 280 passed, 1 skipped; 94% total |

## Build log

- Phase 1-2: scoped from the deferred list; `order modify` shape decided as a
  direct write with `--dry-run`; `min_notional` explicitly dropped to avoid a
  wrong local calculation.
- Build: the size bound (`chk-1..2`) first, then `order modify` sharing
  `_build_order_context` (`mod-1..6`), then the make wrappers tested through
  `make -n` (`mk-1..2` plus a help assertion), then the docs.
- Live: `order modify --dry-run` on testnet printed the replacement order with
  the snapped mark, notional, client id and key-kind warning, and submitted
  nothing.
- `FakeApi` gained `modify_order`; the command itself reuses the guard, so
  mainnet needs `--allow-mainnet` exactly like `place`.
- Rebased onto `develop` after #15 and #16 merged; the only conflict was the tail
  of `test_paradex_cli.py`, where both PRs appended test sections. Both were
  kept, with the section separator restored; the suite is 280 passed.
