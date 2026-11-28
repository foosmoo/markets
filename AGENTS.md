# AGENTS.md

Guidance for agents working in the `markets` monorepo.

## Layout

Three standalone Python 3.14 projects, each with its own virtualenv:

- `rebalance-arb/` — NDX rebalance flow scanner.
- `ibp/` — Binance BTCUSDT 5-minute session slicer.
- `paradex-cli/` — Paradex REST client, deposit planner and limit-order CLI.

Each has `make install`, `make test`, and (where applicable) `make run`. Coverage
settings live in that project's `.coveragerc`. Run commands from inside the
project directory.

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
