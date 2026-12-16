# Spec: Modularize Paradex CLI Behind a Facade

- **Slug:** paradex-cli-split
- **Project:** paradex-cli (PR 1b of 2 for Track 1; builds on PR #54)
- **Date:** 2026-12-13
- **Status:** done

## Request

`src/paradex_cli/cli.py` has grown to `2,633` lines. It mixes table formatting, credential commands, public market and option queries, account and order execution commands, Layer 1 (L1) deposit orchestration, and argument parsing in one file. Split `cli.py` into five focused modules while keeping `paradex_cli.cli` as a backward-compatible **facade** (a module that re-exports public symbols and hosts shared **runtime seams**, the patchable client and RPC factories that offline tests replace with doubles). Behaviour, CLI flags, exit codes, output formats, and all existing tests remain unchanged.

## Scope

**In scope**

- `src/paradex_cli/formatting.py`: `Context`, `Output`, `format_table`, `format_key_values`, `fmt_num`, `fmt_pct`, `fmt_ts`, `parse_time`, `print_output`, and shared helpers (`_api`, `_paginate`, `_filter_csv`, `_sort_by`).
- `src/paradex_cli/cmd_auth.py`: `_load_credential`, `cmd_auth_set`, `cmd_auth_status`, `cmd_auth_import`, `cmd_auth_clear`, `cmd_auth_migrate`.
- `src/paradex_cli/cmd_markets.py`: `RESOLUTIONS`, `KLINE_COLUMNS`, `cmd_markets`, `cmd_summary`, `cmd_bbo`, `_level`, `cmd_orderbook`, `cmd_klines`, `cmd_system`, `_option_rows`, `cmd_options_list`, `cmd_options_show`.
- `src/paradex_cli/cmd_orders.py`: `MAIN_KEY_WARNING`, `cmd_account`, `cmd_balances`, `cmd_positions`, `cmd_orders`, `cmd_fills`, `_order_request`, `_build_order_context`, `_render_order_preview`, `cmd_order_plan`, `cmd_order_place`, `cmd_order_modify`, `cmd_order_show`, `cmd_order_cancel`, `cmd_order_cancel_all`.
- `src/paradex_cli/cmd_deposit.py`: L1, page, and watch constants (`L1_EXPLORERS`, `L1_RPC_BY_ENV`, `PAGE_PORT_BY_ENV`, `ETH_PRICE_MARKET`, `DEFAULT_WATCH_TIMEOUT`, `MAX_TRANSIENT_ERRORS`, `DEFAULT_WATCH_INTERVAL`, `L1_DETAIL_TIMEOUT`), `_rpc_url`, `_resolve_l1_address`, `_resolve_l2_address`, `_eth_display`, `render_plan`, `_eth_price_usd`, `_build_deposit_plan`, `_page_hint`, `cmd_deposit_plan`, `verify_hashes`, `_transaction_exists`, `_receipt`, `cmd_deposit_page`, `_balance_sizes`, `_sizes_delta`, `_completed_deposits`, `_deposit_statuses`, `cmd_deposit_watch`, `cmd_deposit_check`, `_l1_wallet_lines`, `_l1_transfer_details`, `_confirmations`, `_message_nonce`, `cmd_deposit_status`.
- `src/paradex_cli/cli.py`: shrinks below `800` lines. It owns environment resolution, `--allow-mainnet` write guard, `build_parser`, `resolve_credentials_path`, `main`, runtime seams (`make_public_client`, `make_authenticated_client`, `EthRpc`, `serve_page`, `bridge_health`, `_build_deposit_plan`, `verify_hashes`, `_sleep`, `_time`), and re-exports all extracted symbols.
- `tests/paradex_cli/test_cli_split.py`: new contract tests verifying independent submodule imports, the `cli.py` line-count bound, facade symbol re-exports, and `monkeypatch.setattr(cli, ...)` seam propagation without modifying any existing test file.

**Out of scope / non-goals**

- Any behavioural change to commands, flags, error messages, table output, `--json` payloads, or exit codes.
- Modifying any existing test in `tests/paradex_cli/` (existing tests serve as the untouched regression guard).
- Moving secrets to the OS keyring or adding subkey commands (Track 2).
- Adding order history, `--client-id` lookup, partial `order modify`, `POST_ONLY`, or `--notional` sizing (Track 3).

## Open questions

| Question | Resolution |
| --- | --- |
| How should the new modules be structured inside `src/paradex_cli/`? | Use flat sibling modules (`formatting.py`, `cmd_auth.py`, `cmd_markets.py`, `cmd_orders.py`, `cmd_deposit.py`) matching existing siblings (`orders.py`, `options.py`, `deposit.py`, `bridge.py`, `l1.py`, `page.py`, `client.py`, `credentials.py`) and avoiding nested subpackages. |
| How should extracted commands reach patchable factories without breaking existing tests? | Keep `cli.py` as the re-export and runtime-seam facade. Extracted `cmd_*` modules look up runtime seams (`make_public_client`, `make_authenticated_client`, `EthRpc`, `serve_page`, `bridge_health`, `_build_deposit_plan`, `verify_hashes`, `_sleep`, `_time`) through `paradex_cli.cli` at call time so all ~60 `monkeypatch.setattr(cli, ...)` sites in `test_paradex_cli.py` and `conftest.py` work untouched. |

## Acceptance criteria

Prefixes: `split-*` module boundaries and line-count limit, `facade-*` backward-compatible re-exports and runtime seams, `entry-*` console script and module entry points, `doc-*` specification quasi-STE compliance, `suite-*` full suite, lint, coverage, and SAST checks.

Source tags: `B1`-`B8` = TDD baseline, `PRJ-*` = project-mandatory (`AGENTS.md`), `X` = elicited from the user.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| split-1 | Given the package, when `paradex_cli.formatting`, `paradex_cli.cmd_auth`, `paradex_cli.cmd_markets`, `paradex_cli.cmd_orders`, and `paradex_cli.cmd_deposit` are imported in a fresh Python interpreter, then each imports cleanly with no circular-import error and defines its assigned functions. | B1, B6, X | `test_extracted_modules_import_independently` | pass |
| split-2 | Given `src/paradex_cli/cli.py`, when inspected, then its line count is under `800` lines and the `cmd_*` function definitions reside in their respective `cmd_*.py` modules (`__module__` starts with `paradex_cli.cmd_`). | B1, X | `test_cli_is_a_thin_facade_over_command_modules` | pass |
| facade-1 | Given `paradex_cli.cli`, when inspected, then all previously public and test-referenced symbols (`Context`, `Output`, formatting helpers, `render_plan`, `verify_hashes`, `_confirmations`, `_rpc_url`, `_default_env`, `resolve_env`, `require_write_permission`, `build_parser`, `main`, and every `cmd_*` handler) remain accessible as attributes on `paradex_cli.cli`. | B4, B6, X | `test_cli_facade_reexports_all_command_and_helper_symbols` | pass |
| facade-2 | Given `monkeypatch.setattr(cli, ...)` overrides on runtime seams (`make_public_client`, `make_authenticated_client`, `EthRpc`, `serve_page`, `bridge_health`, `_build_deposit_plan`, `verify_hashes`, `_sleep`), when the extracted `cmd_*` functions execute, then they call the patched attributes on `paradex_cli.cli` and all existing tests in `tests/paradex_cli/` pass with zero edits to existing test files. | B5, B8, PRJ-exec, X | `test_monkeypatching_cli_seams_intercepts_extracted_commands` | pass |
| entry-1 | Given the installed `paradex-cli` console script and `python -m paradex_cli`, when executed as child processes against `FakeServer`, then they exit with the same codes and output as before. | B6, PRJ-exec | `tests/paradex_cli/test_cli_subprocess.py` | pass |
| doc-1 | Given `docs/specs/paradex-cli-split.md`, when scanned, then it follows quasi-STE and contains zero em-dashes (`\u2014`). | X | `test_split_spec_contains_no_em_dashes` | pass |
| suite-1 | Given the refactor, when `make test`, `make -C src/paradex_cli coverage`, `.venv/bin/pre-commit run --all-files`, and `.venv/bin/bandit -c pyproject.toml -r src -ll` run, then all tests pass and `paradex_cli` coverage stays at ~95%. | B5, B8 | `make test`, `make -C src/paradex_cli coverage`, `pre-commit`, `bandit` | pass |

**Recorded as not applicable**

- *Secrets*: Pure module split; credential paths and file modes stay untouched.
- *Degraded paths*: Existing degraded-path tests (`test_degraded_paths.py`, `test_sdk_integration.py`) exercise all failure paths across the split without change.
- *Environment-specific*: `resolve_env` and `require_write_permission` remain unchanged and covered by `test_paradex_env.py` and `test_paradex_cli.py`.
- *Performance*: A lazy `from paradex_cli import cli` lookup per CLI command invocation adds negligible overhead.

## Test plan

- New tests in `tests/paradex_cli/test_cli_split.py`: `split-1`, `split-2`, `facade-1`, `facade-2`, and `doc-1`.
- Existing test modules in `tests/paradex_cli/`: run untouched as the regression guard (`git diff develop -- tests/paradex_cli/test_paradex_cli.py` stays empty).
- Process-level and CI checks: `tests/paradex_cli/test_cli_subprocess.py` (`entry-1`), `make test`, `make -C src/paradex_cli coverage`, `.venv/bin/pre-commit run --all-files`, and `.venv/bin/bandit -c pyproject.toml -r src -ll` (`suite-1`).

## Risks and deferred work

- Circular imports if `cmd_*` modules import `paradex_cli.cli` at module top level while `cli.py` imports `cmd_*` modules at top level. Mitigate by resolving `paradex_cli.cli` lazily inside command functions or via a tiny helper so independent imports never cycle.
- Overriding `verify_hashes` or `_build_deposit_plan` on `cli` must intercept `cmd_deposit_page` and `cmd_deposit_plan` even though those helpers live in `cmd_deposit.py`. Calling them via `cli` keeps those overrides working.
- Any deeper split of `build_parser` or subpackages is deferred until needed.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| split-1..2 | `.venv/bin/pytest tests/paradex_cli/test_cli_split.py -v`: all 5 submodules import independently; `src/paradex_cli/cli.py` is 773 lines (`< 800`) | pass |
| facade-1..2 | `test_cli_facade_reexports_all_command_and_helper_symbols` and `test_monkeypatching_cli_seams_intercepts_extracted_commands` pass; `git diff --name-only develop -- tests/` is empty (all existing tests untouched) | pass |
| entry-1 | `tests/paradex_cli/test_cli_subprocess.py` (5 passed) | pass |
| doc-1 | `test_split_spec_contains_no_em_dashes` passed (zero em-dashes) | pass |
| suite-1 | `make test` (505 passed, 10 skipped: paradex_cli 316/6, clients/tvc 90/1, quant/ibp 13/1, quant/rebalance_arb 29/1, quant/risk 57/1); `make -C src/paradex_cli coverage` (95%, 2,282 stmts, 117 missed); `.venv/bin/pre-commit run --all-files` passed; `.venv/bin/bandit -c pyproject.toml -r src -ll` (0 medium/high issues) | pass |

## Build log

- Phase 1-2: Scoped PR 1b as a pure refactor splitting `src/paradex_cli/cli.py` into `formatting.py`, `cmd_auth.py`, `cmd_markets.py`, `cmd_orders.py`, and `cmd_deposit.py` behind the `paradex_cli.cli` facade. Cut `refactor/paradex-cli-split` from updated `develop` and approved the spec at the Phase 2 gate.
- Phase 3 (Red): Added `tests/paradex_cli/test_cli_split.py` covering `split-1..2`, `facade-1..2`, and `doc-1`; confirmed 3 tests failed before extraction (`ModuleNotFoundError` and `2,633 >= 800` lines).
- Phase 4 (Green): Extracted the five modules with lazy `_cli()` lookups for runtime seams, slimmed `src/paradex_cli/cli.py` to a 773-line facade using PEP 484 `as` re-exports and shared argparse helpers, and verified all 316 offline `paradex_cli` tests passed with zero edits to existing tests.
- Phase 5: Verified `pre-commit`, `bandit`, 95% coverage, and `make test` (505 passed, 10 skipped).
