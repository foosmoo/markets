# Spec: CI (GitHub Actions) and pre-commit

- **Slug:** ci-and-precommit
- **Project:** repo-wide (markets monorepo)
- **Date:** 2026-11-28
- **Status:** done (note: `ruff-format` was subsequently enabled in `.pre-commit-config.yaml` and runs in CI)

## Request

Add continuous integration and git hooks to the markets monorepo. GitHub Actions
runs each project's tests on Python 3.14 for pull requests and pushes to
`develop`/`main`, plus a lint job and a dependency audit. pre-commit runs hygiene
hooks and `ruff` locally. Existing ruff findings are fixed in this change;
repo-wide formatting is deferred.

## Scope

**In scope**

- `.github/workflows/ci.yml`: `test` (root `make install` + `make test`), `lint`
  (`pre-commit run --all-files`), `audit` (`pip-audit -r requirements.txt`).
- `.pre-commit-config.yaml`: hygiene hooks plus `ruff` (lint, `--fix`).
- `[tool.ruff]` in the root `pyproject.toml` (`target-version = "py314"`,
  `select = ["E4", "E7", "E9", "F"]`).
- Fix the 9 existing ruff findings (7 auto-fixed, 2 manual).
- Document the local workflow in `README.md`.

**Out of scope / non-goals**

- `ruff format` / repo-wide reformatting (follow-up PR).
- Static type checking.
- Branch protection / rulesets (unavailable on this plan).
- Any change to package behavior, tests, or dependency pins.
- Pinning actions by commit SHA (major tags for now).

## Open questions

| Question | Resolution |
| --- | --- |
| Lint tool | ruff |
| Existing-code fallout | conservative ruleset + autofix |
| Formatter | deferred to a follow-up PR |
| Audit job | add `pip-audit` |
| pre-commit contents | hygiene + ruff |
| Type checking | none |
| Branch base | `develop`, after the `src/`/`tests/` refactor landed |

## Acceptance criteria

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| ci-1 | Given a PR to `develop` or `main`, when CI runs, then a job runs root `make install` then `make test` and fails if either fails, covering every project in `PROJECTS` | X | Actions run | pending |
| ci-2 | Given a push to `develop` or `main`, CI runs | X | Actions run | pending |
| ci-3 | Given Python 3.14 is required, every job uses Python 3.14 | B1/X | workflow + run | pending |
| ci-4 | Given an unresolvable requirement pin, the test job fails at `make install` | X | reproduce in CI | pending |
| lint-1 | Given the repo, `ruff check` with the configured ruleset reports no findings | X | `ruff check` | pending |
| lint-2 | Given ruff runs, it targets `py314` and ignores `.venv` | X | config + run | pending |
| pc-1 | Given the config, `pre-commit run --all-files` passes on a clean checkout | X | local run | pending |
| pc-2 | Given the config, it declares hygiene hooks and ruff, pinned to a rev | X | file review | pending |
| audit-1 | Given CI, a job runs `pip-audit` over `requirements.txt` | X | Actions run | pending |
| suite-1 | Given the lint fixes, `make test` still passes for all projects | B5 | `make test` | pending |
| doc-1 | Given the repo, `README.md` documents install/test/coverage, CI, and `pre-commit install` | X | doc review | pending |

## Test plan

- New tests: none; no production behavior changes (this is repo tooling).
- Verified by: a real Actions run on the PR (ci-1..4, audit-1), local
  `ruff check` (lint-1, lint-2), local `pre-commit run --all-files` (pc-1), and
  `make test` (suite-1).
- Manual/network-gated: ci-1..4 and audit-1 are proven by the Actions run, not a
  unit test; there is no product code to test first.

## Risks and deferred work

- `pip-audit` may report known vulnerabilities in pinned dependencies and fail the
  job; those need triage (upgrade the pin or add `--ignore-vuln`).
- `ruff format` and the formatter hook are deferred; style is not enforced yet.
- Actions minutes draw on the Free plan's included compute; Dependabot-triggered
  runs are free.
- Without branch protection, CI results are advisory, not merge-blocking.
- `quickjs` builds from source, so the test job needs a C toolchain (present on
  `ubuntu-latest`).

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| ci-1 | Actions run 46103215313: `tests` job (`make install` + `make test`) succeeded | pass |
| ci-2 | Actions run 46103516730 (push to `develop`): `tests`, `lint`, `audit` all succeeded | pass |
| ci-3 | Run 46103215313 used `setup-python` 3.14; logs show Python 3.14 | pass |
| ci-4 | Unresolvable pin fails `make install` (reproduced locally: `paradex-py` + `httpx` 0.28 → `ResolutionImpossible`) | pass |
| lint-1 | `ruff check .` → "All checks passed!" | pass |
| lint-2 | `ruff --show-settings` reports target 3.14; `.venv` is gitignored | pass |
| pc-1 | `pre-commit run --all-files` → all hooks Passed | pass |
| pc-2 | Config pins `pre-commit-hooks` v6.0.0 and `ruff-pre-commit` v0.17.6 | pass |
| audit-1 | `pip-audit -r requirements.txt --ignore-vuln PYSEC-2026-1325` → "No known vulnerabilities found" | pass |
| suite-1 | `make test` → paradex_cli 283, rebalance_arb 28, ibp 11 passed | pass |
| doc-1 | README "Development" section added | pass |

## Build log

- Re-reviewed the repo after the `src/`/`tests/` refactor. CI delegates to the
  root `make install`/`make test`, so it is layout-independent and picks up a new
  project as soon as it is added to `PROJECTS`.
- `ruff` measured before the change: 9 findings (6 `F401`, 1 `F541`, 1 `E741`,
  1 `F811`); `ruff format` deferred (would reformat 27 files); hygiene hooks would
  add final newlines to 12 files.
- Built: ruff config in `pyproject.toml`, `.pre-commit-config.yaml`,
  `.github/workflows/ci.yml`, README section; 7 findings auto-fixed, `E741`
  (`h`/`l` → `high`/`low`) and `F811` (duplicate fake method) fixed by hand;
  `end-of-file-fixer` added the 12 newlines.
- `pip-audit` found `ecdsa` 0.19.2 (`PYSEC-2026-1325`, transitive via
  `paradex-py`, no fix), ignored by exact ID in the audit job.
