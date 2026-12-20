## Summary

<!-- What the change does and why. Link the issue with "Fixes #123" when one exists. -->

## Acceptance criteria and evidence

<!-- Copy the acceptance criteria from the linked issue or spec. Keep IDs and wording where possible.
     For each row, show concrete evidence: observed test results, command output counts,
     coverage numbers and the expected baseline, or live check output.
     State is PASS, FAIL or N/A. -->

| ID | Criterion | Evidence | State |
| --- | --- | --- | --- |
| AC-1 | ... | ... | PASS |
| AC-2 | ... | ... | PASS |

## Hygiene

<!-- Repository-wide criteria for this PR as a whole, not per acceptance criterion or for linked tracking issues. Mark N/A with a reason where needed. -->

- [ ] Tests cover the change, or this is a docs-only change.
- [ ] No unit test regression: existing tests pass without weakened assertions, skipped cases or deleted coverage.
- [ ] Executable logic is exercised in tests, not string assertions.
- [ ] make test passes.
- [ ] Degraded paths are tested where a fetch or dependency can fail.
- [ ] Environment-specific behavior is tested where relevant.
- [ ] New external integrations have an opt-in live end-to-end layer.
- [ ] Docs and specs are updated where needed.
- [ ] No secrets, keys, or tokens are included.
