# AGENTS.md

Guidance for agents working in the `markets` monorepo.

## Layout

A Python 3.14 monorepo. `paradex-cli` is a package at the repository root and
shares the root `.venv`; `rebalance-arb/` and `ibp/` are still standalone
projects with their own virtualenvs, pending the same move.

- `src/paradex_cli/` — Paradex REST client, deposit planner and limit-order CLI.
- `tests/paradex_cli/` — its tests (kept separate from the source).
- `rebalance-arb/` — NDX rebalance flow scanner (standalone, own `.venv`).
- `ibp/` — Binance BTCUSDT 5-minute session slicer (standalone, own `.venv`).

At the root, `make install` creates `.venv` and installs the packages;
`make test`, `make coverage` and `make run` aggregate the project targets. Each
package owns its own targets in `src/<project>/Makefile` — for Paradex,
`make -C src/paradex_cli help` lists them, and `test|coverage|run` plus the
CLI wrappers live there. The two
standalone projects keep their own `make install|test|run` until their move.
Paradex coverage lives in `pyproject.toml`; the standalone projects keep
`.coveragerc`. Run project commands from the repository root with `make -C`.

## Branching and merging

Long-lived branches:

- `main` — releases only. Nothing lands here except a merge from `develop`.
- `develop` — the default and integration branch. All feature PRs target it.
- `feat/*`, `fix/*`, `chore/*` — short-lived branches cut from `develop`.

Flow: cut a short-lived branch from `develop`, open a PR into `develop`, merge it,
then open a PR from `develop` into `main` to release.

- Feature → `develop` and `develop` → `main` are both pull requests. A PR is
  required; approvals are not required at this stage.
- Branch protection is not configured (this is a private repo on a plan without
  it), so the rules above are convention, not enforced. Always target `develop`
  for feature PRs explicitly. Because `develop` is the default branch, tooling
  and GitHub's "Compare & pull request" will target it by default.

## Building a feature

When implementing a feature or change from a request, use the `build-feature`
skill: clarify scope, agree acceptance criteria, write the spec, then build
test-first and verify. The criteria below are mandatory for that skill and are
additive to its TDD baseline.

## Build acceptance criteria (mandatory)

- **End-to-end layer for new integrations.** A feature that talks to an external
  service for the first time gets an opt-in, network-gated live end-to-end test.
  Unit tests alone are not sufficient, as the deposit work showed.
- **Degraded paths are tested.** Any fetch or dependency that can fail must have
  its DEGRADED / partial-data behavior exercised by a test. No substitute data is
  used silently.
- **No plaintext secret storage.** Do not add new plaintext credential stores.
  Follow the documented remediation path (read-only tokens, OS keyring, `op read`,
  or `age`/`sops`).
- **Environment-specific behavior is covered.** Testnet vs prod behavior must be
  tested, not assumed, before automating a service for the first time.
- **Executable logic is executed in tests.** Generated pages or scripts with real
  logic are not validated by string assertions alone; exercise the logic against a
  stub.
