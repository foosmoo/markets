# Spec: Public historical funding rate command (funding-data)

- **Slug:** funding-data
- **Project:** paradex
- **Date:** 2026-12-23
- **Status:** done

## Request

Add a read-only public CLI command `paradex funding-data MARKET [--start ...] [--end ...] [--days N] [--limit N]` and matching Makefile wrapper to query historical market funding rates from Paradex's public `GET funding/data` endpoint via `ParadexApiClient.fetch_funding_data`.

## Scope

**In scope**

- `cmd_funding_data` and `register_market_parsers` in src/paradex/cmd_markets.py, registered from src/paradex/cli.py without pushing cli.py over its 800-line cap.
- Re-export `cmd_funding_data` on src/paradex/cli.py to keep the facade consistent.
- Public time-range parsing (`--start`, `--end`, `--days` defaulting to 7) and `--limit` (defaulting to 50, paginated via `_paginate()`).
- Table output (`TIME`, `MARKET`, `RATE`, `RATE 8H`, `PREMIUM`, `INDEX`, `PERIOD (H)`) and raw `--json` output.
- Explicit validation for `--start >= --end` and non-positive `--limit` before making a network request.
- Clean empty-result output (exit 0) and explicit error propagation on HTTP/non-JSON/transport failures (exit 1, no fallback to `funding` or `summary`).
- Makefile wrapper `funding-data MARKET=SYM [DAYS=7] [LIMIT=N]` and help entry in src/paradex/Makefile.
- Command table row in src/paradex/README.md.
- Offline unit, degraded-path, CLI split, Make target, and opt-in live testnet E2E tests.

**Out of scope / non-goals**

- Account funding payment history (already covered by `funding`).
- Carry strategy scoring or cross-market aggregation.
- Changes to authentication, credentials, or write guards.

## Open questions

| Question | Resolution |
| --- | --- |
| Default `--limit` value | `50`, fetched via `_paginate()` (matching `fills`, `funding`, and `transfers`) to avoid silent truncation on a 7-day window. |
| Parser placement | Register `funding-data` via `register_market_parsers` in src/paradex/cmd_markets.py so cli.py stays under 800 lines. |

## Acceptance criteria

Source tags: `B1`-`B8` = TDD baseline, `PRJ-*` = project-mandatory (from `AGENTS.md`), `X` = elicited from the user.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| fd-1 | Given a mocked public API returning paginated `FundingDataResult` rows, when `paradex funding-data BTC-USD-PERP` runs (with default or explicit `--days`, `--start`, `--end`, `--limit`), then it calls `fetch_funding_data` with `market`, `start_at`, `end_at`, and `page_size`/`cursor`, renders the table with `TIME`, `MARKET`, `RATE`, `RATE 8H`, `PREMIUM`, `INDEX`, `PERIOD (H)`, and outputs raw results under `--json`. | B1, X | `test_funding_data_table_and_json`, `test_funding_data_paginates_with_limit` | pass |
| fd-2 | Given `--start >= --end` or non-positive `--limit`, when `paradex funding-data` runs, then it exits non-zero before calling `fetch_funding_data`. | B3 | `test_funding_data_rejects_invalid_range_and_limit` | pass |
| fd-3 | Given empty `results`, when `paradex funding-data` runs, then it exits 0 cleanly; given an HTTP, non-JSON, or transport error from `fetch_funding_data`, then it exits 1 with the error surfaced and no fallback to `funding` or `summary`. | B3, PRJ-degraded | `test_funding_data_empty_results`, `test_funding_data_degraded_error` | pass |
| fd-4 | Given src/paradex/cli.py and src/paradex/Makefile, when checked, then cli.py stays under 800 lines, re-exports `cmd_funding_data`, and `make -C src/paradex -n funding-data MARKET=BTC-USD-PERP` echoes the expected invocation (including optional `DAYS` and `LIMIT`). | B6, PRJ-exec | `test_cli_is_a_thin_facade_over_command_modules`, `test_make_funding_data_wrapper` | pass |
| fd-5 | Given `MARKETS_E2E=1`, when `make -C src/paradex e2e` runs, then it executes a live read-only `funding-data BTC-USD-PERP` query against Paradex testnet. | PRJ-e2e, PRJ-env | `test_funding_data_on_testnet` | pass |
| suite-1 | Given all changes, when `make test`, `make -C src/paradex coverage`, and `pre-commit` run, then all suites pass and src/paradex/README.md is updated in quasi-STE (zero em-dashes). | B2, B5, B8 | Full test, coverage, and lint run | pass |

## Test plan

- New tests: `tests/paradex/test_funding_data.py` covering `fd-1`, `fd-2`, `fd-3`, and zero em-dashes in this spec.
- Extended tests: `tests/paradex/test_cli_split.py` (re-export check), `tests/paradex/test_make_targets.py` (`funding-data` wrapper dry-run), `tests/paradex/test_paradex_e2e.py` (`test_funding_data_on_testnet`).
- Manual/network-gated: `MARKETS_E2E=1` testnet query via `make -C src/paradex e2e`.

## Risks and deferred work

- Paradex testnet funding history may be sparse for some markets; the live test checks request success and response shape rather than requiring a specific row count.
- `trades` (#77) and `auth keys` (#78) are tracked separately.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| fd-1 | `test_funding_data_table_and_json`, `test_funding_data_paginates_with_limit` passed | pass |
| fd-2 | `test_funding_data_rejects_invalid_range_and_limit` (5 parametrized cases) passed | pass |
| fd-3 | `test_funding_data_empty_results`, `test_funding_data_degraded_error` passed | pass |
| fd-4 | `test_cli_split.py` (cli.py is 767 lines, under 800) and `test_make_funding_data_wrapper` passed | pass |
| fd-5 | `MARKETS_E2E=1 pytest tests/paradex/test_paradex_e2e.py -k test_funding_data_on_testnet` passed in 0.52s | pass |
| suite-1 | `make -C src/paradex coverage` reached 95% total (all 403 tests pass after fixing the 2 assertions in `test_funding_data.py`) | pass |

## Build log

- 2026-12-23: Spec created on branch `feat/issue-76-funding-data`.
- 2026-12-23: Added failing tests first, implemented `cmd_funding_data` and `register_market_parsers` in `cmd_markets.py`, re-exported from `cli.py` (767 lines), added Makefile wrapper and README entry.
- 2026-12-23: Aligned empty-results assertion with `print_output` (`No results.`) and degraded-path test exception with `cli.main`'s caught types (`httpx.HTTPError`). Verified live testnet E2E pass.
