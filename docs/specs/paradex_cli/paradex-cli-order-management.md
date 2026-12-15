# Spec: Paradex Order Execution, History, and Ledger Management

- **Slug:** paradex-cli-order-management
- **Project:** paradex-cli (Track 3; builds on PR #57 subkey authentication)
- **Date:** 2026-12-14
- **Status:** done

## Request

`paradex-cli` currently submits only `GTC` limit orders, requires re-entering every order field on `order modify` while leaving `Order.id` unset (preventing **SNIP-12**, the Starknet typed-data signing standard, from signing `ModifyOrder` on live Paradex), lacks `--client-id` lookup and cancellation, lists only open orders, and exposes no standalone commands for **funding payments** (periodic cash settlements exchanged between long and short perpetual futures positions) or account transfers. Fix `ModifyOrder` signing and add partial `order modify`, `--instruction` (`GTC`, `POST_ONLY`, `IOC`), `--client-id` on `order show` and `order cancel`, `orders --history`, and authenticated `funding` and `transfers` read commands, verified offline and against live Paradex testnet under `MARKETS_E2E=1`.

## Scope

**In scope**

- `src/paradex_cli/orders.py`:
  - Add `VALID_INSTRUCTIONS = ("GTC", "POST_ONLY", "IOC")` for **time-in-force instructions** (`GTC` Good Till Cancelled, `POST_ONLY` maker-only execution that cancels rather than taking liquidity, and `IOC` Immediate Or Cancel). Add `parse_instruction(value: str | None) -> str` (defaults to `"GTC"`, accepts case-insensitive spellings including `post-only`, and rejects unsupported values with `ValueError`).
  - Extend `OrderRequest` and `build_order` with `instruction: str = "GTC"` and `order_id: str | None = None`. Passing `order_id` into `Order(..., order_id=order_id)` ensures `Order.dump_to_dict()` emits `"id"` and `account.sign_order(order)` signs the SNIP-12 `ModifyOrder` typed data required by `PUT /v1/orders/{order_id}`.
  - Add pure `merge_modify_fields(existing, *, order_id, market, side, size, price, instruction, type_name, client_id, reduce_only) -> OrderRequest`: requires at least `--price` or `--size` to be supplied, inherits omitted `market`, `side`, `size`, `price`, `instruction`, and `REDUCE_ONLY` flag from the fetched open order, and raises `ValueError` if an explicit `--market` or `--side` disagrees with the open order or if the open order is not a `LIMIT` order.
- `src/paradex_cli/cmd_orders.py`, `src/paradex_cli/cli.py`, and `src/paradex_cli/Makefile`:
  - Extract order, history, and ledger subparser registration into `register_order_parsers` in `cmd_orders.py` so `src/paradex_cli/cli.py` stays well below the `800`-line facade limit enforced by `test_cli_split.py`.
  - Add `--instruction` (`GTC`, `POST_ONLY`, `IOC`; default `GTC` on `plan` and `place`, inherited when omitted on `modify`) to `order plan`, `order place`, and `order modify`.
  - Update `cmd_order_modify` to fetch the open order via `GET /v1/orders/{order_id}`, merge partial updates via `merge_modify_fields`, validate through `orders.prepare` (including `--price mark`), and submit `Order(..., order_id=args.order_id)` via `PUT /v1/orders/{order_id}` (or preview only under `--dry-run`).
  - Update `order show [ORDER_ID] [--client-id ID]` and `order cancel [ORDER_ID] [--client-id ID] [--allow-mainnet]` to accept either positional `ORDER_ID` or `--client-id` (the **client order identifier**, a trader-supplied correlation string for idempotent retries and lookups), calling `GET /v1/orders/by_client_id/{id}` and `DELETE /v1/orders/by_client_id/{id}`. When `order show --client-id ID` fails because the order is closed, surface an explicit error pointing to `paradex-cli orders --history --client-id ID` with no silent fallback.
  - Extend `orders` with `--history` (`GET /v1/orders-history` via cursor pagination) plus `--client-id`, `--status` (`OPEN`, `CLOSED`, `NEW`), `--side` (`buy`, `sell`), `--start`, `--end`, and `--limit` (default `50`). Reject history-only filter flags when `--history` is omitted so flags are never ignored silently.
  - Add `cmd_funding` (`paradex-cli funding [--market M] [--start ...] [--end ...] [--limit N]`, querying `GET /v1/funding/payments`) and `cmd_transfers` (`paradex-cli transfers [--status PENDING|AVAILABLE|COMPLETED|FAILED] [--start ...] [--end ...] [--limit N]`, querying `GET /v1/transfers`), re-exported on `paradex_cli.cli`.
  - Update `src/paradex_cli/Makefile` wrappers (`orders`, `order-plan`, `order-place`, `order-modify`, `order-show`, `order-cancel`, plus new `funding` and `transfers` targets).
- Tests and Documentation:
  - Unit tests in `tests/paradex_cli/test_paradex_orders.py`, CLI and wire-contract (`httpx.MockTransport`) plus degraded-path tests in `tests/paradex_cli/test_order_management.py`, facade and Make-target checks in `tests/paradex_cli/test_cli_split.py` and `tests/paradex_cli/test_make_targets.py`, and route updates in `tests/paradex_cli/fakes.py`.
  - Extend opt-in live testnet end-to-end (E2E) verification (`@LIVE`, `MARKETS_E2E=1`) in `tests/paradex_cli/test_paradex_e2e.py` to exercise `POST_ONLY`, `order show --client-id`, partial `order modify`, `order cancel --client-id`, `orders --history --client-id`, `funding`, and `transfers`.
  - Quasi-STE updates to `README.md` and `docs/runbooks/paradex-e2e.md`.

**Out of scope / non-goals**

- Market orders, stop or take-profit trigger orders, TWAP or algorithmic orders, and Market Maker Protection (`mmp`).
- USD `--notional` sizing on order commands (deferred to Track 4).
- Batch order submission or batch cancellation (`orders/batch`).
- Coupling `paradex_cli` to `quant.risk`.

## Open questions

| Question | Resolution |
| --- | --- |
| How should we package Track 3 and its boundary with Track 4? | Single Track 3 PR covering `ModifyOrder` signing fix, partial `order modify`, `--instruction`, `--client-id` show and cancel, `orders --history`, and `funding` plus `transfers` reads; keep Track 4 `--notional` sizing next. |
| How should `order modify` handle existing fields on an open order? | Fix `ModifyOrder` signing and support partial `order modify ORDER_ID [--price P\|mark] [--size N]`, fetching the open order, inheriting omitted fields, and rejecting `--market` or `--side` mismatches. |
| How should `order show` and `order cancel` behave with `--client-id`? | Accept positional `ORDER_ID` or `--client-id ID` (mutually exclusive); when `order show --client-id` misses because an order is closed, point to `orders --history --client-id ID` with no silent fallback. |
| Which account ledger commands should Track 3 include? | Include both `paradex-cli funding` (`GET /funding/payments`) and `paradex-cli transfers` (`GET /transfers`). |

## Acceptance criteria

Prefixes: `inst-*` time-in-force instructions, `mod-*` SNIP-12 `ModifyOrder` signing and partial modification, `cid-*` `--client-id` show and cancel, `hist-*` historical order queries, `led-*` funding and transfer ledger queries, `deg-*` degraded paths, `e2e-*` live testnet lifecycle, `doc-*` documentation and Make wrappers, `suite-*` full suite and security checks.

Source tags: `B1`-`B8` = TDD baseline, `PRJ-*` = project-mandatory (`AGENTS.md`), `X` = elicited from the user.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| inst-1 | Given `--instruction` values passed to `orders.parse_instruction` and `orders.prepare`, when `GTC`, `POST_ONLY` (or `post-only`), or `IOC` is supplied in any case, then the built `Order` and preview carry that canonical instruction (defaulting to `GTC`); when an unsupported value such as `FOK` or `RPI` is supplied, `ValueError` is raised. | B1, B3, B6, X | `test_instruction_parsing_and_order_preview` | pass |
| inst-2 | Given `order plan` and `order place` with `--instruction POST_ONLY` or `--instruction IOC`, when run over the real SDK `httpx.MockTransport`, then `plan` previews the instruction without submitting and `place` sends `POST /v1/orders` carrying `"instruction": "POST_ONLY"` (or `"IOC"`). | B1, B7, X | `test_cli_order_plan_and_place_forward_instruction_over_wire` | pass |
| mod-1 | Given `order modify ORDER_ID` against an open order over `httpx.MockTransport`, when `cmd_order_modify` submits the replacement, then `Order.id` equals `ORDER_ID`, `PUT /v1/orders/{order_id}` includes `"id": ORDER_ID`, and the Starknet signature verifies against the SNIP-12 `ModifyOrder` typed-data hash. | B1, B4, B7, PRJ-env, X | `test_order_modify_signs_snip12_modify_order_payload` | pass |
| mod-2 | Given an open `LIMIT` order on the server, when `order modify ORDER_ID` runs with only `--price` (including `--price mark`) or only `--size` (with optional `--instruction` and `--dry-run`), then omitted fields (`market`, `side`, `size`, `price`, `instruction`, and `REDUCE_ONLY` flag) are inherited from `GET /v1/orders/{order_id}` and validated against the market spec. | B1, B3, B6, X | `test_partial_order_modify_inherits_omitted_fields_and_supports_mark` | pass |
| mod-3 | Given `order modify ORDER_ID`, when neither `--price` nor `--size` is supplied, or when an explicit `--market` or `--side` disagrees with the fetched open order, then `ValueError` is raised and `PUT /v1/orders/{order_id}` is never called. | B3, X | `test_order_modify_rejects_missing_changes_or_market_side_mismatch` | pass |
| cid-1 | Given `order show` with positional `ORDER_ID` versus `--client-id ID`, when run through the CLI, then `ORDER_ID` calls `GET /v1/orders/{order_id}`, `--client-id ID` calls `GET /v1/orders/by_client_id/{id}`, passing both or neither fails with exit code `1`, and a non-open `--client-id` error names `orders --history --client-id ID` without substituting history data. | B1, B3, B6, B7, X | `test_order_show_by_client_id_and_closed_guidance` | pass |
| cid-2 | Given `order cancel` with positional `ORDER_ID` versus `--client-id ID`, when run through the CLI, then `--client-id ID` sends `DELETE /v1/orders/by_client_id/{id}`, passing both or neither fails with exit code `1`, and `--env mainnet` refuses without `--allow-mainnet` before reading credentials or touching the network. | B1, B3, B6, B7, PRJ-env, X | `test_order_cancel_by_client_id_and_mainnet_guard` | pass |
| hist-1 | Given `orders --history` with optional `--market`, `--client-id`, `--status`, `--side`, `--start`, `--end`, and `--limit`, when run through the CLI, then it paginates `GET /v1/orders-history` with normalized query parameters and renders closed and open order fields (`ID`, `CLIENT ID`, `AVG FILL`, `STATUS`, `CANCEL REASON`) in table and `--json` formats. | B1, B6, B7, X | `test_orders_history_paginates_and_filters_over_wire` | pass |
| hist-2 | Given `orders` without `--history`, when history-only flags (`--client-id`, `--status`, `--side`, `--start`, `--end`) are passed, then it exits `1` naming `--history` rather than ignoring the filters; without history flags, `orders` continues calling `GET /v1/orders` unchanged. | B3 | `test_orders_rejects_history_filters_without_history_flag` | pass |
| led-1 | Given `paradex-cli funding [--market M] [--start ...] [--end ...] [--limit N]`, when run through the CLI, then it paginates `GET /v1/funding/payments` and renders `TIME`, `MARKET`, `PAYMENT`, `INDEX`, and `FILL ID` in human and `--json` output. | B1, B6, B7, X | `test_funding_command_paginates_and_renders` | pass |
| led-2 | Given `paradex-cli transfers [--status STATUS] [--start ...] [--end ...] [--limit N]`, when run through the CLI, then it validates `--status` (`PENDING`, `AVAILABLE`, `COMPLETED`, `FAILED`), paginates `GET /v1/transfers`, and renders transfer rows in human and `--json` output. | B1, B3, B6, B7, X | `test_transfers_command_paginates_and_validates_status` | pass |
| deg-1 | Given HTTP `4xx` or `5xx` rejections, non-JSON `200` bodies, or transport timeouts on `order modify`, `order show --client-id`, `order cancel --client-id`, `orders --history`, `funding`, or `transfers`, when the command runs, then it exits `1` with a clear error message and emits no partial or substitute rows. | B3, PRJ-degraded | `test_order_management_degraded_responses_fail_cleanly` | pass |
| e2e-1 | Given `MARKETS_E2E=1` on live Paradex testnet, when `test_order_modify_client_id_and_history_on_testnet` runs, then a resting `POST_ONLY` limit buy is placed with an explicit `client_id`, fetched via `order show --client-id`, modified to a new resting price via partial `order modify` (proving live `ModifyOrder` signature acceptance), cancelled via `order cancel --client-id` in `finally:`, confirmed in `orders --history --client-id`, and `funding` plus `transfers` reads succeed. | PRJ-e2e, PRJ-env, X | `test_order_modify_client_id_and_history_on_testnet` (`tests/paradex_cli/test_paradex_e2e.py`) | pass |
| doc-1 | Given `README.md`, `docs/runbooks/paradex-e2e.md`, `docs/specs/paradex-cli-order-management.md`, `src/paradex_cli/Makefile`, and `src/paradex_cli/cli.py`, when inspected and dry-run with `make -n`, then all new flags, commands, and Make wrappers work, obey quasi-STE with zero em-dashes (`\u2014`), preserve all `test_readme_*` tokens, and keep `cli.py` under `800` lines. | B6, PRJ-exec, X | `test_order_management_docs_and_makefile_contract`, `test_cli_is_a_thin_facade_over_command_modules` | pass |
| suite-1 | Given all changes, when `make test`, `make -C src/paradex_cli coverage`, `.venv/bin/pre-commit run --all-files`, and `.venv/bin/bandit -c pyproject.toml -r src -ll` run, then all suites pass with zero regressions and `paradex_cli` coverage stays ~94%+. | B5, B8, PRJ-exec | `make test`, `make -C src/paradex_cli coverage`, `pre-commit`, `bandit` | pass |

**Recorded as not applicable**

- *Secrets*: All commands reuse existing OS keyring credentials from Track 2 with no changes to credential storage.
- *Performance*: Commands execute single REST requests or bounded cursor-paginated queries (`--limit`, default `50`).

## Test plan

- New tests: `tests/paradex_cli/test_order_management.py` covering `inst-2`, `mod-1..3`, `cid-1..2`, `hist-1..2`, `led-1..2`, `deg-1`, and `doc-1`.
- Extended tests: `tests/paradex_cli/test_paradex_orders.py` (`inst-1` and pure `merge_modify_fields`), `tests/paradex_cli/test_cli_split.py` (`cmd_funding`, `cmd_transfers`, and `cli.py < 800` lines), `tests/paradex_cli/test_make_targets.py` (new Make wrappers), and `tests/paradex_cli/fakes.py` (`FakeParadex` routes for `PUT orders/{id}`, `GET/DELETE orders/by_client_id/{id}`, `GET orders-history`, `GET funding/payments`).
- Manual/network-gated: `tests/paradex_cli/test_paradex_e2e.py::test_order_modify_client_id_and_history_on_testnet` (`@LIVE`, `MARKETS_E2E=1`) plus `.venv/bin/pre-commit run --all-files`, `make test`, `make -C src/paradex_cli coverage`, and `.venv/bin/bandit -c pyproject.toml -r src -ll`.

## Risks and deferred work

- **Crossing `POST_ONLY` orders:** Paradex cancels or rejects a `POST_ONLY` order that crosses the best opposite quote; our live testnet E2E test places the `POST_ONLY` buy well below the mark price so it rests reliably.
- **Open-only `by_client_id` endpoint:** Paradex `GET /v1/orders/by_client_id/{client_id}` returns open orders only; closed or cancelled orders require `paradex-cli orders --history --client-id ID`, which the CLI error message names explicitly.
- **Deferred to Track 4:** USD `--notional` order sizing on `order plan`, `order place`, and `order modify`.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| inst-1..2 | `.venv/bin/pytest tests/paradex_cli/test_paradex_orders.py tests/paradex_cli/test_order_management.py -v` (17 + 12 passed) | pass |
| mod-1..3 | `.venv/bin/pytest tests/paradex_cli/test_paradex_orders.py tests/paradex_cli/test_order_management.py -v` (`ModifyOrder` SNIP-12 verification and partial merge) | pass |
| cid-1..2 | `.venv/bin/pytest tests/paradex_cli/test_order_management.py -k client_id -v` (`show`, `cancel`, mainnet guard, and history pointer) | pass |
| hist-1..2 | `.venv/bin/pytest tests/paradex_cli/test_order_management.py -k history -v` (cursor pagination and filter validation) | pass |
| led-1..2 | `.venv/bin/pytest tests/paradex_cli/test_order_management.py -k "funding or transfers" -v` | pass |
| deg-1 | `.venv/bin/pytest tests/paradex_cli/test_order_management.py -k degraded -v` (503, non-JSON 200, and timeout) | pass |
| e2e-1 | `MARKETS_E2E=1 .venv/bin/pytest tests/paradex_cli/test_paradex_e2e.py -v` (3 passed in 14.51s on live Paradex testnet) | pass |
| doc-1 | `.venv/bin/pytest tests/paradex_cli/test_order_management.py tests/paradex_cli/test_make_targets.py tests/paradex_cli/test_cli_split.py -v` (`cli.py` reduced to 706 lines) | pass |
| suite-1 | `make -C src/paradex_cli coverage` (356 passed, 8 skipped, 94% coverage across 2955 stmts; `cmd_orders.py` at 97%), `make test` (all 5 suites exited 0: 356+90+13+29+57 passed, 8+1+1+1+1 opt-in skipped), `.venv/bin/pre-commit run --all-files` (8 hooks passed), `.venv/bin/bandit -c pyproject.toml -r src -ll` (0 medium or high findings) | pass |

## Build log

- Phase 1-2: Verified live testnet and production Paradex Swagger OpenAPI schemas for `/orders*`, `/orders-history`, `/funding/payments`, and `/transfers`, caught the unset `Order.id` bug on `ModifyOrder` SNIP-12 signing, resolved all 4 scope questions with the user, cut `feat/paradex-cli-order-management` from `develop`, and wrote this specification awaiting Phase 2 gate approval.
- Phase 3-4: Implemented `parse_instruction`, `order_id` propagation for SNIP-12 `ModifyOrder`, and `merge_modify_fields` in `src/paradex_cli/orders.py`. Extracted `register_order_parsers` and added `--instruction`, partial `order modify`, `--client-id` on `order show` and `order cancel`, `orders --history`, `funding`, and `transfers` in `src/paradex_cli/cmd_orders.py` and `src/paradex_cli/cli.py` (reducing `cli.py` from 789 to 706 lines). Updated `src/paradex_cli/Makefile`, `README.md`, and `docs/runbooks/paradex-e2e.md` in quasi-STE.
- Phase 5: Verified `test_order_modify_client_id_and_history_on_testnet` live on Paradex testnet (`3 passed in 14.51s`), and passed `ruff`, `pre-commit`, `bandit`, `make -C src/paradex_cli coverage` (94%), and `make test` across all 5 packages.
