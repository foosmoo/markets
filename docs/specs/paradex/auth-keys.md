# Spec: Read-only API token and JWT audit alongside subkeys (auth keys)

- **Slug:** auth-keys
- **Project:** paradex
- **Date:** 2026-12-23
- **Status:** done

## Request

Add a read-only CLI command `paradex auth keys [--kind all|subkey|jwt|api_key] [--with-revoked]` and matching Makefile wrapper `auth-keys` to audit both Starknet trade-only subkeys (`GET subkeys`) and REST API tokens or long-lived JWTs (`GET account/tokens`) registered on the configured Paradex account, printing metadata only and handling partial endpoint failures explicitly.

## Scope

**In scope**

- `cmd_auth_keys` and parser registration inside `register_subkey_parsers` in src/paradex/cmd_subkeys.py, re-exported on src/paradex/cli.py so cli.py stays well under its 800-line cap.
- `--kind` filter (`all`, `subkey`, `jwt`, `api_key`; default `all`) and `--with-revoked` flag (default off).
- Explicit token status derivation (`revoked` when `revoked_at > 0`, `expired` when `expiry_at` is at or before the current clock, else `active`) over nanosecond, millisecond, or second timestamps.
- Hide revoked subkeys and revoked or expired tokens unless `--with-revoked` is passed.
- Metadata-only allowlist projection so raw secret fields (`jwt`, `token`, `secret`, `api_key`, `private_key`) are never emitted in human or `--json` output even if present in an upstream payload.
- Partial-failure degraded path: if `fetch_subkeys` succeeds and `fetch_tokens` fails (or vice versa), render the healthy section, report the error explicitly on the failed section in both human and `--json` output, and exit `1` without substituting an empty list.
- Makefile wrapper `auth-keys [KIND=all|subkey|jwt|api_key] [WITH_REVOKED=1]` and help entry in src/paradex/Makefile.
- Documentation updates in src/paradex/README.md and docs/paradex/key-management.md in quasi-STE (zero em-dashes).
- Offline unit, degraded-path, CLI split, Make target, and opt-in live testnet E2E tests.

**Out of scope / non-goals**

- Creating, rotating, or revoking REST API tokens or JWTs.
- Storing or printing raw JWT or API token secrets.

## Open questions

| Question | Resolution |
| --- | --- |
| Command placement | Dedicated `paradex auth keys` command registered in `register_subkey_parsers` alongside `auth subkey ...`. |
| Partial endpoint failure | Print the healthy section, record the failed section in `errors` (and as `ERROR: ...` in human output), set the failed section's data to `null` (not `[]`), and exit `1`. |

## Acceptance criteria

Source tags: `B1`-`B8` = TDD baseline, `PRJ-*` = project-mandatory (from `AGENTS.md`), `X` = elicited from the user.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| ak-1 | Given a mocked authenticated API returning subkeys and tokens (including unexpected raw secret keys in payloads), when `paradex auth keys` runs across `--kind` (`all`, `subkey`, `jwt`, `api_key`), then it queries only the selected source(s) and emits allowlisted metadata only with zero secret values in human or `--json` output. | B1, PRJ-secrets, X | `test_auth_keys_lists_metadata_only_and_filters_by_kind` | pass |
| ak-2 | Given tokens with active, expired (`expiry_at <= now`), and revoked (`revoked_at > 0`) timestamps in nanoseconds, when `paradex auth keys` runs without and with `--with-revoked`, then statuses derive accurately and revoked or expired entries are hidden by default and shown with `--with-revoked`. | B1, B3, X | `test_auth_keys_derives_status_and_filters_revoked_and_expired` | pass |
| ak-3 | Given `fetch_subkeys` succeeding while `fetch_tokens` fails (or `fetch_tokens` succeeding while `fetch_subkeys` fails), when `paradex auth keys` runs, then it prints the healthy section, surfaces the error explicitly on the failed section (`null` data + `errors` entry in `--json`), and exits `1`. | B3, PRJ-degraded, X | `test_auth_keys_partial_failure_surfaces_error_and_exits_nonzero` | pass |
| ak-4 | Given src/paradex/cli.py and src/paradex/Makefile, when checked, then cli.py stays under 800 lines, re-exports `cmd_auth_keys`, and `make -C src/paradex -n auth-keys` echoes the expected invocation with optional `KIND` and `WITH_REVOKED`. | B6, PRJ-exec | `test_cli_is_a_thin_facade_over_command_modules`, `test_make_auth_keys_wrapper` | pass |
| ak-5 | Given `MARKETS_E2E=1` and a stored testnet credential, when `make -C src/paradex e2e` runs, then it executes `paradex auth keys` against Paradex testnet. | PRJ-e2e, PRJ-env | `test_auth_keys_on_testnet` | pass |
| suite-1 | Given all changes, when `make -C src/paradex coverage`, `pre-commit`, and `bandit` run, then all suites pass and src/paradex/README.md, docs/paradex/key-management.md, and this spec follow quasi-STE (zero em-dashes). | B2, B5, B8 | Full test, coverage, lint, and security run | pass |

## Test plan

- New tests: `tests/paradex/test_auth_keys.py` covering `ak-1`, `ak-2`, `ak-3`, empty sections, and zero em-dashes in docs/specs.
- Extended tests: `tests/paradex/test_cli_split.py`, `tests/paradex/test_make_targets.py`, `tests/paradex/test_paradex_e2e.py`.
- Manual/network-gated: `MARKETS_E2E=1` live testnet query via `make -C src/paradex e2e`.

## Risks and deferred work

- Creating or revoking REST API tokens (`create_token`, `revoke_token`) remains out of scope to avoid handling raw bearer tokens on the CLI.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| ak-1 | `test_auth_keys_lists_metadata_only_and_filters_by_kind` and `test_auth_keys_empty_sections_render_cleanly` passed | pass |
| ak-2 | `test_auth_keys_derives_status_and_filters_revoked_and_expired` passed | pass |
| ak-3 | `test_auth_keys_partial_failure_surfaces_error_and_exits_nonzero` (both directions) passed | pass |
| ak-4 | `test_cli_split.py` (cli.py is 769 lines, under 800) and `test_make_subkey_wrappers_echo_commands_and_guard_flags` passed | pass |
| ak-5 | `MARKETS_E2E=1 pytest tests/paradex/test_paradex_e2e.py -k test_auth_keys_on_testnet` passed in 1.29s | pass |
| suite-1 | `make -C src/paradex coverage`: 413 passed, 13 skipped, 95% total (`cmd_subkeys.py`: 95%); `pre-commit` and `bandit` passed | pass |

## Build log

- 2026-12-23: Spec created on branch `feat/issue-78-auth-keys`.
- 2026-12-23: Added failing tests first, implemented `cmd_auth_keys` with strict metadata allowlists and partial-failure degraded handling in `cmd_subkeys.py`, re-exported from `cli.py` (769 lines), added `auth-keys` Makefile wrapper, and updated `src/paradex/README.md` and `docs/paradex/key-management.md`. Verified unit, degraded-path, live testnet E2E, coverage, bandit, and pre-commit checks.
