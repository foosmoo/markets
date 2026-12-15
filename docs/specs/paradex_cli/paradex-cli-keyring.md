# Spec: Store Paradex L2 Private Keys in the OS Keyring

- **Slug:** paradex-cli-keyring
- **Project:** paradex-cli (PR 2a of 2 for Track 2; PR 2b adds CLI subkey management)
- **Date:** 2026-12-13
- **Status:** done

## Request

`paradex-cli` currently writes Layer 2 (L2) Starknet private keys in plaintext JSON at `$XDG_CONFIG_HOME/paradex/credentials.json` (`version: 2`, file mode `0600`). That interim format conflicts with the repository's `No plaintext secret storage` rule in `AGENTS.md`. Move all L2 private keys into the **OS keyring** (the operating system's encrypted credential service, such as **Secret Service** on Linux or Keychain on macOS, accessed through `keyring`) under service `"markets.paradex"`. Keep only public account metadata (`l2_address` and optional `l1_address`) in `credentials.json` (`version: 3`, mode `0600`), migrate version 1 and version 2 files explicitly via `paradex-cli auth migrate`, and fail loudly with no plaintext fallback when no keyring backend is available.

## Scope

**In scope**

- `src/paradex_cli/credentials.py`:
  - Bump `CREDENTIALS_VERSION` to `3` and define `KEYRING_SERVICE = "markets.paradex"`.
  - Canonical keyring account key `keyring_account(env, l2_address)` returning `f"{normalise_env(env)}:{hex(int(l2_address, 16))}"`, preventing collisions across accounts or custom `--credentials` files and normalising hex casing and leading zeros.
  - `keyring_available() -> bool`: checks that `keyring.get_keyring()` is not `keyring.backends.fail.Keyring`, matching `clients.tvc.auth`.
  - `save_credential`: stores `l2_private_key` in the OS keyring, writes only `l2_address` and optional `l1_address` (never `l2_private_key`) to `credentials.json` (`version: 3`, mode `0600`), preserves existing `l1_address` when omitted, and deletes any superseded `l2_address` keyring entry for that environment.
  - `load_credential`: rejects version 1 and version 2 stores (and any version 3 entry containing a plaintext `l2_private_key` field) with a `CredentialError` naming `paradex-cli auth migrate`. Reads `l2_private_key` from the OS keyring and raises `CredentialError` if absent or if the keyring backend is unavailable.
  - `load_l1_address(path, env) -> str | None`: reads public `l1_address` metadata from a version 3 store without querying the OS keyring, so public Layer 1 (L1) commands (`deposit check`) do not require unlocking the keyring.
  - `clear_credential` and `clear_all`: delete the corresponding secret(s) from the OS keyring before removing the environment or file, requiring a usable keyring backend whenever stored entries exist so secrets are never orphaned.
  - `migrate_store(path, *, dry_run=False)`: migrates both version 1 (`prod` to `mainnet` rename, refusing ambiguous `prod` plus `mainnet` files) and version 2 stores to version 3. Validates all entries first, checks keyring availability, writes each key to the OS keyring and verifies readback, and only then atomically rewrites `credentials.json` at `version: 3` with `l2_private_key` removed. With `dry_run=True`, verifies keyring availability and reports planned renames and key migrations while leaving both `credentials.json` and the keyring untouched.
- `src/paradex_cli/cmd_auth.py` and `src/paradex_cli/cmd_deposit.py`:
  - `cmd_auth_set`, `cmd_auth_status`, and `cmd_auth_import` report `"secret_storage": "keyring"` (and `secret_storage: keyring (markets.paradex)` in human output).
  - `cmd_auth_migrate` reports moved keyring environments as well as any version 1 environment renames.
  - `_resolve_l1_address` in `cmd_deposit.py` uses `load_l1_address` so public L1 commands work without touching private keys.
- Offline test harness (`tests/paradex_cli/fakes.py`, `tests/paradex_cli/conftest.py`, `tests/support/sitecustomize.py`, `tests/paradex_cli/test_cli_subprocess.py`):
  - Add `FakeKeyring` and `UnavailableKeyring` in `tests/paradex_cli/fakes.py`.
  - Add an `autouse=True` fixture in `tests/paradex_cli/conftest.py` installing an in-memory `FakeKeyring` for all non-`e2e` tests, so offline tests never touch the developer's OS keyring and pass on headless CI.
  - Extend `tests/support/sitecustomize.py` (test-only subprocess shim, zero production code) to install a file-backed test keyring when `PARADEX_TEST_KEYRING_FILE` is set by `test_cli_subprocess.py`.
- Documentation (`README.md`, `src/paradex_cli/credentials.py`, `src/paradex_cli/cli.py`):
  - Update version 2 examples and prose to version 3 plus OS keyring in quasi-STE with zero em-dashes, noting that CLI **subkey** (a trade-only L2 key without withdrawal permissions) management follows in PR 2b.

**Out of scope / non-goals**

- CLI subkey lifecycle commands (`auth subkey list`, `create`, `cidrs`, `revoke`) and `ParadexSubkey` wiring (deferred to PR 2b immediately after PR 2a).
- Read-only JWT token storage (not needed for the execution-focused workflow).
- Any plaintext or environment-variable private-key fallback when the OS keyring is unavailable (explicitly rejected).
- Any test-only branches or environment variables inside `src/paradex_cli/`.

## Open questions

| Question | Resolution |
| --- | --- |
| How should Track 2 be split into PRs? | Two small PRs: PR 2a moves secrets to the OS keyring (`version: 3` store and `auth migrate`); PR 2b adds CLI subkey management commands. |
| How should existing version 1 and version 2 `credentials.json` files be handled? | Fail loudly pointing to `paradex-cli auth migrate`, which copies keys to the OS keyring, verifies readback, and scrubs them from `credentials.json`. |
| What happens when the OS keyring is unavailable or locked? | Fail loudly with `CredentialError` (no plaintext fallback), while keeping `0600` permissions on `credentials.json` metadata. |
| Should existing version 2 contract tests in `test_paradex_credentials.py` be updated? | Yes. Update them for version 3 (`version: 3`, no private key on disk, secret in `FakeKeyring`, and both version 1 and version 2 migrating to version 3). |

## Acceptance criteria

Prefixes: `kr-*` OS keyring storage and error paths, `mig-*` store migration, `cli-*` CLI output, `sub-*` subprocess execution, `doc-*` documentation and quasi-STE checks, `suite-*` full suite and security checks.

Source tags: `B1`-`B8` = TDD baseline, `PRJ-*` = project-mandatory (`AGENTS.md`), `X` = elicited from the user.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| kr-1 | Given a `Credential`, when `save_credential` runs, then `credentials.json` is written at `version: 3` with mode `0600` containing `l2_address` (and optional `l1_address`) with no `l2_private_key` on disk, and `l2_private_key` is stored in the OS keyring under service `"markets.paradex"` and key `f"{env}:{canonical_l2_address}"`. | B1, B6, PRJ-secrets, X | `test_written_document_shape`, `test_save_and_load_round_trip` | pass |
| kr-2 | Given an environment whose stored `l2_address` changes on `save_credential` (or is removed via `clear_credential` or `clear_all`), when the operation runs, then the superseded or cleared private key is deleted from the OS keyring so no orphaned secret remains. | B3, B4 | `test_replacing_l2_address_deletes_superseded_keyring_secret`, `test_clear_removes_keyring_secret_and_file` | pass |
| kr-3 | Given no OS keyring backend is available (or the keyring raises an error), when `save_credential`, `load_credential`, `clear_credential`, or `migrate_store` runs, then `CredentialError` is raised naming the keyring failure and no plaintext key is written or read. | B3, PRJ-degraded, PRJ-secrets, X | `test_unavailable_keyring_raises_credential_error_without_plaintext_fallback` | pass |
| kr-4 | Given a version 3 `credentials.json` entry whose secret is missing from the OS keyring, when `load_credential` runs, then `CredentialError` is raised pointing to `auth set`. | B3, PRJ-degraded | `test_load_credential_fails_when_keyring_secret_is_missing` | pass |
| kr-5 | Given a version 3 `credentials.json` entry that still contains a plaintext `"l2_private_key"` field on disk, when `load_credential` runs, then it refuses the file with `CredentialError` rather than trusting plaintext on disk. | B3, PRJ-secrets | `test_v3_entry_rejects_plaintext_private_key_on_disk` | pass |
| kr-6 | Given a version 3 `credentials.json` with an `l1_address` and an unavailable or locked keyring, when `load_l1_address` runs, then it returns the public `l1_address` without touching the OS keyring. | B4 | `test_load_l1_address_does_not_touch_keyring` | pass |
| mig-1 | Given a version 1 or version 2 store on disk, when any command loads credentials, then it fails with `CredentialError` naming `auth migrate` and leaves the file untouched. | B3, PRJ-no-silent, X | `test_v1_and_v2_stores_are_reported_not_rewritten` | pass |
| mig-2 | Given a version 1 or version 2 store and `--dry-run`, when `migrate_store` or `auth migrate --dry-run` runs, then it reports the planned key moves (and `prod` to `mainnet` rename for version 1) while leaving `credentials.json` byte-identical and writing nothing to the keyring. | B3, X | `test_migrate_dry_run_changes_neither_disk_nor_keyring` | pass |
| mig-3 | Given a version 1 or version 2 store, when `migrate_store` or `auth migrate` runs, then every environment's `l2_private_key` is copied to the OS keyring, verified by readback, and removed from `credentials.json` (`version: 3`, mode `0600`), preserving `l1_address` and renaming `prod` to `mainnet` for version 1. | B1, B3, PRJ-secrets, X | `test_migrate_v2_moves_keys_to_keyring_and_scrubs_disk`, `test_migrate_v1_renames_prod_and_moves_keys_to_keyring` | pass |
| mig-4 | Given the keyring fails or readback mismatches during `migrate_store`, when migration runs, then `CredentialError` is raised and `credentials.json` remains un-scrubbed on disk so no key is lost. | B3, PRJ-degraded | `test_migrate_aborts_without_scrubbing_disk_when_keyring_write_fails` | pass |
| mig-5 | Given a current version 3 store, when `migrate_store` runs, then it reports `status == "current"` and leaves the file byte-identical; given an ambiguous version 1 store with both `prod` and `mainnet`, it refuses. | B3 | `test_migrate_is_a_no_op_on_v3`, `test_migrate_refuses_an_ambiguous_store` | pass |
| cli-1 | Given `auth set`, `auth status`, `auth import`, and `auth migrate`, when run via the CLI, then human and `--json` outputs report `secret_storage: keyring` (or moved keyring keys for `migrate`) and never expose raw key material. | B6, X | `test_auth_commands_report_keyring_storage` | pass |
| sub-1 | Given the installed `paradex-cli` script and `python -m paradex_cli`, when executed as child processes in `test_cli_subprocess.py` using the test-only `sitecustomize` keyring shim, then authenticated and order-preview commands succeed offline with zero plaintext keys in `credentials.json` and zero test hooks in `src/`. | PRJ-exec | `tests/paradex_cli/test_cli_subprocess.py` | pass |
| doc-1 | Given `README.md`, `docs/specs/paradex-cli-keyring.md`, `src/paradex_cli/credentials.py`, and `src/paradex_cli/cli.py`, when inspected, then they document version 3 and OS keyring storage in quasi-STE with zero em-dashes (`\u2014`) and preserve all existing `test_readme_*` contract tokens. | X | `test_keyring_docs_and_spec_follow_contract` | pass |
| suite-1 | Given all changes, when `make test`, `make -C src/paradex_cli coverage`, `.venv/bin/pre-commit run --all-files`, and `.venv/bin/bandit -c pyproject.toml -r src -ll` run, then all tests pass and `paradex_cli` coverage stays ~95%+. | B5, B8 | `make test`, `make -C src/paradex_cli coverage`, `pre-commit`, `bandit` | pass |

**Recorded as not applicable**

- *Performance*: One local OS keyring lookup per authenticated CLI invocation adds negligible latency.
- *Idempotency*: `save_credential` and `migrate_store` (once version 3 is current) are repeat-safe; failed migrations leave `credentials.json` intact for retry.

## Test plan

- `tests/paradex_cli/fakes.py` and `tests/paradex_cli/conftest.py`: `FakeKeyring`, `UnavailableKeyring`, and an `autouse=True` fixture isolating all non-`e2e` tests from the host OS keyring.
- `tests/paradex_cli/test_paradex_credentials.py`: `kr-1..6` and `mig-1..5`, updating version 2 JSON-shape and v1-to-v2 migration assertions for version 3.
- `tests/paradex_cli/test_paradex_cli.py`: `cli-1` and `doc-1`, preserving all existing `test_readme_*` contract tests.
- `tests/support/sitecustomize.py` and `tests/paradex_cli/test_cli_subprocess.py`: `sub-1` using `PARADEX_TEST_KEYRING_FILE` inside child processes only.
- CI checks (`suite-1`): `make test`, `make -C src/paradex_cli coverage`, `.venv/bin/pre-commit run --all-files`, `.venv/bin/bandit -c pyproject.toml -r src -ll`.

## Risks and deferred work

- **Host store upgrade after merge:** After PR 2a merges, run `.venv/bin/paradex-cli auth migrate` once on the host machine to upgrade the real `~/.config/paradex/credentials.json` from version 2 to version 3 before running `MARKETS_E2E=1`.
- **Headless or locked keyring environments:** Commands requiring L2 keys fail loudly with `CredentialError` when Secret Service or another keyring backend is absent or locked.
- **CLI subkey management:** Deferred to PR 2b (`auth subkey list`, `create`, `cidrs`, `revoke`, and `ParadexSubkey` client selection).

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| kr-1..6 | `.venv/bin/pytest tests/paradex_cli/test_paradex_credentials.py -v` (50 passed) | pass |
| mig-1..5 | `.venv/bin/pytest tests/paradex_cli/test_paradex_credentials.py -v` (50 passed) | pass |
| cli-1 | `.venv/bin/pytest tests/paradex_cli/test_paradex_cli.py tests/paradex_cli/test_cli_subprocess.py -v` (119 passed) | pass |
| sub-1 | `.venv/bin/pytest tests/paradex_cli/test_cli_subprocess.py -v` and `grep -rn "PARADEX_TEST_" src/` (0 matches) | pass |
| doc-1 | `.venv/bin/pytest tests/paradex_cli/test_paradex_cli.py -v` (`test_keyring_docs_and_spec_follow_contract`, `test_readme_*`) | pass |
| suite-1 | `make -C src/paradex_cli coverage` (326 passed, 6 skipped, 94% coverage across 2399 stmts), `make test` (all 5 test suites exited 0: 326+90+13+29+57 passed, 6+1+1+1+1 opt-in skipped), `.venv/bin/pre-commit run --all-files` (8 hooks passed), `.venv/bin/bandit -c pyproject.toml -r src -ll` (0 medium/high findings) | pass |

## Build log

- Phase 1-2: Scoped Track 2 into two PRs (PR 2a for OS keyring storage and v1/v2 migration to version 3; PR 2b for CLI subkey management). Cut `feat/paradex-cli-keyring` from updated `develop` and wrote this spec awaiting Phase 2 gate approval.
- Phase 3: Implemented version 3 OS keyring storage under service `markets.paradex` (`CREDENTIALS_VERSION = 3`, `keyring_available`, `keyring_account`, `load_l1_address`, v1/v2 to v3 `migrate_store` with readback verification) in `src/paradex_cli/credentials.py`. Added `FakeKeyring` and `UnavailableKeyring` fixtures in `tests/paradex_cli/fakes.py` and `tests/paradex_cli/conftest.py`, plus test-only `sitecustomize` file-backed keyring support for subprocess tests. Updated `cmd_auth.py`, `cmd_deposit.py`, `cli.py`, and `README.md`.
- Phase 4: Executed unit, CLI, subprocess, documentation, coverage, `pre-commit`, and `bandit` checks across the monorepo, with all tests passing and 94% coverage on `paradex_cli`.
