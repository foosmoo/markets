# Spec: Public recent trades command (trades)

- **Slug:** trades
- **Project:** paradex
- **Date:** 2026-12-23
- **Status:** done

## Request

Add a read-only public CLI command `paradex trades MARKET [--start ...] [--end ...] [--days N] [--limit N]` and matching Makefile wrapper to query recent public trade executions from Paradex's public `GET trades` endpoint via `ParadexApiClient.fetch_trades`.

## Scope

**In scope**

- `cmd_trades` and `register_market_parsers` in src/paradex/cmd_markets.py, registered from src/paradex/cli.py so cli.py stays under its 800-line cap.
- Re-export `cmd_trades` on src/paradex/cli.py to keep the facade consistent.
- Optional time-range parsing (`--start`, `--end`, optional `--days N` lookback when `--start` is omitted) and `--limit` (defaulting to 50, paginated via `_paginate()`).
- Omit `start_at` when neither `--start` nor `--days` is supplied so quiet markets still return the most recent trades.
- Table output (`TIME`, `ID`, `MARKET`, `SIDE`, `PRICE`, `SIZE`, `TYPE`) and raw `--json` output.
- Reject `--start >= --end`, non-positive `--days`, `--start` combined with `--days`, and non-positive `--limit` before making a network request.
- Clean empty-result output (exit 0) and explicit error propagation on HTTP/non-JSON/transport failures (exit 1, no cached or `summary` substitute).
- Makefile wrapper `trades MARKET=SYM [DAYS=N] [LIMIT=N]` and help entry in src/paradex/Makefile.
- Command table row in src/paradex/README.md.
- Offline unit, degraded-path, CLI split, Make target, and opt-in live testnet E2E tests.

**Out of scope / non-goals**

- Authenticated account fills (already covered by `fills`).
- WebSocket trade streaming.
- Changes to authentication, credentials, or write guards.

## Open questions

| Question | Resolution |
| --- | --- |
| Default `--limit` value | `50`, fetched via `_paginate()` (matching `fills`, `funding`, and `transfers`). |
| Default time window | None: omit `start_at` unless `--start` or `--days` is passed, so quiet markets still return recent trades. |
| Parser placement | Register `trades` via `register_market_parsers` in src/paradex/cmd_markets.py so cli.py stays under 800 lines. |

## Acceptance criteria

Source tags: `B1`-`B8` = TDD baseline, `PRJ-*` = project-mandatory (from `AGENTS.md`), `X` = elicited from the user.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| tr-1 | Given a mocked public API returning paginated `TradeResult` rows, when `paradex trades BTC-USD-PERP` runs (with no window, `--days N`, or explicit `--start`/`--end`/`--limit`), then it calls `fetch_trades` with required `market`, optional `start_at`/`end_at`, and `page_size`/`cursor`, renders `TIME`, `ID`, `MARKET`, `SIDE`, `PRICE`, `SIZE`, `TYPE`, and outputs raw results under `--json`. | B1, X | `test_trades_table_and_json`, `test_trades_days_lookback`, `test_trades_paginates_with_limit` | pass |
| tr-2 | Given `--start >= --end`, non-positive `--days`, `--start` combined with `--days`, or non-positive `--limit`, when `paradex trades` runs, then it exits non-zero before calling `fetch_trades`. | B3, X | `test_trades_rejects_invalid_args` | pass |
| tr-3 | Given empty `results`, when `paradex trades` runs, then it exits 0 cleanly; given an HTTP, non-JSON, or transport error from `fetch_trades`, then it exits 1 with the error surfaced and no cached or `summary` substitute. | B3, PRJ-degraded | `test_trades_empty_results`, `test_trades_degraded_error` | pass |
| tr-4 | Given src/paradex/cli.py and src/paradex/Makefile, when checked, then cli.py stays under 800 lines, re-exports `cmd_trades`, and `make -C src/paradex -n trades MARKET=BTC-USD-PERP` echoes the expected invocation (including optional `DAYS` and `LIMIT`). | B6, PRJ-exec | `test_cli_is_a_thin_facade_over_command_modules`, `test_make_trades_wrapper` | pass |
| tr-5 | Given `MARKETS_E2E=1`, when `make -C src/paradex e2e` runs, then it executes a live read-only `trades BTC-USD-PERP` query against Paradex testnet. | PRJ-e2e, PRJ-env | `test_trades_on_testnet` | pass |
| suite-1 | Given all changes, when `make -C src/paradex coverage`, `pre-commit`, and `bandit` run, then all suites pass and src/paradex/README.md is updated in quasi-STE (zero em-dashes). | B2, B5, B8 | Full test, coverage, lint, and security run | pass |

## Test plan

- New tests: `tests/paradex/test_trades.py` covering `tr-1`, `tr-2`, `tr-3`, and zero em-dashes in this spec.
- Extended tests: `tests/paradex/test_cli_split.py`, `tests/paradex/test_make_targets.py`, `tests/paradex/test_paradex_e2e.py`.
- Manual/network-gated: `MARKETS_E2E=1` testnet query via `make -C src/paradex e2e`.

## Risks and deferred work

- Testnet perp trades may be sparse; the live test asserts request success and response shape rather than requiring a specific row count.
- `auth keys` (#78) is tracked separately.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| tr-1 | `test_trades_table_and_json`, `test_trades_days_lookback`, `test_trades_paginates_with_limit` passed | pass |
| tr-2 | `test_trades_rejects_invalid_args` (7 parametrized cases) passed | pass |
| tr-3 | `test_trades_empty_results`, `test_trades_degraded_error` passed | pass |
| tr-4 | `test_cli_split.py` (cli.py is 767 lines, under 800) and `test_make_trades_wrapper` passed | pass |
| tr-5 | `MARKETS_E2E=1 pytest tests/paradex/test_paradex_e2e.py -k test_trades_on_testnet` passed in 0.53s | pass |
| suite-1 | `make -C src/paradex coverage`: 396 passed, 11 skipped, 95% total (`cmd_markets.py`: 96%); `pre-commit` and `bandit` passed | pass |

## Build log

- 2026-12-23: Spec created on branch `feat/issue-77-trades`.
- 2026-12-23: Added failing tests first, implemented `cmd_trades` and `register_market_parsers` in `cmd_markets.py`, re-exported from `cli.py` (767 lines), added Makefile wrapper and README entry. All unit, degraded-path, live testnet E2E, bandit, and pre-commit checks passed on the first run.
