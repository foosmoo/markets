# Spec: Guarded L2 Fund Moves

- **Slug:** l2-fund-moves
- **Project:** paradex
- **Date:** 2026-12-27
- **Status:** done

## Request

Add guarded Layer 2 (L2) USDC fund moves to src/paradex/ covering `withdraw`, `transfer`, and `paraclear-deposit`. Each verb provides a read-only `plan` preflight with L2 fee estimation and a guarded `submit` that enforces `--allow-mainnet` on mainnet, loads the main Starknet signer from the OS keyring (markets.paradex), verifies account compatibility, signs an InvokeV3 transaction, and polls the Paradex Starknet fullnode RPC for terminal status. Also update `save_credential` so re-importing the main signer for the same account preserves an active valid subkey for trading commands and lets `paradex auth clear signer` run directly after a fund move.

## Scope

**In scope**

- Main-signer credential enforcement and seamless re-import loop: `load_main_credential` checks the OS keyring and refuses scrubbed states, `key_type: none`, or keys resolving via `/onboarding` as `subkey`. `save_credential` (`auth set` without `--subkey` or `--force`) preserves an existing valid active `subkey_public_key` for the same `l2_address`, keeping daily trading on `ParadexSubkey`.
- USDC token resolution by symbol: resolve USDC from `/system/config` `bridged_tokens` where `symbol == "USDC"` (never `bridged_tokens[0]`). Scale Paraclear amounts by `paraclear_decimals` (8) and ERC-20 or bridge amounts by `token.decimals` (6) with exact `Decimal` math. Reject non-positive, `NaN`, infinite, non-numeric, or excess-precision amounts before any RPC call.
- Account contract compatibility: auto-detect Cairo 0 (Argent v0.2/v0.3 proxy) and Cairo 1 (Argent v0.4.0 single-owner and v0.5.0 multi-owner) single-signer Starknet accounts. Check `get_owner_type` and on-chain guardian status, failing loudly for non-Starknet owners (such as EVM EIP-191) or active guardians.
- Read-only `plan` preflight checks:
  - `withdraw`: requires explicit 20-byte `--l1-address`, warns on mismatch with stored `l1_address`, checks Paraclear USDC balance and API `free_collateral`, builds `paraclear.withdraw` plus StarkGate v2 (`initiate_token_withdraw`) or v1 (`initiate_withdraw`), and estimates L2 fee via `prepare_invoke(..., auto_estimate=True)`.
  - `transfer`: requires explicit `--to` L2 address, rejects self-transfer, zero, and malformed addresses, checks Paraclear USDC balance and API `free_collateral`, and estimates the Paraclear `transfer` invoke fee.
  - `paraclear-deposit`: checks L2 ERC-20 USDC wallet balance outside Paraclear, builds `increase_allowance` or `increaseAllowance` plus `paraclear.deposit`, and estimates the L2 invoke fee.
- Guarded `submit` execution: enforces `--allow-mainnet` on mainnet before keyring or network access, runs the full `plan` preflight, signs `InvokeV3` with the main Starknet signer, submits via authenticated Paradex Starknet fullnode RPC, retries transient `-32603` internal RPC lag during status polling, exits 0 with the L2 tx hash and a `paradex auth clear signer` reminder on `SUCCEEDED` (plus the app.paradex.trade Stage-2 L1 claim reminder on `withdraw submit`), and exits 1 with `failure_reason` on `REVERTED`.
- CLI and Makefile surface: src/paradex/funds.py, src/paradex/cmd_funds.py, `register_fund_parsers` registered in src/paradex/cli.py (keeping cli.py under 800 lines), and 6 Make wrappers in src/paradex/Makefile (`withdraw-plan`, `withdraw-submit`, `transfer-plan`, `transfer-submit`, `paraclear-deposit-plan`, `paraclear-deposit-submit`).
- Documentation updates in quasi-STE (zero em-dashes): src/paradex/README.md, docs/paradex/key-management.md, docs/paradex/upstream-comparison.md, and docs/runbooks/paradex-e2e.md.

**Out of scope / non-goals**

- Holding or accepting Ethereum L1 private keys (`--l1-key`) or signing for EVM-native EIP-191 accounts.
- Offline guardian multisig JSON export, sign, and submit flows.
- Non-USDC assets.
- Stage-2 Ethereum L1 bridge `withdraw(...)` claim execution (tracked in issue #84).
- Account-contract administration (`change-guardian`, `change-signer`, `escape-guardian`).

## Open questions

| Question | Resolution |
| --- | --- |
| Branch and spec path | Sync `develop` to `origin/develop`, cut `feat/issue-79-l2-fund-moves`, and write this spec at docs/specs/paradex/l2-fund-moves.md. |
| Makefile variables | Reuse `L1=0x...`, `AMOUNT=N`, and `ALLOW_MAINNET=1` matching existing targets, and add `TO=0x...` for `transfer-plan` and `transfer-submit`. |
| Live testnet submit gate | Run the three read-only live testnet `plan` checks under `MARKETS_E2E=1`. Gate any live testnet `submit` behind `PARADEX_E2E_FUND_SUBMIT=1` so default E2E runs never move funds. |

## Acceptance criteria

Prefixes: `guard-*` mainnet write guard, `cred-*` main-signer enforcement and re-import preservation, `token-*` USDC resolution and scaling, `acct-*` Starknet account detection, `plan-*` preflight checks and blocking, `submit-*` signing and polling, `deg-*` degraded paths, `cli-*` CLI/Makefile/docs contracts, `e2e-*` live testnet checks, `suite-*` full verification.

Source tags: `B1`-`B8` = TDD baseline, `PRJ-*` = project-mandatory (from AGENTS.md), `X` = elicited from the user.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| guard-1 | Given `--env mainnet` without `--allow-mainnet`, when `withdraw submit`, `transfer submit`, or `paraclear-deposit submit` runs, then it exits 1 naming `--allow-mainnet` before reading keyring secrets or making network calls; `plan` subcommands and `--env testnet` never require `--allow-mainnet`. | B3, PRJ-env, X | `test_fund_submit_commands_enforce_mainnet_write_guard` | pass |
| cred-1 | Given an active subkey with the main signer scrubbed (default after `auth subkey create` or via `auth clear signer`), a `key_type: none` state (after `auth clear signer --force`), or a stored main key resolving via `/onboarding` as `subkey`, when any `withdraw`, `transfer`, or `paraclear-deposit` command runs, then it fails with exit code 1 explaining that outbound L2 fund moves require the main L2 signer via `paradex auth set`, and never prints private key material. | B3, PRJ-secrets, X | `test_fund_commands_reject_subkey_only_or_scrubbed_main_signer` | pass |
| cred-2 | Given an environment with an active subkey in the OS keyring whose main signer was scrubbed, when `auth set --address <same_l2>` re-imports the main signer (with optional `--check`), then the main signer is stored in the OS keyring (and verified if `--check` is passed) while `subkey_public_key` remains active for trading commands, so `auth clear signer` succeeds immediately after a fund move without calling `auth subkey use`. | B1, B3, PRJ-secrets, X | `test_auth_set_same_account_preserves_active_subkey_for_clear_signer` | pass |
| token-1 | Given `/system/config` where `bridged_tokens[0]` is `ETH` and `USDC` appears later, when token resolution runs, then it selects the `symbol == "USDC"` entry, converts human amounts exactly to `paraclear_decimals` (8) and `token.decimals` (6), and rejects `<= 0`, `NaN`, or excess-precision amounts (more than 6 decimal places) before any RPC call. | B1, B3, X | `test_usdc_resolution_ignores_bridged_tokens_order_and_validates_precision` | pass |
| acct-1 | Given a deployed Starknet account contract, when account inspection runs against Cairo 0, Cairo 1 v0.4.0 single-owner, and Cairo 1 v0.5.0 multi-owner contracts without guardians, then each is detected and accepted; when a non-zero guardian is present or the owner is an EVM EIP-191 signer, it fails loudly with a clear unsupported-account error. | B1, B3, X | `test_account_detection_supports_cairo0_and_cairo1_and_rejects_guardian_or_evm` | pass |
| plan-1 | Given valid inputs and sufficient balance or free collateral, when `withdraw plan --l1-address 0x... --amount N` runs, then it requires explicit `--l1-address`, validates the 20-byte Ethereum address, builds `paraclear.withdraw` plus StarkGate v2 (`initiate_token_withdraw`) or v1 (`initiate_withdraw`) calls based on L2 bridge version, estimates L2 fee without submitting, warns if `--l1-address` differs from stored `l1_address`, and outputs human and `--json` previews. | B1, B6, X | `test_withdraw_plan_builds_v1_and_v2_bridge_calls_and_warns_on_l1_mismatch` | pass |
| plan-2 | Given valid inputs and sufficient balance or free collateral, when `transfer plan --to 0x... --amount N` and `paraclear-deposit plan --amount N` run, then `transfer plan` validates `--to` (rejecting self-transfer and malformed L2 addresses) and estimates the Paraclear L2 transfer invoke, and `paraclear-deposit plan` inspects L2 ERC-20 USDC balance (`increase_allowance` or `increaseAllowance` plus `paraclear.deposit`) without submitting. | B1, B3, B6, X | `test_transfer_plan_and_paraclear_deposit_plan_validate_and_estimate` | pass |
| plan-3 | Given an amount exceeding Paraclear USDC balance or API `free_collateral` (for `withdraw` or `transfer`) or L2 wallet USDC balance (for `paraclear-deposit`), when `plan` or `submit` runs, then it reports the shortfall and exits 1 without preparing or sending an invoke transaction. | B3, X | `test_fund_commands_block_on_insufficient_balance_or_free_collateral` | pass |
| submit-1 | Given an unblocked plan, when `withdraw submit`, `transfer submit`, or `paraclear-deposit submit` runs, then it signs the prepared `InvokeV3`, submits it to the Starknet fullnode RPC, retries transient `-32603` status lag during polling, exits 0 with the L2 tx hash and a `paradex auth clear signer` reminder on `SUCCEEDED` (plus the app.paradex.trade Stage-2 claim reminder on `withdraw submit`), and exits 1 surfacing `failure_reason` on `REVERTED`. | B1, B3, B4, X | `test_fund_submit_signs_polls_tx_status_and_handles_revert` | pass |
| deg-1 | Given Starknet fullnode RPC errors or timeouts, proxy-ABI `method not allowed` fallback on Cairo 1 contracts, missing `USDC` in `bridged_tokens`, non-JSON REST responses, or unavailable OS keyring, when any fund command runs, then it fails loudly with exit code 1 and zero silent fallback or substitute values. | B3, PRJ-degraded | `test_fund_commands_degraded_rpc_abi_config_and_keyring_failures` | pass |
| cli-1 | Given src/paradex/cli.py, src/paradex/Makefile, and console-script subprocess execution, when invoked, then `register_fund_parsers` keeps cli.py under 800 lines, all 6 subcommands and 6 Make targets (`withdraw-plan`, `withdraw-submit`, `transfer-plan`, `transfer-submit`, `paraclear-deposit-plan`, `paraclear-deposit-submit`) enforce required arguments and global flags (`--env`, `--json`, `--timeout`), and docs are updated in quasi-STE (zero em-dashes) with all runbook Make commands passing `make -n`. | B6, PRJ-exec, X | `test_cli_split`, `test_make_targets`, `test_cli_subprocess`, `test_docs_contract` | pass |
| e2e-1 | Given `MARKETS_E2E=1` and a stored testnet main credential, when `make -C src/paradex e2e` runs, then it executes live testnet `withdraw plan`, `transfer plan`, and `paraclear-deposit plan` against Paradex testnet REST plus Starknet fullnode RPC without moving funds, and runs live testnet submission only when explicitly opted in via `PARADEX_E2E_FUND_SUBMIT=1`. | PRJ-e2e, PRJ-env, X | `test_fund_plans_on_testnet` | pass |
| suite-1 | Given all changes, when `make test`, `make -C src/paradex coverage`, `.venv/bin/pre-commit run --all-files`, and `.venv/bin/bandit -c pyproject.toml -r src -ll` run, then all suites pass with no weakened existing tests. | B2, B5, B8 | Full project test, coverage, pre-commit, and bandit run | pass |

## Test plan

- New tests: tests/paradex/test_funds.py covering `guard-1` through `deg-1` and `test_docs_contract`.
- Extended tests: tests/paradex/fakes.py (`FakeStarknetRpc` and `FakeServer` `/rpc` routing), tests/paradex/test_cli_split.py, tests/paradex/test_make_targets.py, tests/paradex/test_cli_subprocess.py, and tests/paradex/test_paradex_subkeys.py (update guarded write count text assertion from nine to twelve).
- Manual/network-gated: `MARKETS_E2E=1` live testnet `plan` checks via `test_fund_plans_on_testnet`, plus `PARADEX_E2E_FUND_SUBMIT=1` opt-in submission test.

## Risks and deferred work

- Stage-2 Ethereum L1 bridge `withdraw(...)` claim execution is tracked separately in issue #84. Users complete Stage 2 in app.paradex.trade after Starknet L1 finality.
- Offline guardian multisig signing flows and EVM EIP-191 account signing remain outside this tool.
- `starknet_py` 0.30.0 checks `res["result"]` before checking JSON-RPC errors inside `_warn_if_incompatible_rpc_version`. Setting `_is_spec_version_verified = True` avoids that extra round-trip and ensures RPC errors surface cleanly as `FundError`.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| guard-1 | `test_fund_submit_commands_enforce_mainnet_write_guard` passed | pass |
| cred-1 | `test_fund_commands_reject_subkey_only_or_scrubbed_main_signer` passed | pass |
| cred-2 | `test_auth_set_same_account_preserves_active_subkey_for_clear_signer` passed | pass |
| token-1 | `test_usdc_resolution_ignores_bridged_tokens_order_and_validates_precision` passed | pass |
| acct-1 | `test_account_detection_supports_cairo0_and_cairo1_and_rejects_guardian_or_evm` (cairo0, cairo1, cairo1_multiowner) passed | pass |
| plan-1 | `test_withdraw_plan_builds_v1_and_v2_bridge_calls_and_warns_on_l1_mismatch` passed | pass |
| plan-2 | `test_transfer_plan_and_paraclear_deposit_plan_validate_and_estimate` passed | pass |
| plan-3 | `test_fund_commands_block_on_insufficient_balance_or_free_collateral` passed | pass |
| submit-1 | `test_fund_submit_signs_polls_tx_status_and_handles_revert` passed | pass |
| deg-1 | `test_fund_commands_degraded_rpc_abi_config_and_keyring_failures` and `test_fund_helpers_and_edge_cases` passed | pass |
| cli-1 | `test_cli_split.py` (`cli.py` is 780 lines, under 800), `test_make_targets.py`, `test_cli_subprocess.py`, `test_docs_contract`, and `test_subkey_docs_and_spec_follow_contract` passed | pass |
| e2e-1 | `MARKETS_E2E=1 .venv/bin/pytest tests/paradex/test_paradex_e2e.py -k test_fund_plans_on_testnet -v`: 1 passed in 66.46s (`test_fund_submit_on_testnet` stays opt-in via `PARADEX_E2E_FUND_SUBMIT=1`) | pass |
| suite-1 | `make test` passed (438, 90, 110, 13, 29, 57 passed across packages); `make -C src/paradex coverage`: 437 passed, 16 skipped, 94% total (`cmd_funds.py`: 99%, `funds.py`: 91% after `test_fund_helpers_and_edge_cases`); `pre-commit run --all-files` passed; `bandit -c pyproject.toml -r src -ll` found 0 medium/high issues | pass |

## Build log

- 2026-12-27: Synced `develop` to `origin/develop`, cut `feat/issue-79-l2-fund-moves`, and wrote this specification before writing tests or production code.
- 2026-12-27: Phase 3 (Red): extended `tests/paradex/fakes.py` with `FakeStarknetRpc` and `/rpc` routing in `FakeServer`; added `tests/paradex/test_funds.py`, updated `test_cli_split.py`, `test_make_targets.py`, and `test_cli_subprocess.py` (17 expected failures, 19 passed).
- 2026-12-27: Phase 4 (Green): updated `src/paradex/credentials.py` (`load_main_credential` purpose arg and `save_credential` preserving valid active `subkey_public_key` for the same account) and `src/paradex/cmd_auth.py`; added `src/paradex/funds.py` and `src/paradex/cmd_funds.py`; wired `register_fund_parsers` into `src/paradex/cli.py` (780 lines); added 6 Make wrappers in `src/paradex/Makefile`.
- 2026-12-27: Caught and fixed two real Starknet ABI edge cases during offline testing: `_unwrap_int` now handles Cairo 0 `balanceOf` `.balance` responses (and single-int mappings), and `initiate_withdraw` inspects the ABI input type to pass `EthAddress` struct or bare felt.
- 2026-12-27: Added `test_fund_plans_on_testnet` and opt-in `test_fund_submit_on_testnet` to `tests/paradex/test_paradex_e2e.py`; updated README, key-management, upstream-comparison, and runbook docs in quasi-STE (zero em-dashes); updated guarded write command count assertion in `test_paradex_subkeys.py`.
- 2026-12-27: Phase 5 verification passed: `make test`, `make -C src/paradex coverage` (`funds.py` 91%, `cmd_funds.py` 99%, package 94%), live testnet E2E (`test_fund_plans_on_testnet` passed in 66.46s), `pre-commit run --all-files` (after `ruff format`), and `bandit -c pyproject.toml -r src -ll` (0 medium/high issues).
- 2026-12-27: First live testnet `withdraw submit` (0.01 USDC) succeeded on-chain, but the CLI exited 1. The fullnode answered the first status poll with code 29 (Transaction hash not found) before indexing the tx, and only `-32603` was retried. Added `test_fund_submit_retries_tx_not_found_status_lag` (red first), then treated code 29 as transient status lag in `_wait_for_tx`. Full paradex suite: 439 passed, 16 skipped.
