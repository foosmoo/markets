# Spec: SDK-backed margin and fee preview in order plan

- **Slug:** order-margin-preview
- **Project:** paradex
- **Date:** 2026-12-27
- **Status:** done

## Request

Add SDK-backed Initial Margin Requirement (IMR), Maintenance Margin Requirement (MMR), post-trade free collateral, fee estimates, and limit-price distance from mid in basis points (bps) to `paradex order plan` and `paradex order modify --dry-run`. Use `paradex_py.margin` and the symbol-batched v2 market endpoints from paradex-py 0.12.0. Keep live `order place` and live `order modify` free of preview fan-out calls, and surface unsupported or degraded states explicitly instead of falling back silently or substituting zeroed numbers.

## Scope

**In scope**

- Pure calculation module src/paradex/margin.py (no network I/O) wrapping `paradex_py.margin`, `paradex_py.api.markets_v2.expand_markets_v2`, v2 summary `underlyings` merging, post-fill position netting, mode-aware limit fee estimates, and signed limit-vs-mid bps calculation.
- Always-on margin and fee preview in `paradex order plan` and `paradex order modify --dry-run`, orchestrated in src/paradex/cmd_orders.py.
- Optional `--margin-mode {auto,cross,portfolio}` flag on `order plan` (default `auto`) and `order modify` (rejected with exit code 1 when `--dry-run` is omitted).
- Makefile wrapper support (`MARGIN_MODE=auto|cross|portfolio`) on `order-plan` and `order-modify` in src/paradex/Makefile.
- Explicit `margin_status` (`ok`, `unsupported`, `unavailable`) and `fee_status` (`ok`, `unavailable`) payloads with `null` numeric values when unavailable or unsupported.
- Degraded-path handling matching `bbo_status`: preview failures stay non-blocking (exit code 0) with explicit error strings, no silent Portfolio Margin (PM) to Cross Margin (XM) fallback, and no invented `0.0` or `0.0005` defaults.
- Extended shared test doubles in tests/paradex/fakes.py, new offline suite in tests/paradex/test_margin_preview.py, contract updates in tests/paradex/test_cli_split.py and tests/paradex/test_make_targets.py, and opt-in live testnet test in tests/paradex/test_paradex_e2e.py.
- Quasi-STE documentation updates (zero em-dashes) in src/paradex/README.md, docs/paradex/upstream-comparison.md, and docs/runbooks/paradex-e2e.md.

**Out of scope / non-goals**

- Running margin or fee fan-out requests during live `order place` or live `order modify` (without `--dry-run`).
- Walking `GET /v1/orderbook` depth for multi-level VWAP slippage.
- Simulating multi-underlying Portfolio Margin or isolated-margin formulas not implemented in `paradex_py.margin`.

## Open questions

| Question | Resolution |
| --- | --- |
| Package version | PR #104 already merged `paradex-py==0.12.0` onto `develop`; use it directly with v2 market and summary symbol batching. |
| Module layout | Place pure calculation helpers in a dedicated src/paradex/margin.py module. |
| Command surface | Always-on in `order plan` and `order modify --dry-run`; skip on live `order place` and live `order modify`. |
| Methodology resolution | Auto-detect from `GET /v1/account/margin` with optional `--margin-mode {auto,cross,portfolio}` override and no silent fallback. |
| After-state model | Simulate the post-fill net position, dropping `order_id` from open orders first on `order modify --dry-run` so PM fee provisions and open orders are never double-counted. |
| Fee and slippage | Mode-aware (`interactive` vs `pro`) maker/taker fee from limit price vs Best Bid and Offer (BBO), `account/info` tiers, `fee_config`, and option fee caps or floors; report signed `limit_vs_mid_bps` from already-fetched BBO with no orderbook call. |

## Validated live Paradex wire notes

- `GET /v1/account/info` returns `{"results": [row]}` on live Paradex (unwrap `results[0]` when present, otherwise use the dict directly).
- `isolated_market` on `account/info` is `""` on normal cross-margin accounts, not `null`.
- `GET /v1/account/margin` works with both main signers and subkeys and returns per-market `CROSS` or `ISOLATED` entries; only check `ISOLATED` for active markets (target, open positions, active open orders).
- Dated option maker rates can be negative rebates with `fee_cap` and `fee_floor` values in `fee_config`.
- `GET /v2/markets/summary` omits `underlying_price` on dated option rows and provides `underlying_price` and `risk_free_rate` per base asset in `underlyings`.
- On empty accounts under PM, pass `underlying=active_underlying` explicitly to both `before` and `after` `MarginInputs.from_api_responses` calls.

## Acceptance criteria

Source tags: `B1`-`B8` = TDD baseline, `PRJ-*` = project-mandatory (from `AGENTS.md`), `X` = elicited from the user.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| mgn-1 | Given a Cross Margin account (`account/margin` returning `cross_margin`) on a `PERP` or `OPTION` market, when `paradex order plan` runs (human and `--json`), then it batches `/v2/markets` and `/v2/markets/summary` for active symbols, reports `margin_status: "ok"` and `margin_methodology: "cross_margin"`, and outputs exact before, after, and delta IMR and MMR plus `free_collateral_after`. | B1, B6, X | `test_order_plan_cross_margin_perp_and_option` | pass |
| mgn-2 | Given a single-underlying Portfolio Margin account (`account/margin` returning `portfolio_margin`) with live `/system/portfolio-margin-config` and dated option v2 `underlyings`, when `order plan` runs, then it merges v2 `underlying_price` onto option summaries, includes `{BASE}-USD-PERP`, and computes PM before/after IMR, MMR, and portfolio delta without falling back to XM. | B1, B6, X | `test_order_plan_portfolio_margin_with_v2_option_underlyings` | pass |
| mgn-3 | Given an existing open position on the target market (and on `order modify --dry-run`, an existing resting open order `order_id`), when `order plan` or `order modify --dry-run` simulates a same-side addition, partial reduction, flip, or `--reduce-only` close, then `order modify --dry-run` drops `order_id` before netting the post-fill position so neither open orders nor PM `fee_pos` provisions are double-counted, and warns if `free_collateral_after < 0` or `--reduce-only` has no opposing position. | B1, B3, X | `test_post_fill_position_netting_and_modify_dry_run` | pass |
| mgn-4 | Given `--margin-mode cross` or `--margin-mode portfolio`, when `order plan` or `order modify --dry-run` runs, then the override selects that methodology directly; when `--margin-mode` is passed to `order modify` without `--dry-run`, the CLI exits 1 before submitting any modification. | B1, B3, X | `test_margin_mode_override_and_modify_flag_guard` | pass |
| mgn-5 | Given live `order place` or live `order modify` (without `--dry-run`), when executed, then neither command calls `account/margin`, `account/info`, `system/portfolio-margin-config`, `positions`, `orders`, or `balance` for margin simulation. | B1, X | `test_live_place_and_modify_skip_margin_fanout` | pass |
| fee-1 | Given `interactive` versus `pro` credentials and `POST_ONLY`, `IOC`, and passive or crossing `GTC` limit prices, when `order plan` estimates fees and BBO distance, then it classifies maker versus taker from instruction and BBO, applies `interactive_fee` in `interactive` mode and `account/info` or `api_fee` in `pro` mode (including option fee caps and floors on `OPTION` markets), and computes signed `limit_vs_mid_bps` without calling `orderbook`. | B1, PRJ-env, X | `test_mode_aware_limit_fee_and_mid_bps_estimates` | pass |
| deg-1 | Given a `SPOT` market, an existing `SPOT` position, an isolated-margin account or active market config, or a multi-underlying PM portfolio, when `order plan` runs, then `margin_status` is `"unsupported"` with `margin: null` and an explicit reason (never `0.0` and never a silent PM-to-XM fallback). | B3, PRJ-degraded | `test_unsupported_spot_isolated_and_multi_underlying_pm` | pass |
| deg-2 | Given failures or missing fields on `account/margin` (in `auto` mode), `system/portfolio-margin-config` (in PM mode), `positions`, `orders`, `balance`, `account/info`, `bbo`, or missing published `fee_config`, when `order plan` runs, then `margin_status` or `fee_status` degrades to `"unavailable"` with `null` values and explicit error messages, zero invented `0.0` or `0.0005` defaults, and exit code 0. | B3, PRJ-degraded | `test_margin_and_fee_degraded_paths` | pass |
| cli-1 | Given src/paradex/margin.py, src/paradex/cli.py, and src/paradex/Makefile, when contract tests run, then `cli.py` stays under its 800-line facade cap, `paradex.margin` imports cleanly without cycles, `order-plan` and `order-modify` Make targets support `MARGIN_MODE=`, and updated docs pass quasi-STE checks (zero em-dashes). | B6, PRJ-exec, X | `test_cli_split`, `test_make_targets`, `test_margin_preview_docs_and_spec_have_no_em_dashes` | pass |
| e2e-1 | Given `MARKETS_E2E=1` and a stored testnet credential, when `make -C src/paradex e2e` runs, then `order plan` executes against live Paradex testnet `/v2/markets`, `/v2/markets/summary`, and margin/fee endpoints and asserts non-silent `margin_status` and `fee_status` payloads without placing an order. | PRJ-e2e, PRJ-env | `test_order_plan_margin_preview_on_testnet` | pass |
| suite-1 | Given all changes, when `make test`, `make -C src/paradex coverage`, `.venv/bin/pre-commit run --all-files`, and `.venv/bin/bandit -c pyproject.toml -r src -ll` run, then all checks pass with no weakened existing tests. | B2, B5, B8 | Full test, coverage, pre-commit, and bandit run | pass |

## Test plan

- New tests: tests/paradex/test_margin_preview.py covering `mgn-1`..`mgn-5`, `fee-1`, `deg-1`, `deg-2`, and docs em-dash checks.
- Extended tests: tests/paradex/fakes.py, tests/paradex/test_cli_split.py, tests/paradex/test_make_targets.py, and tests/paradex/test_paradex_e2e.py.
- Manual/network-gated: `MARKETS_E2E=1` live testnet query via `make -C src/paradex e2e`.

## Risks and deferred work

- Multi-underlying Portfolio Margin and isolated-margin formulas remain outside `paradex_py.margin` and report `margin_status: "unsupported"`.
- Multi-level orderbook depth VWAP slippage is deferred; previews report signed `limit_vs_mid_bps` from already-fetched BBO instead.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| mgn-1..mgn-5 | `tests/paradex/test_margin_preview.py` (`test_order_plan_cross_margin_perp_and_option`, `test_order_plan_portfolio_margin_with_v2_option_underlyings`, `test_post_fill_position_netting_and_modify_dry_run`, `test_margin_mode_override_and_modify_flag_guard`, `test_live_place_and_modify_skip_margin_fanout`) passed | pass |
| fee-1 | `test_mode_aware_limit_fee_and_mid_bps_estimates` passed | pass |
| deg-1..deg-2 | `test_unsupported_spot_isolated_and_multi_underlying_pm` and `test_margin_and_fee_degraded_paths` passed | pass |
| cli-1 | `test_cli_split.py` (`cli.py` is 769 lines, under 800; `paradex.margin` imports cleanly), `test_make_targets.py`, and `test_margin_preview_docs_and_spec_have_no_em_dashes` passed | pass |
| e2e-1 | `MARKETS_E2E=1 .venv/bin/pytest tests/paradex/test_paradex_e2e.py -k test_order_plan_margin_preview_on_testnet -v`: 1 passed in 5.62s | pass |
| suite-1 | `make test` passed (422, 90, 110, 13, 29, 57 passed across packages); `make -C src/paradex coverage`: 422 passed, 14 skipped, 95% total (`margin.py`: 91%, `cmd_orders.py`: 97%); `pre-commit run --all-files` passed; `bandit -c pyproject.toml -r src -ll` found 0 medium/high issues | pass |

## Build log

- 2026-12-27: Branch `feat/issue-75-order-margin-preview` cut from `develop` (`88d0104`, `paradex-py==0.12.0`). Spec written before test-first implementation.
- 2026-12-27: Extended `tests/paradex/fakes.py` and added failing tests in `test_margin_preview.py`, `test_cli_split.py`, and `test_make_targets.py` (10 expected failures).
- 2026-12-27: Implemented `src/paradex/margin.py`, wired `--margin-mode` and non-blocking margin/fee previews into `src/paradex/cmd_orders.py` (`order plan` and `order modify --dry-run` only), updated `src/paradex/Makefile`, added `test_order_plan_margin_preview_on_testnet`, and updated README, upstream comparison, and runbook docs.
- 2026-12-27: Scoped `evaluate_margin` summaries and markets to active symbols so unrelated extra rows (for example `SPOT` without `delta`) do not break `MarginInputs.from_api_responses`. Verified full offline suite, coverage (95%), live testnet E2E (5.62s), pre-commit (after `ruff-format`), and bandit (0 medium/high findings).
