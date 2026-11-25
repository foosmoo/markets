# Spec: Order lifecycle — the first write capability

- **Slug:** order-lifecycle
- **Project:** paradex-cli
- **Date:** 2026-11-25
- **Status:** built and verified (252 tests + 1 opt-in live e2e, 94% coverage)
- **PR:** 2 of 2; depends on `mainnet-naming-and-write-guard` for the environment
  naming and the write guard.

## Request

Give the CLI the ability to place, inspect and cancel orders — its first write
capability after three phases of read-only work plus a deposit planner. Orders are
limit-only, because every testnet option has an empty book and a market order would
have nothing to hit. Following the deposit tool's shape rather than a flag,
`order plan` prints a preview and sends nothing while `order place` validates
identically and submits. Order commands also report the kind of key they are
signing with, since using an account's main key for trading is a risk worth naming.

## Scope

**In scope**

- New pure module `paradex_orders.py`: building an SDK `Order` from CLI arguments,
  validating size and price against market metadata, and computing the preview.
- New `order` command group: `plan`, `place`, `show`, `cancel`, `cancel-all`.
- `order plan` / `order place` sharing one validation and preview path, so a
  preview cannot disagree with what is submitted.
- A `client_id` on every submit: generated when absent, printed, overridable for
  retries.
- `--reduce-only` passed through to the order.
- Reporting the signing key kind (main signer vs subkey), warning once when the
  stored key is the account's main signer.
- An opt-in, network-gated end-to-end test that places and cancels a real resting
  order on testnet.
- README and `--help` updates.

**Out of scope / non-goals**

- Market orders (rejected with an explanatory message), stop/TP/SL, algo orders,
  MMP, RFIQ.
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
| Send gate? | `order plan` previews, `order place` submits — matching the deposit tool's two-command split rather than a `--confirm` flag. |
| Live e2e test? | Yes — opt-in, network-gated, places then cancels a real testnet order. |
| Prod guard? | Supplied by PR 1; `order place` is refused on mainnet without `--allow-mainnet`. |
| Signing key? | The stored key is reported; a warning when it is the account's main signer. It does not block, and no key material is printed. |
| Naming vs the existing `orders` command? | `orders` keeps listing orders, unchanged. The new group is `order plan/place/show/cancel/cancel-all`. |
| `order modify`? | Deferred to keep this build small; noted in Risks. |
| Client id across plan and place? | Both accept `--client-id`; when absent each generates and prints one, so a user wanting a fixed identity for a retry can copy it from the plan into the place. |

## Acceptance criteria

Prefixes: `ord-*` pure order logic, `cli-*` command surface, `key-*` signing key,
`doc-1`, `suite-1`.

Sources: `B1`-`B8` TDD baseline; `PRJ-*` mandatory from `AGENTS.md`
(`PRJ-e2e` integration e2e, `PRJ-degraded` failure paths, `PRJ-env`
environment-specific behaviour, `PRJ-exec` real logic executed, `PRJ-secrets` no
new plaintext secrets); `X` elicited from the user.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| ord-1 | Given market, side, size and price, when the order is built, then it is a `LIMIT` order with `GTC`, the given side, and the price as a `Decimal`. | B4 | `test_build_order_is_a_limit_gtc_order` | pass |
| ord-2 | Given `--type market`, when the order is built, then it is rejected with a message explaining that only limit orders are supported. | X | `test_market_orders_are_rejected_with_a_reason` | pass |
| ord-3 | Given a size that is not a multiple of the market's `order_size_increment`, when validated, then it is rejected naming the increment. | B3 | `test_size_must_be_a_multiple_of_the_increment` | pass |
| ord-4 | Given a price that is not a multiple of `price_tick_size`, when validated, then it is rejected naming the tick. | B3 | `test_price_must_be_a_multiple_of_the_tick` | pass |
| ord-5 | Given `--price mark`, when the order is built, then the price is the market's mark and the preview says the price came from the mark. | B4, X | `test_price_mark_uses_the_mark` | pass |
| ord-6 | Given no `--price` on a limit order, when validated, then it is rejected; no default price is invented. | X | `test_limit_requires_a_price` | pass |
| ord-7 | Given no `--client-id`, when the order is built, then a client id is generated and returned; given one, then it is used unchanged. | X | `test_client_id_is_generated_or_honoured` | pass |
| ord-8 | Given `--reduce-only`, when the order is built, then the SDK order carries it. | B4 | `test_reduce_only_reaches_the_order` | pass |
| ord-9 | Given a size and price, when the preview is computed, then notional is size × price as a `Decimal` string and the preview includes the account's free collateral. | B4 | `test_preview_reports_notional_and_collateral` | pass |
| cli-1 | Given `order plan`, when it runs, then it prints the preview and `submit_order` is never called. | B6, X | `test_plan_never_submits` | pass |
| cli-2 | Given `order place` with those arguments, when it runs, then exactly one order is submitted and the order id, status and client id are reported. | B6 | `test_place_submits_once_and_reports_the_result` | pass |
| cli-3 | Given invalid arguments, when `plan` and `place` both run, then they reject with the same message, so a preview cannot disagree with the submit. | B4, X | `test_plan_and_place_validate_identically` | pass |
| cli-4 | Given the API rejects the order, when `place` runs, then the API error is surfaced verbatim and the exit code is non-zero. | B3, PRJ-degraded | `test_place_surfaces_api_errors` | pass |
| cli-5 | Given an unknown market, when `place` runs, then it is rejected before any submit. | B3 | `test_place_rejects_an_unknown_market` | pass |
| cli-6 | Given an order id, when `order show` runs, then the rendered output includes market, side, size, price and status; with `--json` the raw payload is emitted. | B6 | `test_show_renders_an_order_and_json_is_raw` | pass |
| cli-7 | Given an order id, when `order cancel` runs, then one cancel is submitted; given the API fails, then the error is surfaced and the exit code is non-zero. | B3, B6, PRJ-degraded | `test_cancel_submits_and_surfaces_errors` | pass |
| cli-8 | Given `order cancel-all --market SYM`, when it runs, then the batch cancel is submitted scoped to that market. | B6 | `test_cancel_all_is_scoped_to_the_market` | pass |
| cli-9 | Given a `plan` or `place` run, when `--json` is passed, then the preview and the submit result are machine-readable. | B6 | `test_plan_and_place_json_are_machine_readable` | pass |
| cli-10 | Given `order place` on mainnet without `--allow-mainnet`, when it runs, then PR 1's guard refuses it and nothing is submitted. | PRJ-env, X | `test_place_is_guarded_on_mainnet` | pass |
| e2e-1 | Given the opt-in and the stored testnet credentials, when the live test runs, then a real limit buy far below the mark is placed, found by id and client id, cancelled, and confirmed absent from the open orders. | PRJ-e2e | `test_place_and_cancel_a_resting_order_on_testnet` | pass (live) |
| e2e-2 | Given no opt-in, when `make test` runs, then the live test is skipped and the rest of the suite is unaffected. | PRJ-e2e | `pytest -k e2e` without `PARADEX_E2E=1` | pass (1 skipped) |
| key-1 | Given the stored key resolves to the account on `/onboarding`, when an order command runs, then it warns once that the key is the account's main signer and can withdraw, and continues. | X | `test_main_key_warning_is_reported_and_does_not_block` | pass |
| key-2 | Given the key does not resolve to the account, when an order command runs, then there is no warning and `--json` reports the key kind. | X | `test_subkey_reports_no_warning` | pass |
| doc-1 | Given the README, when read, then the `order` commands, the plan/place split and the key warning are documented. | X | `test_readme_documents_the_order_commands` | pass |
| suite-1 | Given the change, when `make test` runs, then the whole suite passes with the e2e tests skipped, and `make coverage` still runs. | B5 | `make test`, `make coverage` | pass |

**Recorded as not applicable**

- *Performance and limits*: one order per invocation; no latency budget. API rate
  limits surface through `cli-4`/`cli-7`.
- *Secrets*: no new storage; the key-kind detection reads no key material beyond
  deriving a public key locally and never prints it (`PRJ-secrets` met).
- *Idempotency*: covered by `ord-7` — the client id is how a retry is made safe.
- *Data correctness (units/timezone)*: size is in contracts and premium in USDC;
  `ord-3`/`ord-4` cover the increments; no timestamps are parsed.

## Test plan

- New `paradex_orders.py` with `test_paradex_orders.py` — `ord-1` to `ord-9`, pure,
  no network.
- `test_paradex_cli.py` extended — `cli-1` to `cli-10`, `key-1`, `key-2`, `doc-1`,
  using the existing `FakeApi`/`FakeClient` fakes.
- New `test_paradex_e2e.py` — marked `e2e`, skipped unless `PARADEX_E2E=1`;
  `pytest.ini` registers the marker so `make test` stays offline.
- Key-kind detection is faked at the onboarding response, so no network is needed.

## Risks and deferred work

- **No book on testnet**, so nothing fills; the e2e asserts place-and-cancel, not
  execution. Fill behaviour is unverified and cannot be verified here.
- **The preview's collateral figure is a report, not a margin calculation**; the API
  may still reject, which `cli-4` surfaces.
- **The main-key warning is informational.** It names the risk; it does not push
  anyone toward a subkey, because subkey creation is UI-side today.
- `order modify`, market orders, stop/TP/SL, MMP and notional sizing are deferred;
  each returns to Phase 1 if wanted.
- PR 2 cannot merge before PR 1, since `cli-10` and the env alias come from there.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| ord-1..9, cli-1..10, key-1..2, doc-1 | `make test` | pass — 252 passed |
| e2e-1 | `PARADEX_E2E=1 pytest -k e2e` | pass — a real testnet order was placed, found, cancelled and confirmed gone |
| e2e-2 | `make test` without the opt-in | pass — 1 skipped; 251 passed |
| suite-1 | `make test`, `make coverage` | pass — 252 passed, 1 skipped; 94% total |

## Build log

- Phase 1-2: split from the alias/guard work into PR 2; send gate changed from
  `--confirm` to the deposit tool's `plan`/`place` split; signing-key reporting
  added at the user's request.
- Build: `paradex_orders.py` and its tests first (`ord-1..9`), then the CLI
  surface sharing one `_build_order_context` for `plan` and `place`
  (`cli-1..10`), then `key_kind` and its two criteria, then the opt-in live e2e
  and the README, `make test` after each slice.
- Live e2e run against testnet on 2026-11-25: passed. The account is the testnet
  one funded earlier; both order placement and cancellation were accepted.
- `pytest.ini` registers the `e2e` marker so `make test` stays offline and does
  not warn about an unknown mark.
