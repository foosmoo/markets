# Spec: Order lifecycle — the first write capability

- **Slug:** order-lifecycle
- **Project:** paradex-cli
- **Date:** 2026-11-25
- **Status:** draft (awaiting approval)

## Request

Give the CLI the ability to place, inspect and cancel orders — its first write
capability after three phases of read-only work plus a deposit planner. Orders are
limit-only, because every testnet option has an empty book and a market order would
have nothing to hit. Nothing is sent without an explicit `--confirm` after a
preview, and writes refuse to run against mainnet unless `--allow-mainnet` is
passed. As part of the same guard, `mainnet` becomes an accepted synonym for
`prod` wherever `--env` is taken.

## Scope

**In scope**

- New pure module `paradex_orders.py`: building an SDK `Order` from CLI arguments,
  validating size/price against market metadata, and computing the preview.
- New `order` command group: `place`, `show`, `cancel`, `cancel-all`.
- A preview-then-`--confirm` gate on `place`; the preview reports market, side,
  size, price, notional and the account's free collateral.
- A mainnet write guard: write commands refuse `prod`/`mainnet` unless
  `--allow-mainnet` is given.
- `mainnet` accepted as an alias of `prod` for `--env` and `PARADEX_ENV`.
- A `client_id` on every submit: generated when absent, printable, overridable.
- `--reduce-only` passed through to the order.
- An opt-in, network-gated end-to-end test that places and cancels a real resting
  order on testnet.
- README and `--help` updates for the new surface and the guard.

**Out of scope / non-goals**

- Market orders (rejected with an explanatory message), stop/TP/SL orders, algo
  orders, MMP, RIFQ.
- `order modify` — deferred; cancel-and-replace covers the need for now.
- Transfers, withdrawals, sub-accounts, isolated market accounts (Phase 3).
- Any change to existing read commands or their output shapes.
- Any change to the deposit / L1 code.
- Notional-based sizing (`--size` is in the market's own size units only).
- New credential storage of any kind.

## Open questions

| Question | Resolution |
| --- | --- |
| Order types? | Limit only; `--type market` rejected with a message explaining the empty book. |
| Send gate? | Preview by default, send only with `--confirm`. |
| Live e2e test? | Yes — opt-in, network-gated, places then cancels a real testnet order. |
| Prod guard? | Refuse writes on `prod`/`mainnet` unless `--allow-mainnet`. Testnet needs no flag. |
| `prod` vs `mainnet`? | Synonyms; `prod` stays the canonical store key, `mainnet` normalises to it. |
| Naming vs the existing `orders` command? | `orders` keeps listing orders, unchanged. The new group is `order place/show/cancel/cancel-all`. |
| `order modify`? | Deferred to keep this build small; noted in Risks. |
| List twice? | No `order list`; the existing `orders` already lists and is not duplicated. |

## Acceptance criteria

Prefixes: `env-*` environment alias and guard, `ord-*` pure order logic,
`cli-*` command surface, `e2e-*` the gated live test, `doc-1` documentation,
`suite-1` whole-suite.

Sources: `B1`-`B8` TDD baseline; `PRJ-*` mandatory from `AGENTS.md`
(`PRJ-e2e` integration e2e, `PRJ-degraded` failure paths, `PRJ-env`
environment-specific behaviour, `PRJ-exec` real logic executed, `PRJ-secrets`
no new plaintext secrets); `X` elicited from the user.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| env-1 | Given `--env mainnet`, when the context is built, then the environment is the canonical `prod` and the credential file is read for `prod`. | B6, X | `test_mainnet_is_an_alias_for_prod` | pending |
| env-2 | Given `PARADEX_ENV=mainnet` and no `--env`, when the default environment is resolved, then it is `prod`. | B6, X | `test_env_default_normalises_mainnet` | pending |
| env-3 | Given a write command on `prod` or `mainnet` without `--allow-mainnet`, when it runs, then it fails with an error naming the flag and the API client is never constructed. | PRJ-env, X | `test_writes_refuse_mainnet_without_the_flag` | pending |
| env-4 | Given the same command with `--allow-mainnet`, when it runs, then the guard does not block it. | X | `test_allow_mainnet_permits_the_write` | pending |
| env-5 | Given `--env testnet`, when a write command runs, then the guard does not block it and the client targets testnet. | PRJ-env, X | `test_testnet_writes_need_no_flag` | pending |
| ord-1 | Given market, side, size and price, when the order is built, then it is a `LIMIT` order with `GTC`, the given side, and the price as a `Decimal`. | B4 | `test_build_order_is_a_limit_gtc_order` | pending |
| ord-2 | Given `--type market`, when the order is built, then it is rejected with a message explaining that only limit orders are supported. | X | `test_market_orders_are_rejected_with_a_reason` | pending |
| ord-3 | Given a size that is not a multiple of the market's `order_size_increment`, when validated, then it is rejected naming the increment. | B3 | `test_size_must_be_a_multiple_of_the_increment` | pending |
| ord-4 | Given a price that is not a multiple of `price_tick_size`, when validated, then it is rejected naming the tick. | B3 | `test_price_must_be_a_multiple_of_the_tick` | pending |
| ord-5 | Given `--price mark`, when the order is built, then the price is the market's mark and the preview says the price came from the mark. | B4, X | `test_price_mark_uses_the_mark` | pending |
| ord-6 | Given no `--price` on a limit order, when validated, then it is rejected; no default price is invented. | X | `test_limit_requires_a_price` | pending |
| ord-7 | Given no `--client-id`, when the order is built, then a client id is generated and returned; given one, then it is used unchanged. | X | `test_client_id_is_generated_or_honoured` | pending |
| ord-8 | Given `--reduce-only`, when the order is built, then the SDK order carries it. | B4 | `test_reduce_only_reaches_the_order` | pending |
| ord-9 | Given a size and price, when the preview is computed, then the notional is size × price as a `Decimal` string, and the preview includes free collateral from the account summary. | B4 | `test_preview_reports_notional_and_collateral` | pending |
| cli-1 | Given `order place` without `--confirm`, when it runs, then it prints the preview and `submit_order` is never called. | B6, X | `test_place_without_confirm_does_not_submit` | pending |
| cli-2 | Given `order place --confirm`, when it runs, then exactly one order is submitted and the order id, status and client id are reported. | B6 | `test_place_with_confirm_submits_once` | pending |
| cli-3 | Given the API rejects the order, when `place --confirm` runs, then the API error is surfaced verbatim and the exit code is non-zero. | B3, PRJ-degraded | `test_place_surfaces_api_errors` | pending |
| cli-4 | Given an unknown market, when `place` runs, then it is rejected before any submit. | B3 | `test_place_rejects_an_unknown_market` | pending |
| cli-5 | Given an order id, when `order show` runs, then the rendered output includes market, side, size, price and status; with `--json` the raw payload is emitted. | B6 | `test_show_renders_an_order_and_json_is_raw` | pending |
| cli-6 | Given an order id, when `order cancel` runs, then one cancel is submitted; given the API fails, then the error is surfaced and the exit code is non-zero. | B3, B6, PRJ-degraded | `test_cancel_submits_and_surfaces_errors` | pending |
| cli-7 | Given `order cancel-all --market SYM`, when it runs, then the batch cancel is submitted scoped to that market. | B6 | `test_cancel_all_is_scoped_to_the_market` | pending |
| cli-8 | Given a `place --confirm` run, when `--json` is passed, then both preview and submit result are machine-readable. | B6 | `test_place_json_is_machine_readable` | pending |
| e2e-1 | Given the e2e opt-in is set and a testnet credential, when the test runs, then it places a limit order far from the mark, finds it via the API, cancels it, and asserts it is gone. | PRJ-e2e, X | `test_place_then_cancel_on_testnet` | pending |
| e2e-2 | Given the opt-in is unset, when `make test` runs, then the e2e tests are skipped. | PRJ-e2e | `make test` (no e2e in output) | pending |
| doc-1 | Given the README, when read, then the `order` commands, the `--confirm` gate and the `--allow-mainnet` guard are documented. | X | `test_readme_documents_the_order_commands` | pending |
| suite-1 | Given the change, when `make test` runs, then the whole suite passes with the e2e tests skipped, and `make coverage` still runs. | B5 | `make test`, `make coverage` | pending |

**Recorded as not applicable**

- *Performance and limits*: one order per invocation; no latency budget. The API's
  own rate limits surface as `cli-3`/`cli-6` errors.
- *Secrets*: no new storage is added, so `PRJ-secrets` is satisfied by omission;
  the existing store and its documented remediation are untouched.
- *Idempotency*: covered by `ord-7` (client id), which is how a retry is made safe.
- *Data correctness (units/timezone)*: option size is in contracts and premium in
  USDC; `ord-3`/`ord-4` cover the increments, and no timestamps are parsed.

## Test plan

- New `paradex_orders.py` with `test_paradex_orders.py` — `ord-1` to `ord-9`, pure,
  no network.
- `test_paradex_cli.py` extended — `env-1` to `env-5`, `cli-1` to `cli-8`, `doc-1`,
  using the existing `FakeApi`/`FakeClient` fakes.
- New `test_paradex_e2e.py` — `e2e-1`, marked `e2e` and skipped unless
  `PARADEX_E2E=1`; `pytest.ini` registers the marker. `make test` stays offline.
- Env alias tests live with the credentials/CLI tests since normalisation happens
  at the CLI boundary.

## Risks and deferred work

- **No book on testnet**, so nothing fills; the e2e asserts place-and-cancel, not
  execution. Fill behaviour is unverified and cannot be verified here.
- `order modify`, market orders, stop/TP/SL and MMP are deferred; each would go
  back through Phase 1.
- The preview's collateral figure is a report, not a margin calculation; it may
  show headroom where the API would still reject (surfaced by `cli-3`).
- `mainnet` as an alias is new behaviour in the credential path; the canonical
  store key stays `prod`, so existing files keep working, but a `mainnet` entry
  written by an older version is not expected and not migrated.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| env-1..5, ord-1..9, cli-1..8, doc-1 | `make test` | pending |
| e2e-1, e2e-2 | `PARADEX_E2E=1 make test -k e2e`; `make test` without it | pending |
| suite-1 | `make test`, `make coverage` | pending |

## Build log

- Phase 1-2: scope framed and 24 criteria drafted for approval; `mainnet`/`prod`
  synonym added to scope at the user's request rather than folded in silently.
