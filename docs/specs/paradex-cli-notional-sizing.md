# Spec: Paradex USD Notional Order Sizing and BBO Preview Context

- **Slug:** paradex-cli-notional-sizing
- **Project:** paradex-cli (Track 4; builds on PR #58 order execution and management)
- **Date:** 2026-12-14
- **Status:** done

## Request

`paradex-cli` currently requires callers to compute contract quantities manually (`--size`) and shows no live **Best Bid and Offer** (`BBO`, the highest resting buy price and lowest resting sell price on the order book) context during order planning or placement. Add USD `--notional` sizing across `order plan`, `order place`, and `order modify` (and `NOTIONAL=N` in `src/paradex_cli/Makefile`) for linear `PERP` and `SPOT` markets, flooring `notional / price` down to `order_size_increment` so effective **notional value** (`size * price` in USD) never exceeds the target dollar budget. Enrich order previews with non-blocking `BBO` spread context (`bid`, `ask`, `spread`, `spread_bps`), explicit degraded reporting (`ok`, `empty`, or `unavailable`), and a non-blocking warning when a `POST_ONLY` limit price crosses the fetched `BBO`, verified offline and on live Paradex testnet under `MARKETS_E2E=1`.

## Scope

**In scope**

- `src/paradex_cli/orders.py`:
  - Add `asset_kind: str = "PERP"` to `MarketSpec` (populated from `/v1/markets` in `find_market`, defaulting to `"PERP"` when omitted in synthetic unit fixtures) and `LINEAR_ASSET_KINDS = ("PERP", "SPOT")`.
  - Add pure `size_from_notional(spec: MarketSpec, notional: Any, price: Decimal) -> tuple[Decimal, Decimal]`:
    - Reject non-linear markets (`OPTION`, where limit price is option premium rather than underlying exposure) with a clear `ValueError` telling the caller to pass `--size` in contracts.
    - Reject non-numeric or non-positive `--notional` inputs.
    - Floor `notional / price` (`ROUND_DOWN`) to `spec.size_increment` when `size_increment` is present so `effective_size * price <= target_notional`.
    - Reject targets below `1` size increment (`snapped <= 0`) with a `ValueError` naming `spec.size_increment` and the minimum USD amount at `price`.
    - Run `validate_size(spec, snapped)` so `max_order_size` and increment checks apply identically to `--size` and `--notional`.
  - Extend `OrderRequest` with `size: str | None = None` and `notional: str | None = None` (mutually exclusive; exactly one required on `prepare`).
  - Extend `PreparedOrder` and `preview` with `size_source` (`"given"` or `"notional"`) and `requested_notional` (`Decimal | None`, serialized as string or `None` in `--json`).
  - Extend `merge_modify_fields` with `notional: str | None = None`: reject passing both `--size` and `--notional`, allow resizing an open order via `--notional` (clearing inherited `size` so `prepare` computes the new snapped size at the inherited or updated limit price), and require at least `--price` or `--size` (or `--notional`).
  - Add pure `evaluate_bbo(raw_bbo: dict[str, Any] | None, *, side: str, price: Decimal, instruction: str, error: str | None = None) -> dict[str, Any]` returning:
    - `bbo_status`: `"ok"` (both `bid > 0` and `ask > 0`), `"empty"` (missing or zero quote on one or both sides, as on empty testnet books), or `"unavailable"` (fetch raised an error, recorded in `bbo_error` with no substitute data).
    - `bbo`: dictionary with `bid`, `ask`, `bid_size`, `ask_size`, `spread` (`ask - bid`), and `spread_bps` (spread divided by midpoint in basis points, rounded to `0.01`) when available, or `None` when unavailable.
    - `post_only_crosses` (`bool`) and `bbo_warning` (`str | None`) when `instruction == "POST_ONLY"` and `buy` `price >= ask` (with `ask > 0`) or `sell` `price <= bid` (with `bid > 0`).
- `src/paradex_cli/cmd_orders.py` and `src/paradex_cli/Makefile`:
  - Update `_add_order_arguments` so `--size` is optional at the `argparse` layer and `--notional` is accepted across `order plan`, `order place`, and `order modify` (enforcing mutual exclusion cleanly through `orders.prepare` and `orders.merge_modify_fields`).
  - Fetch `api.fetch_bbo(request.market)` best-effort inside `_prepare_request_with_api`, passing either the payload or the exception message into `orders.evaluate_bbo` so an empty book or `/v1/bbo` error never blocks an order with an explicit `--price` and never invents quote data.
  - Render `size` (noting `(from notional <N>)` when `size_source == "notional"`), `bbo` (`<bid> / <ask>  (spread <usd>, <bps> bps)` when `ok`, partial/empty status when `empty`, or `unavailable (<reason>)` when `unavailable`), and any `POST_ONLY` crossing warning in human output and `--json`.
  - Update `src/paradex_cli/Makefile` targets `order-plan`, `order-place`, and `order-modify` (plus `help`) to accept `NOTIONAL=N`.
- Tests and Documentation:
  - Unit tests in `tests/paradex_cli/test_paradex_orders.py` for `size_from_notional`, `OPTION` rejection, sub-increment floor rejection, `max_order_size` enforcement, `merge_modify_fields` with `notional`, and `evaluate_bbo`.
  - CLI, wire-contract (`httpx.MockTransport`), `POST_ONLY` crossing warning, and degraded-BBO tests in `tests/paradex_cli/test_notional_sizing.py` (plus `Makefile` wrapper tests in `tests/paradex_cli/test_make_targets.py`).
  - Opt-in live testnet E2E test (`@LIVE`, `MARKETS_E2E=1`) in `tests/paradex_cli/test_paradex_e2e.py` exercising `order plan --notional`, resting `order place --notional`, `order modify --notional`, and live `bbo_status` handling, plus `order cancel` cleanup in `finally:`.
  - Quasi-STE updates to `README.md` and `docs/runbooks/paradex-e2e.md` with zero em-dashes.

**Out of scope / non-goals**

- `--notional` sizing on `OPTION` markets (explicitly rejected; callers use `--size` in contracts).
- Blocking order submission locally on `POST_ONLY` crossing or `min_notional` checks (Paradex enforces both server-side against live matching-engine and mark state).
- Market orders, stop or take-profit trigger orders, TWAP orders, MMP, or batch order endpoints.
- Coupling `paradex_cli` to `quant.risk`.

## Open questions

| Question | Resolution |
| --- | --- |
| How should `--notional` snap `notional / price` to `order_size_increment`? | Floor (`ROUND_DOWN`) to `order_size_increment` so effective `size * price` never exceeds the target USD budget; fail clearly if `< 1` increment. |
| Which Paradex market kinds should accept `--notional`? | `PERP` and `SPOT` only; reject `OPTION` markets with a clear error directing callers to use `--size` in contracts. |
| Which order commands should accept `--notional`? | `order plan`, `order place`, and `order modify` (mutually exclusive with `--size`), plus `NOTIONAL=N` in `src/paradex_cli/Makefile`. |
| Should Track 4 include live `BBO` spread context in order previews, and how should empty or failed `BBO` fetches and `POST_ONLY` crossings behave? | Include `BBO` (`bid`, `ask`, `spread`, `spread_bps`) across order previews with non-blocking degraded status (`ok \| empty \| unavailable`, never substituting data) and a non-blocking warning when a `POST_ONLY` price crosses the fetched `BBO`. |

## Acceptance criteria

Prefixes: `not-*` USD notional sizing and validation, `modn-*` partial `order modify --notional`, `bbo-*` BBO spread context, degraded handling, and `POST_ONLY` crossing warnings, `e2e-*` live testnet lifecycle, `doc-*` documentation and Make wrappers, `suite-*` full suite and security checks.

Source tags: `B1`-`B8` = TDD baseline, `PRJ-*` = project-mandatory (`AGENTS.md`), `X` = elicited from the user.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| not-1 | Given a `PERP` or `SPOT` market spec and a positive `--notional` target with an explicit `--price` or `--price mark`, when `orders.prepare` computes the order, then `size` equals `floor((notional / resolved_price) / size_increment) * size_increment`, `notional` (`size * resolved_price`) is less than or equal to `requested_notional`, and `preview` reports `size_source == "notional"` and `requested_notional`. | B1, B3, B6, X | `test_notional_floors_to_size_increment_on_perp_and_spot` | pass |
| not-2 | Given `--notional` on an `OPTION` market, a non-positive or non-numeric `--notional`, a `--notional` smaller than `1` `size_increment * price`, a computed size exceeding `max_order_size`, or both/neither of `--size` and `--notional`, when `orders.prepare` runs, then `ValueError` is raised naming the constraint. | B1, B3, PRJ-env, X | `test_notional_rejects_option_sub_increment_max_size_and_conflicts` | pass |
| not-3 | Given `order plan` and `order place` with `--notional` over `httpx.MockTransport`, when executed through the CLI, then `plan` previews the snapped `size`, `requested_notional`, and effective `notional` without submitting, and `place` submits `POST /v1/orders` carrying the exact floored `size` string (and refuses `--env mainnet` without `--allow-mainnet`). | B1, B6, B7, PRJ-env, X | `test_cli_order_plan_and_place_with_notional_over_wire` | pass |
| modn-1 | Given an open `LIMIT` order, when `order modify ORDER_ID --notional N` runs (with inherited price, explicit `--price`, or `--price mark`, and optional `--dry-run`), then `PUT /v1/orders/{order_id}` (or `--dry-run` preview) uses the newly floored `size` from `N / price` while inheriting omitted fields, and passing both `--size` and `--notional` exits `1` without calling `PUT`. | B1, B3, B7, X | `test_cli_order_modify_with_notional_resizes_open_order` | pass |
| bbo-1 | Given `/v1/bbo/{market}` returning positive `bid` and `ask`, when `order plan`, `order place`, or `order modify` builds a preview, then human and `--json` outputs include `bbo_status == "ok"`, `bid`, `ask`, `spread`, and `spread_bps`, and emit a non-blocking `POST_ONLY` crossing warning if and only if `instruction == "POST_ONLY"` and `buy price >= ask` or `sell price <= bid`. | B1, B4, B6, B7, X | `test_bbo_preview_spread_and_post_only_crossing_warning` | pass |
| bbo-2 | Given `/v1/bbo/{market}` returning zero or blank quotes (`0` / `""`, as on empty testnet books) or failing with HTTP `5xx`, non-JSON `200`, or transport timeout, when `order plan` or `order place` runs with an explicit `--price`, then the command still succeeds with `bbo_status == "empty"` or `"unavailable"` (recording `bbo_error`), never invents substitute `bid` or `ask` numbers, and still fails cleanly with exit code `1` when required endpoints (`/markets`, `/account`, `POST /orders`) fail. | B3, PRJ-degraded, PRJ-env, X | `test_bbo_empty_and_degraded_fetches_do_not_invent_quotes_or_block_orders` | pass |
| e2e-1 | Given `MARKETS_E2E=1` on live Paradex testnet, when `test_notional_order_plan_place_and_modify_on_testnet` runs, then `order plan --notional` previews snapped size and live `bbo_status`, `order place --notional` rests a `BTC-USD-PERP` limit buy on Paradex, `order modify --notional` resizes that open order on Paradex, and `order cancel` cleans up in `finally:`. | PRJ-e2e, PRJ-env, X | `test_notional_order_plan_place_and_modify_on_testnet` (`tests/paradex_cli/test_paradex_e2e.py`) | pass |
| doc-1 | Given `README.md`, `docs/runbooks/paradex-e2e.md`, `docs/specs/paradex-cli-notional-sizing.md`, `src/paradex_cli/Makefile`, and `src/paradex_cli/cli.py`, when inspected and dry-run with `make -n`, then `NOTIONAL=N` wrappers work on `order-plan`, `order-place`, and `order-modify`, docs obey quasi-STE with zero em-dashes (`\u2014`), all `test_readme_*` tokens remain intact, and `cli.py` stays under `800` lines. | B6, PRJ-exec, X | `test_notional_docs_and_makefile_contract`, `test_cli_is_a_thin_facade_over_command_modules` | pass |
| suite-1 | Given all changes, when `make test`, `make -C src/paradex_cli coverage`, `.venv/bin/pre-commit run --all-files`, and `.venv/bin/bandit -c pyproject.toml -r src -ll` run, then all suites pass with zero regressions and `paradex_cli` coverage stays ~94%+. | B5, B8, PRJ-exec | `make test`, `make -C src/paradex_cli coverage`, `pre-commit`, `bandit` | pass |

**Recorded as not applicable**

- *Secrets*: Reuses existing OS keyring credentials from Track 2 with no credential store changes.
- *Performance*: Adds one lightweight `GET /v1/bbo/{market}` request during order preview/submission; no bulk loops or background polling.

## Test plan

- New tests: `tests/paradex_cli/test_notional_sizing.py` covering `not-3`, `modn-1`, `bbo-1`, `bbo-2`, and `doc-1`.
- Extended tests: `tests/paradex_cli/test_paradex_orders.py` (`not-1`, `not-2`, pure `merge_modify_fields` with `notional`, and pure `evaluate_bbo`) and `tests/paradex_cli/test_make_targets.py` (`NOTIONAL=N` on `order-plan`, `order-place`, and `order-modify`).
- Manual/network-gated: `tests/paradex_cli/test_paradex_e2e.py::test_notional_order_plan_place_and_modify_on_testnet` (`@LIVE`, `MARKETS_E2E=1`) plus `.venv/bin/pre-commit run --all-files`, `make test`, `make -C src/paradex_cli coverage`, and `.venv/bin/bandit -c pyproject.toml -r src -ll`.

## Risks and deferred work

- **Mark-based `min_notional` enforcement:** Paradex evaluates `min_notional` server-side against the mark (or spot) price rather than the limit price. Flooring `notional / price` near `min_notional` (for example `--notional 10.10` when one size increment is `$4.70`) could leave `effective_notional` below `min_notional` (`$9.40 < $10`); `preview` displays both `requested_notional` and effective `notional` clearly so callers see the exact snapped USD value before submitting.
- **Book movement between `BBO` fetch and order arrival:** `BBO` in `order plan` and `order place` is a point-in-time snapshot, so the `POST_ONLY` crossing warning is advisory and Paradex makes the authoritative decision at matching time.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| not-1..3 | `tests/paradex_cli/test_paradex_orders.py` (`21 passed`); `tests/paradex_cli/test_notional_sizing.py` (`5 passed`) | pass |
| modn-1 | `tests/paradex_cli/test_paradex_orders.py` (`test_merge_modify_fields_supports_notional_and_rejects_conflict`); `tests/paradex_cli/test_notional_sizing.py` (`test_cli_order_modify_with_notional_resizes_open_order`) | pass |
| bbo-1..2 | `tests/paradex_cli/test_paradex_orders.py` (`test_evaluate_bbo_spread_empty_unavailable_and_post_only_crossing`); `tests/paradex_cli/test_notional_sizing.py` (`test_bbo_preview_spread_and_post_only_crossing_warning`, `test_bbo_empty_and_degraded_fetches_do_not_invent_quotes_or_block_orders`) | pass |
| e2e-1 | `MARKETS_E2E=1 .venv/bin/pytest tests/paradex_cli/test_paradex_e2e.py -v` (`4 passed in 21.39s`) | pass |
| doc-1 | `tests/paradex_cli/test_notional_sizing.py` (`test_notional_docs_and_makefile_contract`); `tests/paradex_cli/test_make_targets.py` (`NOTIONAL=250` echoed without `--size`) | pass |
| suite-1 | `ruff format` (`3 reformatted, 108 unchanged`), `ruff check` (`All checks passed!`), `pre-commit` (`8/8 Passed`), `bandit -ll` (`0 Medium, 0 High, 17 Low`), `make -C src/paradex_cli coverage` (`3074 stmts, 173 missed, 94%`, `365 passed, 9 skipped in 19.19s`), `make test` (`paradex_cli` `365 passed, 9 skipped`; `clients/tvc` `90 passed, 1 skipped`; `quant/ibp` `13 passed, 1 skipped`; `quant/rebalance_arb` `29 passed, 1 skipped`; `quant/risk` `57 passed, 1 skipped`) | pass |

## Build log

- Phase 1-2: Verified live `testnet` and `prod` `/v1/markets` (`PERP`, `SPOT`, `OPTION`) and `/v1/bbo/{market}` schemas (including `0`/`0` quotes on empty testnet books), confirmed all scope and BBO decisions with the user, cut `feat/paradex-cli-notional-sizing` from `develop`, and drafted this specification for Phase 2 gate approval.
- Phase 3-4: Implemented `size_from_notional`, `evaluate_bbo`, `asset_kind`, `OrderRequest.notional`, and `merge_modify_fields(..., notional=...)` in `src/paradex_cli/orders.py`; wired `--notional`, best-effort BBO preview, and early `--size`/`--notional` mutual-exclusion validation in `src/paradex_cli/cmd_orders.py`; added `NOTIONAL=USD` to `src/paradex_cli/Makefile`; updated `README.md` and `docs/runbooks/paradex-e2e.md` in quasi-STE. Added unit, wire-contract, degraded-BBO, doc/Makefile, and live testnet E2E tests.
- Phase 5: Ran live testnet E2E (`4 passed`), `ruff format`, `ruff check`, `pre-commit` (`8/8 Passed`), `bandit -ll` (`0 Medium/High`), `make -C src/paradex_cli coverage` (`94%`), and full `make test` across all 5 packages. Ready for pull request targeting `develop`.
