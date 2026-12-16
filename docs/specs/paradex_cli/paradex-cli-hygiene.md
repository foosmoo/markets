# Spec: Paradex CLI Bridge Probe Fee and Documentation Hygiene

- **Slug:** paradex-cli-hygiene
- **Project:** paradex-cli (PR 1a of 2 for Track 1; PR 1b splits `cli.py`)
- **Date:** 2026-12-13
- **Status:** done

## Request

The `deposit check` command in `src/paradex_cli/bridge.py` still simulates deposits using a fixed `0.0002` ETH **message fee** (the ETH fee sent to cover L1-to-L2 message delivery to **Paraclear**, Paradex's L2 clearing contract). It should instead compute the dynamic `DEPOSIT_FEE_GAS * gas_price` fee already used by `src/paradex_cli/deposit.py`. At the same time, `README.md`, `docs/runbooks/paradex-e2e.md`, `src/paradex_cli/cli.py`, and `tests/paradex_cli/test_paradex_e2e.py` contain stale `"Read-only"` labels, a broken `make` flag (`--market`), misplaced Paradex notes under `rebalance-arb`, contradictory `order modify` statements, and pre-STE (Simplified Technical English) prose. This change fixes the probe fee, corrects the stale documentation and help text, and prepares the package for the `cli.py` split in PR 1b.

## Scope

**In scope**

- `src/paradex_cli/bridge.py`: `_simulate` and `bridge_health` accept an optional `msg_fee_wei: int | None = None` parameter. When `sender` is given and `msg_fee_wei` is `None`, `bridge_health` computes `default_msg_fee_wei(rpc.fee_data().gas_price_wei)` from `paradex_cli.deposit`. It uses that fee for both the ETH affordability check (against the **gas buffer**, the `GAS_BUFFER_WEI` headroom reserved for transaction gas) and the `estimate_gas` call value. When `sender` is `None`, `rpc.fee_data()` is not called. If `rpc.fee_data()` raises `RpcError`, the error propagates without a silent fallback.
- `src/paradex_cli/deposit.py` and `src/paradex_cli/bridge.py`: remove the unused `DEFAULT_MSG_FEE_ETH` constant and drop it from `deposit.__all__`.
- `src/paradex_cli/cli.py` (module docstring and `build_parser` description) and `tests/paradex_cli/test_paradex_e2e.py` (module docstring): replace stale `"Read-only"` and `"Every testnet book is empty"` text with accurate descriptions.
- `docs/runbooks/paradex-e2e.md`: change `make -C src/paradex_cli markets --market BTC-USD-PERP` to `make -C src/paradex_cli markets MARKET=BTC-USD-PERP`, and rewrite the runbook in quasi-STE with zero em-dashes.
- `README.md`: update the opening tool count from four to five, move Paradex's `"Testing lessons and known gaps"` block out of `## rebalance-arb` into `## paradex-cli`, update stale `PARADEX_E2E=1` references to `MARKETS_E2E=1`, include `order modify` in `--allow-mainnet` guarded-write lists, remove the contradictory `"order modify is not implemented"` bullet, and rewrite the `## paradex-cli` section in quasi-STE with zero em-dashes while keeping all phrases pinned by existing `test_readme_*` contract tests.

**Out of scope / non-goals**

- Splitting `src/paradex_cli/cli.py` into submodules (deferred to PR 1b immediately after PR 1a, keeping `cli.py` as the re-export and monkeypatch facade).
- Moving secrets to the OS keyring or adding subkey/token commands (Track 2).
- Adding new order execution commands, flags, or `--json` payload changes (Track 3).
- Modifying non-Paradex sections of `README.md` (beyond the line-3 tool count and relocating the misplaced Paradex testing block out of `## rebalance-arb`).

## Open questions

| Question | Resolution |
| --- | --- |
| How should the `cli.py` split be packaged? | Two small PRs: PR 1a ships the fee fix and doc/help hygiene; PR 1b ships the pure `cli.py` split. |
| How should PR 1b handle `monkeypatch.setattr(cli, ...)` in `test_paradex_cli.py`? | Keep `cli.py` as the re-export and seam facade so all existing tests pass untouched. |
| How should `bridge.py` handle dynamic fees, RPC failures, and `DEFAULT_MSG_FEE_ETH`? | Update `test_paradex_bridge.py` (`FakeRpc.fee_data()` and `test_probe_amount_units_respect_decimals`) to the dynamic fee, propagate `RpcError` without silent fallback, and remove unused `DEFAULT_MSG_FEE_ETH`. |
| How far should the quasi-STE cleanup go? | Rewrite both `docs/runbooks/paradex-e2e.md` and the `## paradex-cli` section of `README.md` in quasi-STE, preserving all `test_readme_*` contract tokens. |
| Where should this spec live? | Write `docs/specs/paradex-cli-hygiene.md` on `fix/paradex-cli-hygiene` and commit it with the PR. |

## Acceptance criteria

Prefixes: `bridge-*` bridge probe fee logic, `help-*` CLI help and docstrings, `runbook-*` runbook commands, `doc-*` documentation accuracy and style, `suite-*` full suite and lint checks.

Source tags: `B1`-`B8` = TDD baseline, `PRJ-*` = project-mandatory (`AGENTS.md`), `X` = elicited from the user.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| bridge-1 | Given an RPC reporting a gas price, when `bridge_health` probes a bridge with a `sender` address and no explicit `msg_fee_wei`, then it computes the probe message fee via `default_msg_fee_wei(rpc.fee_data().gas_price_wei)` and passes that fee into the deposit simulation value. | B1, B4, X | `test_probe_amount_units_respect_decimals`, `test_probe_uses_dynamic_message_fee_from_gas_price` | pass |
| bridge-2 | Given a wallet whose ETH balance covers `amount + default_msg_fee_wei(gas_price) + GAS_BUFFER_WEI` at a low gas price (`1` gwei) but is below the old fixed `0.0002` ETH fee plus gas buffer, when `bridge_health` runs, then it simulates the deposit and reports `ok` rather than `insufficient-funds`. | B1, B3, X | `test_low_eth_wallet_passes_affordability_at_low_gas_price` | pass |
| bridge-3 | Given `sender=None`, when `bridge_health` runs, then simulation is `skipped` and `rpc.fee_data()` is not called. | B3, B4 | `test_simulations_are_skipped_without_a_sender` | pass |
| bridge-4 | Given `sender` is provided and `rpc.fee_data()` raises `RpcError`, when `bridge_health` runs, then `RpcError` propagates with no silent fallback fee. | B3, PRJ-degraded, X | `test_bridge_health_propagates_fee_data_rpc_error` | pass |
| bridge-5 | Given `paradex_cli.deposit` and `paradex_cli.bridge`, when imported, then `DEFAULT_MSG_FEE_ETH` is absent. | B6, X | `test_unused_fixed_msg_fee_constant_is_removed` | pass |
| help-1 | Given `paradex-cli --help` and `paradex_cli.cli.__doc__`, when inspected, then neither claims the client is `"read-only"` and both reflect market/account queries, deposit planning, and guarded limit-order execution. | B6, X | `test_cli_help_does_not_claim_read_only` | pass |
| runbook-1 | Given every `make -C src/paradex_cli ...` command in `docs/runbooks/paradex-e2e.md`, when executed with `make -n`, then each command exits `0`. | PRJ-exec, X | `test_paradex_runbook_make_commands_dry_run_cleanly` | pass |
| doc-1 | Given `README.md`, when read, then line 3 names five tools, Paradex testing lessons sit under `## paradex-cli` (not `## rebalance-arb`), `order modify` is listed among `--allow-mainnet` writes with no `"order modify is not implemented"` line, and all four existing `test_readme_*` contract tests pass untouched. | B6, X | `test_readme_paradex_section_has_no_stale_drift` | pass |
| doc-2 | Given `docs/runbooks/paradex-e2e.md`, `docs/specs/paradex-cli-hygiene.md`, and the `## paradex-cli` section of `README.md`, when scanned, then none contain em-dashes (`\u2014`) and prose follows quasi-STE. | X | `test_paradex_docs_contain_no_em_dashes` | pass |
| suite-1 | Given all changes, when `make test`, `make -C src/paradex_cli coverage`, and `.venv/bin/ruff check src tests` run, then all tests pass with no unrelated test weakened and coverage remains ~95%. | B5, B8 | `make test`, `make -C src/paradex_cli coverage`, `ruff` | pass |

**Recorded as not applicable**

- *Secrets*: No credential storage or key handling changes (covered in Track 2).
- *Performance*: `rpc.fee_data()` runs only when `sender` is provided during `bridge_health`. Keeping `fee_data()` inside `bridge_health` leaves existing `FakeChainRpc` tests in `tests/paradex_cli/test_paradex_cli.py` untouched.
- *Environment-specific*: Both `mainnet` and `testnet` bridges compute the message fee as `DEPOSIT_FEE_GAS * gas_price` floored at `MIN_MSG_FEE_WEI`. Opt-in live `deposit check` is already covered by `test_deposit_check_and_plan_are_readonly_live` under `MARKETS_E2E=1`.
- *Idempotency*: `deposit check` performs only read-only JSON-RPC calls.

## Test plan

- `tests/paradex_cli/test_paradex_bridge.py`: update `FakeRpc` with `fee_data()`, update `test_probe_amount_units_respect_decimals` to assert the dynamic fee, update `test_simulations_are_skipped_without_a_sender` to assert `fee_data()` is not called, and add tests for `bridge-1`, `bridge-2`, `bridge-4`, and `bridge-5`.
- `tests/paradex_cli/test_make_targets.py`: add `test_paradex_runbook_make_commands_dry_run_cleanly` (`runbook-1`) to parse and dry-run (`make -n`) every `make -C src/paradex_cli ...` command in `docs/runbooks/paradex-e2e.md`.
- `tests/paradex_cli/test_paradex_cli.py`: add `help-1`, `doc-1`, and `doc-2` tests while keeping all existing `test_readme_*` contract tests passing untouched.
- Offline checks (`suite-1`): `make test`, `make -C src/paradex_cli coverage`, `.venv/bin/ruff check src tests`, and `.venv/bin/ruff format --check src tests`.

## Risks and deferred work

- `src/paradex_cli/cli.py` remains a 2,633-line module in PR 1a; splitting it behind the `cli` facade is queued immediately as PR 1b.
- Existing `test_readme_*` tests in `tests/paradex_cli/test_paradex_cli.py` pin exact substrings (`"mainnet"`, `"prod"`, `"Ethereum"`, `"auth migrate"`, `"--allow-mainnet"`, `"order plan"`, `"order place"`, `"main signer"`, `"order modify"`, `"order-plan"`, `"receipt"`, and `"L1 address"` or `"--l1-address"`). Rewrites must preserve those strings.
- `FakeRpc` in `tests/paradex_cli/test_paradex_bridge.py` must support `fee_data()` so `bridge_health` can resolve dynamic fees without breaking existing probe tests.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| bridge-1..5 | `.venv/bin/pytest tests/paradex_cli/test_paradex_bridge.py tests/paradex_cli/test_paradex_deposit.py -v` (44 passed) | pass |
| help-1 | `.venv/bin/pytest tests/paradex_cli/test_paradex_cli.py -k test_cli_help_does_not_claim_read_only` (1 passed) | pass |
| runbook-1 | `.venv/bin/pytest tests/paradex_cli/test_make_targets.py -v` (6 passed; every `make -C src/paradex_cli` command in `docs/runbooks/paradex-e2e.md` exited 0 under `make -n`) | pass |
| doc-1..2 | `.venv/bin/pytest tests/paradex_cli/test_paradex_cli.py -v` (113 passed; includes all four existing `test_readme_*` tests plus `test_readme_paradex_section_has_no_stale_drift` and `test_paradex_docs_contain_no_em_dashes`) | pass |
| suite-1 | `make test` (500 passed, 10 skipped: paradex_cli 311/6, clients/tvc 90/1, quant/ibp 13/1, quant/rebalance_arb 29/1, quant/risk 57/1); `make -C src/paradex_cli coverage` (95%, 2206 stmts, 117 missed); `.venv/bin/pre-commit run --all-files` passed; `.venv/bin/bandit -c pyproject.toml -r src -ll` (0 medium/high issues) | pass |

## Build log

- Phase 1-2: Scoped Track 1 into two PRs (PR 1a for the `bridge.py` dynamic message fee fix and doc/runbook/help hygiene; PR 1b for the pure `cli.py` split). Cut `fix/paradex-cli-hygiene` from `develop` and approved the spec at the Phase 2 gate.
- Slice 1 (`bridge-1..5`): Added dynamic fee, low-ETH affordability, `RpcError` propagation, and `DEFAULT_MSG_FEE_ETH` removal tests in `tests/paradex_cli/test_paradex_bridge.py` (5 failed red), then updated `src/paradex_cli/bridge.py` and `src/paradex_cli/deposit.py` (44/44 bridge + deposit tests green).
- Slice 2 (`help-1`): Added `test_cli_help_does_not_claim_read_only` (failed red on `"Read-only"`), then updated `src/paradex_cli/cli.py` docstring/description and `tests/paradex_cli/test_paradex_e2e.py` docstring (green).
- Slice 3 (`runbook-1`): Added `test_paradex_runbook_make_commands_dry_run_cleanly` (failed red on `make -C src/paradex_cli markets --market BTC-USD-PERP`), then fixed the flag to `MARKET=BTC-USD-PERP` and rewrote `docs/runbooks/paradex-e2e.md` in quasi-STE (6/6 make-target tests green).
- Slice 4 (`doc-1..2`): Added `test_readme_paradex_section_has_no_stale_drift` and `test_paradex_docs_contain_no_em_dashes` (failed red), then updated `README.md` tool count, relocated Paradex notes out of `rebalance-arb`, removed stale `order modify` / `PARADEX_E2E=1` text, and rewrote `## paradex-cli` in quasi-STE while preserving all pinned `test_readme_*` contract tokens (113/113 CLI tests green).
- Phase 5 (`suite-1`): Verified `ruff`, `pre-commit`, `bandit`, `make -C src/paradex_cli coverage` (95%), and `make test` (500 passed, 10 skipped).
