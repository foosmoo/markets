# Spec: Mainnet alias and the write guard

- **Slug:** mainnet-alias-write-guard
- **Project:** paradex-cli
- **Date:** 2026-11-25
- **Status:** draft (awaiting approval)
- **PR:** 1 of 2 for the order-lifecycle work; the order commands land separately and
  depend on this.

## Request

Two small, related safety changes ahead of giving the CLI write capability. First,
accept `mainnet` as a synonym for `prod` wherever an environment is taken, since
those are the same thing and only one should have to be remembered. Second,
introduce a guard so that write commands refuse to run against mainnet unless
`--allow-mainnet` is passed explicitly — the difference between a testnet mistake
and a real one.

## Scope

**In scope**

- `mainnet` accepted for `--env` and `PARADEX_ENV`, normalising to the canonical
  `prod` so credential lookup and the L1 RPC mapping are unchanged.
- A reusable write-permission check: refuse when the environment is mainnet and
  `--allow-mainnet` is absent.
- Applying that check to the only write flow that exists today, `deposit page`.
- `--allow-mainnet` on the write commands; read commands unaffected.
- README and `--help` updates.

**Out of scope / non-goals**

- Any order command (that is PR 2).
- Changing the canonical credential key from `prod`, or migrating stores.
- Other aliases beyond `mainnet` (adding more is a one-line change).
- Changing `deposit plan` — it sends nothing, so it is a read for this purpose.
- Changing read commands' behaviour on mainnet in any way.

## Open questions

| Question | Resolution |
| --- | --- |
| Canonical name? | `prod` stays canonical: the SDK's environment literal is `prod` and existing stores key on it. `mainnet` normalises to it. |
| Which writes are guarded? | All writes, including cancels, per the approved discussion. Exempting cancels was considered and not taken; noted in Risks as a revisit-if-it-bites. |
| Guard subject before orders exist? | `deposit page`, the only write flow today — agreed as the decision needing a nod, since it adds a flag there. |
| Read commands on mainnet? | Unguarded; they cannot move anything. |

## Acceptance criteria

Prefixes: `alias-*` environment alias, `guard-*` the write guard, `doc-1`,
`suite-1`.

Sources: `B1`-`B8` TDD baseline; `PRJ-env` environment-specific behaviour tested;
`X` elicited.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| alias-1 | Given `--env mainnet`, when the context is built, then `ctx.env` is `prod` and the credential is read for `prod`. | B6, X | `test_mainnet_normalises_to_prod` | pending |
| alias-2 | Given `PARADEX_ENV=mainnet` and no `--env`, when the default environment resolves, then it is `prod`. | B6, X | `test_env_default_normalises_mainnet` | pending |
| alias-3 | Given an unknown environment name, when `--env` is parsed, then it is still rejected. | B3 | `test_unknown_env_is_still_rejected` | pending |
| alias-4 | Given `--env mainnet` and `--env prod` on the same invocation set, when each runs, then they resolve identically (stdio excepted). | B6, X | `test_mainnet_and_prod_are_indistinguishable` | pending |
| guard-1 | Given a mainnet write command without `--allow-mainnet`, when it runs, then it fails with an error naming the flag and exit 1, and the signing page is never served. | PRJ-env, X | `test_write_on_mainnet_is_refused_without_the_flag` | pending |
| guard-2 | Given the same command with `--allow-mainnet`, when it runs, then the guard does not block it. | X | `test_allow_mainnet_permits_the_write` | pending |
| guard-3 | Given a testnet write command, when it runs, then no flag is needed. | PRJ-env, X | `test_testnet_writes_need_no_flag` | pending |
| guard-4 | Given a read command on mainnet, when it runs, then the guard does not apply. | X | `test_read_commands_are_not_guarded` | pending |
| guard-5 | Given `deposit page` on mainnet without the flag, when it runs, then it is refused before any plan is built or page served. | X | `test_deposit_page_is_guarded_on_mainnet` | pending |
| doc-1 | Given the README, when read, then the `mainnet` alias and the `--allow-mainnet` guard are documented. | X | `test_readme_documents_the_alias_and_guard` | pending |
| suite-1 | Given the change, when `make test` runs, then the whole suite passes and no existing test was weakened. | B5 | `make test` | pending |

**Recorded as not applicable**

- *Performance*: a string comparison.
- *Secrets*: no storage change; `PRJ-secrets` satisfied by omission.
- *Degraded paths*: the guard has no external dependency to degrade.
- *Executable logic*: the guard is Python exercised through command tests, so
  `PRJ-exec` is met without string-only assertions.

## Test plan

- `test_paradex_credentials.py` or a new `test_paradex_env.py`: `alias-1` to
  `alias-4`, using `monkeypatch` for `PARADEX_ENV` and the parser.
- `test_paradex_cli.py`: `guard-1` to `guard-5`, `doc-1`, using the existing fakes;
  `guard-1`/`guard-5` assert the serve/build functions are never called.
- No network; no new dependencies.

## Risks and deferred work

- **Guarding cancels** (decided, noted): a flag between someone and getting out of
  a position could be the wrong failure mode. Revisit if it bites, or when PR 2
  makes cancels real.
- `deposit page` gains a required flag on mainnet; anyone with a script using it
  must add `--allow-mainnet`.
- Only `mainnet` is aliased; `production` and similar are not.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| alias-1..4, guard-1..5, doc-1 | `make test` | pending |
| suite-1 | `make test` | pending |

## Build log

- Phase 1-2: split from the order-lifecycle spec at the user's request so the
  credential-path change and the safety mechanism are reviewable on their own.
