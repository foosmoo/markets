# Spec: Scrub Main Signer by Default on Subkey Creation

- **Slug:** scrub-main-by-default
- **Project:** paradex
- **Date:** 2026-12-20
- **Status:** done

## Request

Change `paradex auth subkey create` so it activates the new trade-only subkey and removes the withdrawal-capable main Layer 2 (L2) signer from the OS keyring (`markets.paradex`) by default, replacing `--use` and `--scrub-main` with opt-out flags `--no-use` and `--preserve-signer`. Replace flag-based `auth clear [--all]` with explicit target verbs (`auth clear signer [--force]`, `auth clear env`, and `auth clear all`), allow `auth status` (without `--check`) to report `key_type: none` after `auth clear signer --force`, update the Makefile wrapper and docs, and guard the live testnet E2E test with `--preserve-signer`.

## Scope

**In scope**

- `src/paradex/credentials.py`: add `SIGNER_RECOVERY_REMINDER` and `clear_main_signer(path, env, *, force=False)`; allow `credential_store_status` to return `credential=None` and `key_type="none"` when no active subkey is configured and the main signer is absent from the OS keyring; update the `save_subkey_credential` error text for `scrub_main and not activate` while keeping its keyword defaults non-destructive for `auth set --subkey`.
- `src/paradex/cmd_auth.py`: update `cmd_auth_clear` to dispatch on `clear_target` (`signer`, `env`, `all`), printing `SIGNER_RECOVERY_REMINDER` when `cleared` is `True`; update `cmd_auth_status` to render `key_type: none` without `--check` while failing loudly on `--check`.
- `src/paradex/cmd_subkeys.py`: replace `--use` and `--scrub-main` on `auth subkey create` with `--no-use` and `--preserve-signer`; reject `--no-use` without `--preserve-signer` before any network or keyring write; append `SIGNER_RECOVERY_REMINDER` when the main signer is scrubbed.
- `src/paradex/cli.py`: replace `auth clear --all` with required subparsers `signer [--force]`, `env`, and `all` under `auth clear` (staying well under the 800-line facade cap).
- `src/paradex/Makefile`: update `subkey-create` and help text to map `NO_USE=1` to `--no-use` and `PRESERVE_SIGNER=1` to `--preserve-signer`, dropping `USE` and `SCRUB_MAIN`. Do not add `auth-clear*` Make targets.
- `tests/paradex/test_paradex_e2e.py`: pass `--preserve-signer` in `test_subkey_lifecycle_on_testnet` and verify the host's real testnet main signer remains in the OS keyring.
- Tests and docs: update offline unit, degraded-path, subprocess, and Makefile tests; update `docs/runbooks/paradex-e2e.md`, `docs/paradex/key-management.md`, and `src/paradex/README.md` in quasi-STE with zero em-dashes.

**Out of scope / non-goals**

- Changing `auth set --subkey` (continues to import and activate a pre-registered subkey without scrubbing an existing main signer).
- Changing `auth subkey use` flags or adding new Make wrappers (tracked in issue #81).
- Bumping credentials.json past format version 3.
- Requiring `--allow-mainnet` on `auth clear signer`, `auth clear env`, or `auth clear all` (local credential-store operations only; zero network writes).

## Open questions

| Question | Resolution |
| --- | --- |
| How should activation flags on `auth subkey create` and `make subkey-create` behave? | Drop `--use` and `--scrub-main`; expose only opt-out flags `--no-use` and `--preserve-signer` (`NO_USE=1` and `PRESERVE_SIGNER=1` in Makefile). Reject `--no-use` unless `--preserve-signer` is also passed. |
| How should `auth clear signer` handle an already-absent main signer, and how should `auth status` behave after `--force`? | Make `auth clear signer` idempotent (exit 0, `cleared: false`) when the main signer is already absent. Allow `auth status` (without `--check`) to report `key_type: none` and `main_key_stored: false`; fail loudly on `--check` and authenticated commands. |
| Should `src/paradex/Makefile` add an `auth-clear-signer` target? | No. Keep the Makefile minimal per issue #81: update `subkey-create` only and leave `auth clear signer|env|all` to direct CLI or `make cli ARGS=...`. |

## Acceptance criteria

Prefixes: `create-*` subkey creation defaults, `clear-*` explicit clear verbs and status rendering, `guard-*` mainnet write guard, `deg-*` degraded paths, `cli-*` CLI/Makefile/docs contracts, `e2e-*` live testnet safety, `suite-*` full suite and security checks.

Source tags: `B1`-`B8` = TDD baseline, `PRJ-*` = project-mandatory (`AGENTS.md`), `X` = elicited from the user.

| ID | Criterion (Given / When / Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| create-1 | Given a stored main signer, when `auth subkey create --name N` runs with default flags, then it registers the subkey, stores and activates the subkey in the OS keyring (`active == True`), deletes `{env}:{l2_address}` from the OS keyring (`main_key_scrubbed == True`), prints the recovery reminder, and never emits raw private-key material. | B1, B6, PRJ-secrets, X | `test_cli_subkey_create_activates_and_scrubs_main_by_default` | pass |
| create-2 | Given `auth subkey create`, when `--preserve-signer` is passed (with or without `--no-use`), then `{env}:{l2_address}` remains in the OS keyring and `--no-use` leaves the prior active key unchanged; when `--no-use` is passed without `--preserve-signer`, it exits 1 before any network or keyring write; passing removed `--use` or `--scrub-main` exits non-zero in `argparse`. | B1, B3, B6, X | `test_subkey_create_preserve_signer_no_use_and_removed_flags` | pass |
| clear-1 | Given an environment with an active subkey and a stored main signer, when `auth clear signer` runs, then it deletes `{env}:{l2_address}` from the OS keyring, preserves credentials.json and all `{env}:subkey:*` secrets, prints the recovery reminder, and exits 0 (`cleared == True`); re-running `auth clear signer` when `{env}:{l2_address}` is already absent is idempotent (exit 0, `cleared == False`). | B1, B3, B4, PRJ-secrets, X | `test_auth_clear_signer_removes_main_key_preserves_subkeys_and_is_idempotent` | pass |
| clear-2 | Given an environment with no active subkey (or an active subkey missing from the OS keyring), when `auth clear signer` runs without `--force`, then it exits 1 preserving `{env}:{l2_address}`; when `--force` is passed, it deletes `{env}:{l2_address}`, after which `auth status` (without `--check`) exits 0 reporting `key_type == "none"` and `main_key_stored is False` while `auth status --check` and authenticated commands exit 1 with `CredentialError`. | B3, B6, PRJ-degraded, X | `test_auth_clear_signer_requires_active_subkey_or_force_and_status_handles_none` | pass |
| clear-3 | Given stored environments and keyring secrets, when `auth clear env` or `auth clear all` runs, then `env` deletes that environment's metadata and main/subkey keyring secrets (unlinking credentials.json when empty) and `all` deletes the file and all environments' secrets, while bare `auth clear` or `auth clear --all` exits non-zero in `argparse`. | B1, B3, B6, PRJ-secrets, X | `test_auth_clear_env_and_all_verbs_and_rejected_legacy_flags` | pass |
| guard-1 | Given `--env mainnet` without `--allow-mainnet`, when `auth subkey create` runs, then it exits 1 naming `--allow-mainnet` before reading keyring secrets; local `auth clear signer`, `auth clear env`, and `auth clear all` require no `--allow-mainnet`. | B3, PRJ-env | `test_subkey_write_commands_enforce_mainnet_guard`, `test_auth_clear_verbs_work_on_mainnet_locally` | pass |
| deg-1 | Given a failed `POST /v1/account/keys/subkeys` or an unavailable OS keyring backend, when `auth subkey create` or `auth clear` runs, then it exits 1 with a clear error message, writes zero plaintext keys, and leaves existing active credentials and `{env}:{l2_address}` intact. | B3, PRJ-degraded, PRJ-secrets | `test_subkey_create_api_or_keyring_failure_preserves_existing_credentials`, `test_unavailable_keyring_raises_credential_error_without_plaintext_fallback` | pass |
| cli-1 | Given src/paradex/Makefile, src/paradex/cli.py, and documentation, when inspected and dry-run tested, then `subkey-create` maps `NO_USE=1` to `--no-use` and `PRESERVE_SIGNER=1` to `--preserve-signer` (dropping `USE` and `SCRUB_MAIN`), cli.py stays under 800 lines, all runbook Make invocations in docs/runbooks/paradex-e2e.md dry-run cleanly, and src/paradex/README.md and docs/paradex/key-management.md are updated in quasi-STE with zero em-dashes. | B6, PRJ-exec, X | `test_make_targets`, `test_cli_split`, `test_cli_subprocess`, `test_subkey_docs_and_spec_follow_contract` | pass |
| e2e-1 | Given `MARKETS_E2E=1` and a stored testnet main credential, when `test_subkey_lifecycle_on_testnet` runs in tests/paradex/test_paradex_e2e.py, then it passes `--preserve-signer`, verifies live subkey creation, authentication, and revocation on Paradex testnet, and leaves both ~/.config/paradex/credentials.json and the host's testnet main signer in the OS keyring untouched. | PRJ-e2e, PRJ-env, X | `test_subkey_lifecycle_on_testnet` | pass |
| suite-1 | Given all changes, when `make test`, `make -C src/paradex coverage`, `.venv/bin/pre-commit run --all-files`, and `.venv/bin/bandit -c pyproject.toml -r src -ll` run, then all checks pass with no weakened unrelated tests. | B2, B5, B8 | Full project test, coverage, pre-commit, and bandit run | pass |

## Test plan

- Extended tests: `tests/paradex/test_paradex_credentials.py`, `tests/paradex/test_paradex_subkeys.py`, `tests/paradex/test_paradex_cli.py`, `tests/paradex/test_make_targets.py`, `tests/paradex/test_cli_subprocess.py`.
- Network-gated live test: `tests/paradex/test_paradex_e2e.py::test_subkey_lifecycle_on_testnet` (`MARKETS_E2E=1`).
- Hygiene checks: `make test`, `make -C src/paradex coverage`, `.venv/bin/pre-commit run --all-files`, `.venv/bin/bandit -c pyproject.toml -r src -ll`.

## Risks and deferred work

- Standalone Starknet keys created outside an Ethereum wallet cannot be recovered from the Paradex web UI if scrubbed without an offline backup; the recovery reminder printed on every scrub calls this out explicitly.
- Passing `--preserve-signer` in `test_subkey_lifecycle_on_testnet` is mandatory because the live test copies `credentials.json` to a temporary directory while sharing the real OS keyring (`markets.paradex`).
- Issue #79 builds on `auth clear signer` for the `auth set` -> L2 fund move -> `auth clear signer` workflow. Issue #81 tracks further CLI and Makefile ergonomics.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| create-1 | `test_cli_subkey_create_activates_and_scrubs_main_by_default` passed | pass |
| create-2 | `test_subkey_create_preserve_signer_no_use_and_removed_flags` passed | pass |
| clear-1 | `test_auth_clear_signer_removes_main_key_preserves_subkeys_and_is_idempotent` passed | pass |
| clear-2 | `test_auth_clear_signer_requires_active_subkey_or_force_and_status_handles_none` passed | pass |
| clear-3 | `test_auth_clear_env_and_all_verbs_and_rejected_legacy_flags` passed | pass |
| guard-1 | `test_subkey_write_commands_enforce_mainnet_guard` and `test_auth_clear_verbs_work_on_mainnet_locally` passed | pass |
| deg-1 | `test_subkey_create_api_or_keyring_failure_preserves_existing_credentials` and `test_unavailable_keyring_raises_credential_error_without_plaintext_fallback` passed | pass |
| cli-1 | `test_make_targets.py`, `test_cli_split.py`, `test_cli_subprocess.py`, and `test_subkey_docs_and_spec_follow_contract` passed (37 passed) | pass |
| e2e-1 | `MARKETS_E2E=1 .venv/bin/pytest tests/paradex/test_paradex_e2e.py -k subkey_lifecycle -v` passed (1 passed in 4.73s); host testnet `main_key: stored in keyring` verified intact before and after | pass |
| suite-1 | `make -C src/paradex coverage` (382 passed, 10 skipped, 93% coverage across 3,191 stmts), `make test`, `.venv/bin/pre-commit run --all-files`, `.venv/bin/bandit -c pyproject.toml -r src -ll` (0 medium/high findings) | pass |

## Build log

- Created branch `feat/scrub-main-by-default` from up-to-date `develop` and wrote this specification.
- Slice 1 (Red -> Green): added `SIGNER_RECOVERY_REMINDER`, `clear_main_signer`, `credential_store_status` `key_type: none` support, `auth clear (signer [--force] | env | all)` subparsers, and `cmd_auth_status` handling for `credential=None`.
- Slice 2 (Red -> Green): inverted `auth subkey create` defaults to activate and scrub main by default, replaced `--use` and `--scrub-main` with `--no-use` and `--preserve-signer`, rejected `--no-use` without `--preserve-signer` before any network/keyring write, and printed `SIGNER_RECOVERY_REMINDER` on scrub.
- Slice 3 (Red -> Green): updated `src/paradex/Makefile` (`NO_USE=1`, `PRESERVE_SIGNER=1`), added console-script subprocess test in `tests/paradex/test_cli_subprocess.py`, guarded `test_subkey_lifecycle_on_testnet` with `--preserve-signer`, and updated `src/paradex/README.md`, `docs/paradex/key-management.md`, and `docs/runbooks/paradex-e2e.md` in quasi-STE.
