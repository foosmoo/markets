# Spec: Issue types, status and PR labels

- **Slug:** label-scheme
- **Project:** hygiene
- **Date:** 2027-01-01
- **Status:** approved

## Request

Use native GitHub issue types for functional classification and native statuses
for workflow state. Use labels only for extra context, exceptions and PR state.
Define the mapping from Rally work item types and a migration path for existing
labels.

## Decisions

| Topic | Decision |
| --- | --- |
| Issue workflow | Use native GitHub issue statuses: Backlog, Todo, In progress, In review, Done, Not planned and Duplicate. Status is the primary workflow state. |
| Issue hierarchy | Use native sub-issues. A Feature can contain Task and Bug sub-issues. |
| Issue type | Use native GitHub issue types: Feature, Task and Bug. Map Feature to Rally Feature, Task to Rally Story and Bug to Rally Defect. Use one type per issue. |
| Issue labels | Do not use feature or defect labels. Use documentation and dependencies labels when they add context. Use issue:blocked for blocked issues. |
| Readiness gate | Preparing maps to Backlog. Ready maps to Todo. Do not keep preparing or ready as long-term workflow labels. |
| PR state | Use native draft, ready for review, review and check state. Do not add labels for preparing, ready for review, approved, changes requested or CI status. |
| PR exceptions | Use two PR-prefixed exception labels: pr:held and pr:do-not-merge. |
| Namespaces | Prefix exception labels with issue: or pr:. Do not add type prefixes. |
| Legacy defaults | Retire duplicate, invalid, wontfix, question, good first issue, help wanted and accessibility. Native statuses cover Duplicate and Not planned. Accessibility can return later if needed. |

## Native issue types

| Type | Rally equivalent | Use |
| --- | --- | --- |
| Feature | Feature | A parent outcome or capability. It groups Task and Bug sub-issues. |
| Task | Story | A scoped deliverable under a Feature. |
| Bug | Defect | Broken behavior or a regression. Attach it to a Feature when it belongs to one. |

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

Do not create labels that repeat native status, issue type, review or check
state.

## Issue labels

| Label | Purpose | Rules |
| --- | --- | --- |
| documentation | Documentation-only work. | Use on a Task or Bug when the work is mainly documentation. |
| dependencies | Dependency updates or dependency-related work. | Also used by Dependabot on dependency PRs. |
| issue:blocked | The issue cannot proceed until a dependency or decision is resolved. | Add when blocked. Remove when unblocked. Keep the native status as the main workflow state. |

Use native types for Feature, Task and Bug. Use labels only for extra context
and exceptions.

## PR labels

Native GitHub state covers draft, ready for review, merged and closed states.
Pull request reviews and checks cover approval, change requests and CI results.
Do not duplicate those states with labels.

| Label | Purpose | Rules |
| --- | --- | --- |
| pr:held | The pull request is paused and is not ready for review or merge. | Add while paused. Remove when work resumes. |
| pr:do-not-merge | The pull request must not merge even if checks and reviews pass. | Add for an explicit merge block. Remove only when safe. |

Dependency PRs may keep dependencies. Other PRs do not need labels.

## Migration

1. Use native issue types Feature, Task and Bug. Remove feature and defect labels from migrated issues.
2. Link Tasks and Bugs under their parent Feature with native sub-issues.
3. Keep the legacy ready label until #90 updates the Slack build trigger to use Todo status. After #90 lands, remove ready and update the docs that mention it.
4. Update issue templates and docs that mention feature, defect or ready labels.
5. Keep documentation and dependencies labels where they add context.

## Follow-ups

- #90 updates the build trigger and lifecycle to use native issue status.
- #91 tracks the initial decision and migration.
- #93 and #94 revisit the issue and PR templates.
- #108 is the first Feature with Task children migrated from feature labels.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| type-1 | Repository has native Feature, Task and Bug issue types. | pass |
| type-2 | Slack bot issues #86 to #90 use Task type under Feature #108 with no feature labels. | pass |
| label-1 | Non-type and exception labels are documented, and legacy type labels are retired. | pass |
| label-2 | Legacy ready label remains temporarily until #90 updates the build trigger. | in progress |
