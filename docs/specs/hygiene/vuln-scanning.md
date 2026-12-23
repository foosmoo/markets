# Spec: vulnerability scanning in CI

- **Slug:** vuln-scanning
- **Project:** repo-wide (markets monorepo)
- **Date:** 2026-11-29
- **Status:** building

## Request

Surface known vulnerabilities in dependencies and in our own code, for both
already-present and newly-introduced issues, from the CI pipeline. Layers: keep
Dependabot; audit dependencies (pip-audit) on PRs, pushes and a daily schedule;
add SAST (bandit); add secret scanning (gitleaks) over the working tree and the
full history.

## Scope

**In scope**

- `.github/workflows/audit.yml`: pip-audit on PRs, pushes to `develop`/`main`,
  and a daily schedule; ignores the no-fix `ecdsa` / `PYSEC-2026-1325` and
  `pillow` / `CVE-2026-137940` findings by exact ID.
- `.github/workflows/ci.yml`: add `bandit` (SAST, medium+) and `gitleaks`
  (secrets, full history) jobs.
- `pyproject.toml`: `[tool.bandit]`.
- `.gitleaks.toml`: narrow allowlists for known non-secrets.
- README development notes.

**Out of scope / non-goals**

- OSV-Scanner (see the finding below).
- Snyk (account/token; adds a third party).
- CodeQL / code scanning (needs GitHub Advanced Security on private repos).
- A gitleaks pre-commit hook (it builds a Go binary; secrets are gated in CI).
- Changing dependency pins or application behaviour.

## Open questions

| Question | Resolution |
| --- | --- |
| SCA tool | pip-audit + daily schedule (OSV-Scanner can't resolve this requirements.txt) |
| Bandit gate | Medium+ only (`-ll`) |
| gitleaks scope | Working tree + full history |

## Acceptance criteria

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| audit-1 | Given a PR/push, `pip-audit -r requirements.txt` runs and fails on a fixable vuln | X | Actions run | pending |
| audit-2 | Given the daily schedule, the audit runs without a commit | X | Actions run | pending |
| audit-3 | Given `PYSEC-2026-1325` and `CVE-2026-137940` (no fixed releases), the audit does not fail on them | X | local `pip-audit` | pending |
| bandit-1 | Given the repo, `bandit -c pyproject.toml -r src -ll` passes (no medium/high) | X | local + Actions | pending |
| gitleaks-1 | Given the repo and its history, `gitleaks git` reports no findings | X | local + Actions | pending |
| gitleaks-2 | Given a real secret in a commit, gitleaks fails the job | X | allowlist check | pending |
| ci-1 | Given the changes, the existing tests and lint still pass | B5 | `make test`, pre-commit | pending |
| doc-1 | Given the repo, README describes the scanners and triggers | X | doc review | pending |

## Test plan

- New tests: none; no application behaviour changes.
- Verified by: local `pip-audit`, `bandit` and `gitleaks` (working tree and
  history), plus the Actions runs on the PR and after merge.
- Manual/network-gated: audit-1/audit-2 need the Actions run; gitleaks-2 is
  checked by confirming the allowlist does not swallow a real secret.

## Risks and deferred work

- gitleaks and bandit findings are currently all false positives (addresses,
  selectors, field-name literals); the allowlists are deliberately narrow so an
  L1 private key (also `0x` hex) is still caught.
- The daily schedule uses GitHub's cron, which can be delayed.
- Transitive coverage comes from pip-audit; Dependabot alerts cover the same
  graph continuously.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| audit-1 | Local `pip-audit -r requirements.txt` clean; Actions run on this PR | pass (local) / pending run |
| audit-2 | Daily `schedule` configured in `audit.yml` | pending first run |
| audit-3 | `pip-audit -r requirements.txt --ignore-vuln PYSEC-2026-1325 --ignore-vuln CVE-2026-137940` → "No known vulnerabilities found" | pass |
| bandit-1 | `bandit -c pyproject.toml -r src -ll` → 0 medium / 0 high | pass |
| gitleaks-1 | `gitleaks dir` and `gitleaks git` → "no leaks found" | pass |
| gitleaks-2 | Allowlists scoped to `test_.*\.py` and quoted field-name literals; the rest of tree/history is still scanned | pass |
| ci-1 | `make test` → paradex_cli 283, rebalance_arb 28, ibp 11; `pre-commit run --all-files` passes | pass |
| doc-1 | README development section updated | pass |

## Build log

- Measured before the change: bandit 5 low (3× B105 on an address/selectors,
  2× B112); gitleaks 6 findings, all `generic-api-key` (test fixtures + field
  name literals).
- OSV-Scanner was evaluated and dropped: it cannot resolve this flat
  `requirements.txt` transitively ("resolution aborted after too many
  iterations"). Without `--no-resolve` it silently reports nothing; with it, it
  only sees direct deps. pip-audit resolves via pip and correctly flags the
  transitive `ecdsa` and `pillow`. Both no-fix findings are ignored by exact ID;
  see `pip-audit-no-fix-ignores.md`.
