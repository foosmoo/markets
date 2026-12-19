# Spec: <title>

- **Slug:** <slug>
- **Project:** <project>
- **Date:** <YYYY-MM-DD>
- **Status:** draft | approved | building | done

## Request

<one-paragraph restatement in the author's own words>

## Scope

**In scope**

- ...

**Out of scope / non-goals**

- ...

## Open questions

| Question | Resolution |
| --- | --- |
| ... | ... |

## Acceptance criteria

Prefix each criterion ID by the unit it covers, so a reader can see at a glance
what an AC belongs to. Keep prefixes short, lowercase, and unique within the
spec: `client-1`, `l1-3`, `cred-2`, `page-1`, and `suite-1` for the whole-suite
or definition-of-done check. Keep prefixes distinct from the source tags below.

Source tags: `B1`-`B8` = TDD baseline, `PRJ-*` = project-mandatory (from
`AGENTS.md`), `X` = elicited from the user.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| client-1 | Given ... when ... then ... | B1 | `test_...` | pending |
| l1-2 | ... | X | `test_...` | pending |

## Test plan

- New tests: ...
- Extended tests: ...
- Manual/network-gated: ...

## Risks and deferred work

- ...

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| AC-1 | `make test` output / assertion | pass |

## Build log

<short running notes: slices, notable failures, decisions>
