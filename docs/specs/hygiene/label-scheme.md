# Spec: Issue and PR label scheme

- **Slug:** label-scheme
- **Project:** hygiene
- **Date:** 2026-12-20
- **Status:** approved

## Request

Separate native GitHub workflow state from labels. Use labels for issue type,
issue exceptions and PR exceptions. Define a migration plan for existing
labels.

## Decisions

| Topic | Decision |
| --- | --- |
| Issue workflow | Use native GitHub issue statuses: Backlog, Todo, In progress, In review, Done, Not planned and Duplicate. Status is the primary workflow state. |
| Issue overrides | Use one issue-prefixed exception label, issue:blocked. Do not add workflow labels that duplicate native statuses. |
| Issue type | Use bare type labels: defect, feature, documentation and dependencies. Use one primary type per issue. |
| Readiness gate | Preparing maps to Backlog. Ready maps to Todo. Do not keep preparing or ready as long-term workflow labels. |
| PR state | Use native draft, ready for review, review and check state. Do not add labels for preparing, ready for review, approved, changes requested or CI status. |
| PR exceptions | Use two PR-prefixed exception labels: pr:held and pr:do-not-merge. |
| Namespaces | Prefix only workflow or exception labels with issue: or pr:. Type labels stay bare. |
| Legacy defaults | Retire duplicate, invalid, wontfix, question, good first issue, help wanted and accessibility. Native statuses cover Duplicate and Not planned. Accessibility can return later if needed. |

## Native issue status

| Status | Use |
| --- | --- |
| Draft | New or untriaged issue when the repository uses Draft. |
| Backlog | Accepted or scoped issue that is not ready for a build. Replaces preparing. |
| Todo | Scoped issue that is ready for the Slack build trigger. Replaces ready. |
| In progress | A person or build job is working on the issue. |
| In review | A pull request is open for the issue. |
| Done | Work is complete and the issue is closed as completed. |
| Not planned | Work will not be done. Replaces invalid and wontfix. |
| Duplicate | The issue duplicates another issue. Replaces the duplicate label. |

Do not create labels that repeat native status, review or check state.

## Issue labels

| Label | Purpose | Rules |
| --- | --- | --- |
| defect | Broken behavior that needs a fix. | Replaces bug. Use one primary type per issue. |
| feature | New capability, change or improvement. | Replaces enhancement. Use one primary type per issue. |
| documentation | Documentation-only work. | Use for docs and process updates. |
| dependencies | Dependency updates or dependency-related work. | Also used by Dependabot on dependency PRs. |
| issue:blocked | The issue cannot proceed until a dependency or decision is resolved. | Add when blocked. Remove when unblocked. Keep the native status as the main workflow state. |

## PR labels

Native GitHub state covers draft, ready for review, merged and closed states.
Pull request reviews and checks cover approval, change requests and CI results.
Do not duplicate those states with labels.

| Label | Purpose | Rules |
| --- | --- | --- |
| pr:held | The pull request is paused and is not ready for review or merge. | Add while paused. Remove when work resumes. |
| pr:do-not-merge | The pull request must not merge even if checks and reviews pass. | Add for an explicit merge block. Remove only when safe. |

Type labels describe issues. Dependency PRs may keep dependencies. Other PRs do
not need type labels.

## Migration

1. Rename bug to defect. Existing label associations stay attached.
2. Rename enhancement to feature. Existing label associations stay attached.
3. Create issue:blocked, pr:held and pr:do-not-merge.
4. Remove preparing. Open issues that had preparing already use Backlog status.
5. Set open issues with ready to Todo status. Keep the ready label temporarily
   because the Slack build trigger still requires it.
6. Delete duplicate, invalid, wontfix, question, good first issue, help wanted
   and accessibility.
7. Update the Slack build trigger to read Todo status in #90. After that lands,
   delete the ready label and update the templates and docs that mention it.

## Follow-ups

- #90 updates the build trigger and lifecycle to use native issue status.
- #91 tracks this decision and migration.
- #93 and #94 revisit the issue and PR templates.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| label-1 | Repository labels renamed, created and deleted per the migration steps. | pass |
| label-2 | Open issues with prior preparing or ready labels use Backlog or Todo native status. | pass |
| label-3 | Label scheme documented in this file. | pass |
