# Spec: Ignore pip-audit findings with no fixed release

- **Slug:** pip-audit-no-fix-ignores
- **Project:** repo-wide (markets monorepo)
- **Date:** 2026-12-23
- **Status:** done

## Request

The scheduled pip-audit run #203 failed because pillow 13.0.0 has the
vulnerability CVE-2026-137940 and no vendor fix exists. Keep the dependency pin
and make the audit job pass by ignoring that exact vulnerability ID. Keep the
rule that no-fix findings are ignored by exact ID only and that each ignore is
removed once a fixed release ships.

## Scope

**In scope**

- `.github/workflows/audit.yml`: add `--ignore-vuln CVE-2026-137940` to the
  pip-audit command.
- Comment each ignore with the package, its source, and the removal condition.
- Update the vulnerability scanning spec to record the pillow ignore.

**Out of scope / non-goals**

- Changing the pillow, matplotlib, or any other dependency pin.
- Ignoring vulnerabilities that have a fixed release.
- Disabling, skipping, or softening the pip-audit job.
- Automating checks for fixed releases of ignored vulnerabilities.

## Open questions

| Question | Resolution |
| --- | --- |
| Is there a fixed pillow release? | No. pip-audit run #203 reported CVE-2026-137940 with no fix versions. |
| How is the finding suppressed? | Exact ID only, with `--ignore-vuln CVE-2026-137940`, following the existing ecdsa pattern. |
| When is the ignore removed? | When the vendor ships a fixed release and the dependency pin can move to it. |

## Acceptance criteria

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| audit-1 | Given requirements.txt and CVE-2026-137940 with no fixed release, when pip-audit runs with the workflow command, then it ignores that exact ID and completes successfully. | B1, X | local pip-audit and Actions run | pass |
| audit-2 | Given the audit workflow, when a reader inspects each ignore, then the exact ID is named and the comment states the package, source, and removal condition. | B6, X | workflow review | pass |
| suite-1 | Given the change, when `make test` runs, then all existing offline tests pass. | B5 | `make test` | pass |

## Test plan

- New tests: none. This change touches workflow configuration only and adds no
  application behavior or executable logic.
- Manual/network-gated: run `pip-audit -r requirements.txt --ignore-vuln
  PYSEC-2026-1325 --ignore-vuln CVE-2026-137940` locally, then confirm the
  workflow succeeds in an Actions run.

## Risks and deferred work

- The ignore suppresses only CVE-2026-137940. A new vulnerability in pillow or
  another dependency still fails the audit.
- The ignore must be removed manually after a fixed pillow release is available.
- The scheduled run depends on GitHub Actions cron, which can be delayed.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| audit-1 | Local `pip-audit -r requirements.txt --ignore-vuln PYSEC-2026-1325 --ignore-vuln CVE-2026-137940` reported "No known vulnerabilities found, 3 ignored". Actions run 51160018621 on PR #100 passed. | pass |
| audit-2 | Workflow review confirms exact IDs and comments name the package, source, and removal condition for both ignores. | pass |
| suite-1 | `env -u CREDENTIALS_DIRECTORY make test` passed: paradex 382, tvc 90, slack_bot 84, ibp 13, rebalance_arb 29, risk 57. | pass |

## Build log

- Issue #99, scheduled pip-audit run #203 failed on pillow 13.0.0
  CVE-2026-137940 with no fix versions reported.
- Added exact-ID ignore and documented removal policy beside the command.
- Local test run inherited `CREDENTIALS_DIRECTORY` from the worktree session
  environment; unsetting it lets the existing keyring test read the clean
  environment that it expects.
