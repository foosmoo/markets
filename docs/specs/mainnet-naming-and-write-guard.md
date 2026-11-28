# Spec: Mainnet naming and the write guard

- **Slug:** mainnet-naming-and-write-guard
- **Project:** paradex-cli
- **Date:** 2026-11-25
- **Status:** built and verified (228 tests, 94% coverage)
- **PR:** 1 of 2 for the order work. PR 2 (order lifecycle) depends on this.

## Request

Settle on one name for the live environment. Paradex is an API where `prod` reads
naturally, but the L1 side is Ethereum, which says mainnet and testnet — an
unavoidable misalignment with no tidy resolution. The tool adopts
`mainnet | testnet`, keeps the SDK's required `prod` literal behind a single seam,
and migrates existing credential stores explicitly rather than silently. It then
adds the guard that makes the naming matter: writes refuse to run against mainnet
unless `--allow-mainnet` is passed.

## Scope

**In scope**

- `mainnet` replaces `prod` everywhere the tool speaks: `--env`, `PARADEX_ENV`,
  `DEFAULT_ENV`, the credential store keys, the L1 RPC and page-port maps, the
  signing page's body class, docs and `--help`.
- A single translation at the SDK boundary: `mainnet` → `prod`, because
  `paradex_py` rejects anything else.
- `auth migrate [--dry-run]`: rewrites a version 1 store (`prod`) to version 2
  (`mainnet`), atomically, preserving mode 0600 and other environments.
- A version 1 store loaded by this build fails with a message naming
  `auth migrate` — no silent rewrite of a credential file.
- `--env prod` and `PARADEX_ENV=prod` fail with a message pointing at `mainnet`;
  invalid values are never silently replaced by the default.
- The write guard: mainnet writes refuse without `--allow-mainnet`, applied first
  to `deposit page` (the only write flow today).
- README documents the Paradex-vs-Ethereum naming misalignment, the migration,
  and the guard.

**Out of scope / non-goals**

- Order commands (PR 2).
- Renaming `testnet` or `nightly`.
- Aliases in either direction: one name per environment.
- Changing what the API is called in URLs or SDK internals.
- Backup copies of the credential file; the rewrite is atomic in place.
- Any other change to the deposit or L1 behaviour.

## Open questions

| Question | Resolution |
| --- | --- |
| Which vocabulary? | `mainnet`/`testnet`. Paradex's `prod` survives only as the SDK literal behind `sdk_env()`. |
| Migration? | Option A: explicit `auth migrate` with `--dry-run`; a v1 store fails loudly until migrated. |
| Is `prod` still accepted? | No. It errors with a message naming `mainnet`, so the rename is visible rather than hidden. |
| `PARADEX_ENV=prod`? | Same error. An unrecognised `PARADEX_ENV` is an error, not a silent fall back to the default. |
| Both keys present? | `auth migrate` refuses and asks for resolution rather than choosing silently. |
| Guard subjects before orders? | `deposit page`, the only write flow that exists. |
| Which writes are guarded? | All writes, including cancels, per the earlier discussion; revisited if it bites. |

## Acceptance criteria

Prefixes: `env-*` vocabulary, `sdk-*` the SDK seam, `store-*` migration,
`guard-*` the write guard, `doc-*`, `suite-1`.

Sources: `B1`-`B8` TDD baseline; `PRJ-env` environment-specific behaviour tested;
`PRJ-exec` real logic executed; `PRJ-no-silent` no silent substitution of data or
config; `X` elicited.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| env-1 | Given `--env mainnet`, when the context is built, then `ctx.env` is `mainnet`. | B6, X | `test_mainnet_is_the_environment_name` | pass |
| env-2 | Given no `--env` and no `PARADEX_ENV`, when the default resolves, then it is `mainnet`. | B6, X | `test_default_environment_is_mainnet` | pass |
| env-3 | Given `PARADEX_ENV=mainnet`, when the default resolves, then it is `mainnet`. | B6, PRJ-env | `test_paradex_env_selects_the_environment` | pass |
| env-4 | Given `--env prod`, when the CLI runs, then it fails with a message naming `mainnet`. | B3, X | `test_prod_is_rejected_with_a_pointer_to_mainnet` | pass |
| env-5 | Given `PARADEX_ENV=prod`, when the default resolves, then it raises rather than falling back to `mainnet`. | B3, PRJ-no-silent | `test_invalid_paradex_env_is_an_error_not_a_default` | pass |
| env-6 | Given `--env testnet` and `--env nightly`, when each runs, then they are unchanged. | B6 | `test_testnet_and_nightly_are_unchanged` | pass |
| sdk-1 | Given `mainnet`, when `sdk_env` is called, then it returns `prod`; other names pass through. | B4 | `test_sdk_env_maps_mainnet_to_prod` | pass |
| sdk-2 | Given a `mainnet` context, when a public or authenticated client is built, then the SDK is constructed with `prod`. | B6, PRJ-exec | existing client tests updated: `test_make_public_client_builds_for_the_environment`, `test_make_authenticated_client_disables_websockets_and_forwards_the_key` | pass |
| store-1 | Given a version 1 store, when any command loads it, then it fails with a message naming `auth migrate` and the file is not rewritten. | B3, PRJ-no-silent | `test_v1_store_is_reported_not_rewritten` | pass |
| store-2 | Given `auth migrate --dry-run`, when it runs, then it reports the change and leaves the file byte-identical. | B3, X | `test_migrate_dry_run_changes_nothing` | pass |
| store-3 | Given `auth migrate`, when it runs, then `prod` becomes `mainnet`, the version becomes 2, other environments and every key/address value are unchanged, and the mode stays 0600. | B3, X | `test_migrate_renames_in_place_and_preserves_the_rest` | pass |
| store-4 | Given a version 2 store, when `auth migrate` runs, then it reports nothing to migrate and leaves the file unchanged. | B3 | `test_migrate_is_a_no_op_on_v2` | pass |
| store-5 | Given a store holding both `prod` and `mainnet`, when migration runs, then it refuses with a message rather than choosing one. | B3, PRJ-no-silent | `test_migrate_refuses_an_ambiguous_store` | pass |
| guard-1 | Given a mainnet write command without `--allow-mainnet`, when it runs, then it fails with an error naming the flag and exit 1, and no plan is built or page served. | PRJ-env, X | `test_write_on_mainnet_is_refused_without_the_flag` | pass |
| guard-2 | Given the same command with `--allow-mainnet`, when it runs, then the guard does not block it. | X | `test_allow_mainnet_permits_the_write` | pass |
| guard-3 | Given a testnet write command, when it runs, then no flag is needed. | PRJ-env, X | `test_testnet_writes_need_no_flag` | pass |
| guard-4 | Given a read command on mainnet, when it runs, then the guard does not apply. | X | `test_read_commands_are_not_guarded` | pass |
| guard-5 | Given `deposit page` on mainnet without the flag, when it runs, then it is refused before any plan or page. | X | `test_deposit_page_is_guarded_before_any_plan_or_page` | pass |
| doc-1 | Given the README, when read, then it states the naming choice, why Paradex and Ethereum disagree, the `auth migrate` step, and the `--allow-mainnet` guard. | X | `test_readme_documents_naming_migration_and_guard` | pass |
| suite-1 | Given the change, when `make test` runs, then the whole suite passes and no unrelated test was weakened; `make coverage` still runs. | B5 | `make test`, `make coverage` | pass |

**Recorded as not applicable**

- *Performance*: string comparison and a one-file rewrite.
- *Secrets*: the migration touches the credential file but adds no new store and
  keeps 0600; `PRJ-secrets` is met. Migration output never prints key material.
- *Data correctness*: no units or timestamps involved.
- *Degraded paths*: no external dependency; an unreadable store already errors.

**Manual verification**

- `migrate-1` (X): on this machine, `auth migrate` converts the live store from
  `['prod','testnet']` to `['mainnet','testnet']`, after which `--env mainnet
  auth status --check` and `--env testnet auth status --check` both succeed.
  Named because it operates on the real credential file, which tests must not
  touch; verified by running it and reading `auth status` for both environments.

## Test plan

- New `test_paradex_env.py` (or additions to `test_paradex_credentials.py`):
  `env-1` to `env-6`, `sdk-1`, `sdk-2`.
- `test_paradex_credentials.py`: `store-1` to `store-5`, using `tmp_path`.
- `test_paradex_cli.py`: `guard-1` to `guard-5`, `doc-1`.
- Existing tests that pass `"prod"` are updated to `"mainnet"` — a rename, not a
  weakening; `suite-1` checks nothing was dropped.
- No network; no new dependencies.

## Risks and deferred work

- **Breaking change to the store format.** A v1 store must be migrated before any
  command works. This is deliberate and loud, but it means the tool is unusable
  until `auth migrate` runs once. `docs`/README must say so plainly.
- **The seam leaks in error text.** The SDK and Paradex's own hostnames say
  `prod`, so a raw SDK error may mention `prod` while our vocabulary is `mainnet`.
  Documented rather than hidden.
- **Guarding cancels** (decided, noted): could be the wrong failure mode for an
  exit; revisit when PR 2 makes cancels real.
- ~49 test references to `"prod"` change mechanically; the risk is a missed one,
  which `suite-1` and the coverage target catch.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| env-1..6, sdk-1..2, store-1..5, guard-1..5, doc-1 | `make test` | pass — 228 passed |
| migrate-1 | live `auth migrate` + `auth status --check` for both environments | pass — `['prod','testnet']` → `['mainnet','testnet']`, both `auth check: OK` |
| suite-1 | `make test`, `make coverage` | pass — 228 passed; 94% total |

Beyond the criteria, tests were added for the CLI wiring of the migration and the
guard (`test_auth_migrate_renames_a_v1_store`,
`test_auth_migrate_dry_run_reports_without_writing`,
`test_any_command_reports_a_v1_store_and_points_at_migrate`,
`test_testnet_deposit_page_reaches_planning`,
`test_read_command_on_mainnet_is_not_guarded`,
`test_allow_mainnet_flag_is_accepted_after_the_subcommand`) and for migration
edge cases (`test_migrate_bumps_a_v1_store_without_a_live_key`,
`test_migrate_reports_an_absent_file`). Two existing parser-default assertions
were re-pointed at `resolve_env`, since the default is now resolved in `main`
rather than at parse time — the guarantee is unchanged.

## Build log

- Phase 1-2: split from the order-lifecycle spec. Initially framed as an alias
  (`mainnet` → `prod`); changed to a full rename with an explicit migration after
  the user settled the vocabulary. Branch renamed to match.
- Build: SDK seam first, then vocabulary, then the store migration, the guard and
  the docs, `make test` after each slice. All 24 mechanical `"prod"` references in
  the CLI tests and all 29 in the credentials tests were renamed; the page's
  `env-prod` body class became `env-mainnet`; `commands.mk` gained `auth-migrate`
  and an `ALLOW_MAINNET` passthrough.
- Live migration run on this machine; the store is now version 2 with
  `['mainnet','testnet']` and both environments authenticate.
