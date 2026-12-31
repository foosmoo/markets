# Spec: Paraclear full-balance sweep and deposit status detection

- **Slug:** paraclear-sweep-and-status
- **Project:** paradex
- **Date:** 2026-12-31
- **Status:** done

## Request

Add a full-balance `--all` sweep mode to `paraclear-deposit` so users can recover stranded Layer 2 (L2) ERC-20 USDC balances without entering an exact amount. Update `deposit status` to probe the L2 wallet USDC balance when a `DEPOSIT` transfer shows status `AVAILABLE`, surfacing a recovery hint only when funds actually sit outside Paraclear. Update the stale notes in src/paradex/README.md and docs/runbooks/paradex-e2e.md that tell users stuck `AVAILABLE` deposits always require operator intervention.

Context from live mainnet recovery on 2026-12-31: running `paraclear-deposit submit --amount 10 --allow-mainnet` swept the stranded 10 USDC from the L2 Starknet wallet into Paraclear (`tx_hash` `0x3c22b3335351a44bde5cdc1a3136d9a5d29bf77bffafb5ad3e7f4285789433f`, execution `SUCCEEDED`, finality `PRE_CONFIRMED`). The Paraclear USDC balance increased from 2.100000 to 12.100000 (`account_value` 12.0977 USDC). The historical 2026-11-21 10.0000 USDC row in `transfers` remained `AVAILABLE` after the sweep, so `deposit status` must check live L2 wallet USDC rather than treating `AVAILABLE` alone as stranded.

## Scope

**In scope**

- Add mutually exclusive `--amount` and `--all` flags on `paraclear-deposit plan` and `paraclear-deposit submit` in src/paradex/cmd_funds.py. Add `ALL=1` support to `paraclear-deposit-plan` and `paraclear-deposit-submit` in src/paradex/Makefile.
- Add `sweep_all=True` handling to `execute_fund_move` in src/paradex/funds.py. Read the L2 ERC-20 USDC balance (`balance_of` or `balanceOf`) on Starknet. Sweep the exact `wallet_balance_units` when positive. Block cleanly with exit code 1 (`no L2 wallet USDC balance to sweep (have 0 USDC)`) without building or submitting an invoke transaction when the balance is zero.
- Add a read-only `read_l2_wallet_usdc_balance` helper in src/paradex/funds.py and call it from `cmd_deposit_status` in src/paradex/cmd_deposit.py. Trigger the probe only when `transfers` contains at least one `DEPOSIT` row with status `AVAILABLE` and system config provides `starknet_fullnode_rpc_url` and USDC `l2_token_address` (from `client.config` or a public config fetch, without adding extra calls to the authenticated REST client).
- Report L2 wallet probe outcomes explicitly in `deposit status`:
  - When balance is greater than zero, print `l2 wallet usdc` as `<N> USDC (outside Paraclear)` and print a `recovery` line pointing to `paradex --env <env> paraclear-deposit plan --all`. Populate `data["l2_wallet_usdc"]` with `status: "ok"`, `balance`, and `units`.
  - When balance is zero, print `l2 wallet usdc` as `0 USDC` with no recovery hint.
  - When the Starknet RPC call fails, times out, or cannot run, print `l2 note` with `L2 wallet USDC balance unavailable: <error>` and set `data["l2_wallet_usdc"]` to `{"status": "unavailable", "balance": None, "units": None, "error": ...}`. Never substitute zero for a failed probe.
- Update src/paradex/README.md and docs/runbooks/paradex-e2e.md in quasi-STE with zero em-dashes:
  - Document `--all` and `ALL=1` on `paraclear-deposit`.
  - Document the L2 wallet USDC probe in `deposit status`.
  - Replace stale notes saying stuck `AVAILABLE` deposits always require operator intervention. Clarify that plain StarkGate deposits minted to the L2 account wallet outside Paraclear are recovered self-service via `paraclear-deposit`, whereas bridge-stuck messages that never minted on L2 still cannot use `depositCancelRequest`.

**Out of scope / non-goals**

- Sweeping non-USDC tokens on L2.
- Exposing `paraclear-deposit` on the normal L1-to-L2 deposit command path (`deposit plan` or `deposit page`).
- Executing `paraclear-deposit` with a trade-only subkey. On-chain L2 invokes still require the main L2 signer.

## Decision register

| ID | Question | Resolution |
| --- | --- | --- |
| D1 | Should `deposit status` probe L2 wallet USDC on every call? | No. Probe only when `transfers` contains a `DEPOSIT` with status `AVAILABLE` and system config provides `starknet_fullnode_rpc_url` and USDC `l2_token_address`. |
| D2 | Does an `AVAILABLE` row disappear or change to `COMPLETED` after `paraclear-deposit`? | No. Observed live on mainnet on 2026-12-31: the 2026-11-21 10.0000 USDC row remained `AVAILABLE` after the sweep credited Paraclear. Checking live L2 wallet USDC prevents false recovery hints. |
| D3 | What happens when `--all` runs against a zero L2 wallet USDC balance? | Block cleanly with exit code 1 (`BLOCKED  no L2 wallet USDC balance to sweep (have 0 USDC)`) without building or submitting an invoke transaction. |
| D4 | How should `paraclear-deposit` behave in future agent workflows? | Keep it off the normal deposit path. Only surface it as an explicit recovery action when L2 wallet USDC is stranded outside Paraclear. |

## Acceptance criteria

Prefixes: `guard-*` mainnet write guard, `sweep-*` full-balance sweep behavior, `status-*` deposit status L2 probe, `deg-*` degraded paths, `cli-*` Makefile, CLI, and docs contracts, `e2e-*` live testnet verification, `suite-*` full verification.

Source tags: B1 to B8 are the TDD baseline, PRJ-* are project-mandatory rules from AGENTS.md, D1 to D4 are entries in the Decision register, and X marks criteria elicited from the user.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| guard-1 | Given `--env mainnet` without `--allow-mainnet`, when `paraclear-deposit submit --all` runs, then it exits 1 naming `--allow-mainnet` before reading keyring secrets or making network calls; `paraclear-deposit plan --all` and `--env testnet` never require `--allow-mainnet`. | B3, PRJ-env, X | `test_paraclear_deposit_all_enforces_mainnet_guard_and_exclusivity` | pass |
| sweep-1 | Given a positive L2 ERC-20 USDC wallet balance (including fractional 6-decimal dust such as 10.123456 USDC), when `paraclear-deposit plan --all` or `paraclear-deposit submit --all` runs, then it resolves exact `token_units` (10123456) and `paraclear_units` (1012345600), estimates or submits `increase_allowance` or `increaseAllowance` plus `paraclear.deposit`, and rejects passing both `--amount` and `--all` or neither. | B1, B6, X | `test_paraclear_deposit_all_plans_and_submits_exact_wallet_balance` | pass |
| sweep-2 | Given a zero L2 ERC-20 USDC wallet balance (0), when `paraclear-deposit plan --all` or `paraclear-deposit submit --all` runs, then it reports `BLOCKED  no L2 wallet USDC balance to sweep (have 0 USDC)` and exits 1 without calling `prepare_invoke` or submitting a transaction. | B3, D3, X | `test_paraclear_deposit_all_blocks_when_wallet_balance_is_zero` | pass |
| status-1 | Given `deposit status` with at least one `DEPOSIT` transfer in status `AVAILABLE` and a configured Starknet fullnode RPC, when L2 wallet USDC balance is positive, then `deposit status` prints `l2 wallet usdc` and the `paraclear-deposit plan --all` recovery hint and populates `data["l2_wallet_usdc"]` (`status: "ok"`, `balance`, `units`); when L2 wallet USDC balance is zero (already swept) or no `AVAILABLE` deposit exists, it prints no false recovery hint. | B1, B6, D1, D2, X | `test_deposit_status_surfaces_stranded_l2_wallet_usdc_and_hint` | pass |
| deg-1 | Given `deposit status` with an `AVAILABLE` deposit when the Starknet fullnode RPC errors, times out, or rejects subkey signing, when `deposit status` runs, then it exits 0 keeping REST and L1 output intact, prints `l2 note` explaining that L2 wallet USDC balance is unavailable, and sets `data["l2_wallet_usdc"]` to `status: "unavailable"` with `balance: None` rather than 0. | B3, PRJ-degraded | `test_deposit_status_reports_degraded_l2_wallet_probe_without_zeroing` | pass |
| cli-1 | Given src/paradex/Makefile (`paraclear-deposit-plan` and `paraclear-deposit-submit` supporting `AMOUNT=N` or `ALL=1`), console-script subprocess execution, src/paradex/README.md, and docs/runbooks/paradex-e2e.md, when checked, then `make -n` echoes `--all` for `ALL=1` and fails if both or neither of `AMOUNT` and `ALL` are set, cli.py stays under 800 lines, and updated docs contain zero em-dashes and accurately describe self-service `AVAILABLE` recovery via `paraclear-deposit`. | B6, PRJ-exec, X | `test_make_targets`, `test_cli_subprocess`, `test_docs_contract` | pass |
| e2e-1 | Given `MARKETS_E2E=1` and a stored testnet main credential, when `test_fund_plans_on_testnet` runs, then `paraclear-deposit plan --all` executes live against Paradex testnet REST and Starknet fullnode RPC without moving funds (either planning the live balance or exiting 1 with the zero-balance `BLOCKED` message). | PRJ-e2e, PRJ-env | `test_fund_plans_on_testnet` | pass |
| suite-1 | Given all changes, when `make test`, `make -C src/paradex coverage`, `.venv/bin/pre-commit run --all-files`, and `.venv/bin/bandit -c pyproject.toml -r src -ll` run, then all suites pass with no weakened existing tests. | B2, B5, B8 | Full project test, coverage, pre-commit, and bandit run | pass |

## Test plan

- New tests: add `sweep-*`, `guard-1`, `status-1`, and `deg-1` tests in tests/paradex/test_funds.py using `FakeServer` and `FakeStarknetRpc`.
- Extended tests: update tests/paradex/test_make_targets.py for `ALL=1` and mutual exclusivity checks on `paraclear-deposit-plan` and `paraclear-deposit-submit`; update tests/paradex/test_cli_subprocess.py for `--all`; update `test_docs_contract` in tests/paradex/test_funds.py; confirm src/paradex/cli.py stays under 800 lines in tests/paradex/test_cli_split.py.
- Manual/network-gated: extend `test_fund_plans_on_testnet` in tests/paradex/test_paradex_e2e.py under `MARKETS_E2E=1` to run `paraclear-deposit plan --all` read-only on testnet.

## Risks and deferred work

- Mainnet currently has zero registered subkeys (`auth subkey list` returned no results on 2026-12-31). The main L2 signer remains in the OS keyring until a trade-only subkey is created and activated. Do not run `auth clear signer` without a subkey unless removing signing access intentionally.
- Bridge-stuck deposits that never minted ERC-20 tokens to the L2 wallet still cannot be reclaimed with `depositCancelRequest` and require operator help.
- Existing `deposit status` tests that omit `starknet_fullnode_rpc_url` and USDC `l2_token_address` from stub configs will skip the L2 probe cleanly without breaking.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| guard-1 | `test_paraclear_deposit_all_enforces_mainnet_guard_and_exclusivity` passed | pass |
| sweep-1 | `test_paraclear_deposit_all_plans_and_submits_exact_wallet_balance` passed | pass |
| sweep-2 | `test_paraclear_deposit_all_blocks_when_wallet_balance_is_zero` passed | pass |
| status-1 | `test_deposit_status_surfaces_stranded_l2_wallet_usdc_and_hint` passed | pass |
| deg-1 | `test_deposit_status_reports_degraded_l2_wallet_probe_without_zeroing` passed | pass |
| cli-1 | `test_make_fund_move_wrappers`, `test_subprocess_fund_plan_and_submit_over_fake_server`, `test_docs_contract`, and `test_cli_split.py` passed (`cli.py` unchanged at 780 lines) | pass |
| e2e-1 | `MARKETS_E2E=1 .venv/bin/pytest tests/paradex/test_paradex_e2e.py -k test_fund_plans_on_testnet -v`: 1 passed in 87.37s | pass |
| suite-1 | `make test` passed; `make -C src/paradex coverage`: 444 passed, 16 skipped, 95% total (`cmd_funds.py` 99%, `cmd_deposit.py` 93%, `funds.py` 92%); `bandit -c pyproject.toml -r src -ll` reported 0 medium/high issues; `pre-commit run --all-files` passed | pass |

## Build log

- 2026-12-31: Executed live mainnet recovery `paraclear-deposit-submit PARADEX_ENV=mainnet AMOUNT=10 ALLOW_MAINNET=1`. Transaction `0x3c22b3335351a44bde5cdc1a3136d9a5d29bf77bffafb5ad3e7f4285789433f` reached finality `PRE_CONFIRMED` and execution `SUCCEEDED`.
- 2026-12-31: Verified mainnet `balances` (USDC increased from 2.100000 to 12.100000) and `deposit status` (`account_value` 12.0977 USDC; the 2026-11-21 10.0000 USDC transfer row stayed `AVAILABLE`).
- 2026-12-31: Fast-forwarded develop to origin/develop (ad91ade, including merged PR #106) and cut feat/paraclear-sweep-and-status.
- 2026-12-31: Transitioned Open questions to Decision register (D1 to D4) and got spec approval.
- 2026-12-31: Phase 3 (Red): added failing tests in tests/paradex/test_funds.py, tests/paradex/test_make_targets.py, tests/paradex/test_cli_subprocess.py, and tests/paradex/test_paradex_e2e.py (8 targeted failures confirmed).
- 2026-12-31: Phase 4 (Green): added `read_l2_wallet_usdc_balance` and `sweep_all` in src/paradex/funds.py; mutually exclusive `--amount` / `--all` in src/paradex/cmd_funds.py; conditional L2 wallet USDC probe in src/paradex/cmd_deposit.py; `ALL=1` GNU Make guards in src/paradex/Makefile; updated src/paradex/README.md and docs/runbooks/paradex-e2e.md in quasi-STE with zero em-dashes.
- 2026-12-31: Phase 5 verification passed: `make test`, `make -C src/paradex coverage` (95% total), `test_fund_plans_on_testnet` live testnet E2E (87.37s), `bandit -c pyproject.toml -r src -ll` (0 medium/high issues).
