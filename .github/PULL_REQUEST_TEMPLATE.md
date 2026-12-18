## Summary

<!-- What the change does and why. Link the issue with "Fixes #123" when one exists. -->

## Acceptance criteria

<!-- Copy the acceptance criteria from the linked issue or spec.
     Keep IDs and wording where possible.
     If there is no linked issue AC, derive clear criteria here and say so. -->

- [ ] AC-1:
- [ ] AC-2:

## Evidence

<!-- Show how each acceptance criterion is proven.
     Include test names and outcomes, commands and results, or live check output.
     Generic "tests pass" belongs in Hygiene, not here. -->

| AC | Evidence |
| --- | --- |
| AC-1 | |
| AC-2 | |

## Hygiene

<!-- Repository-wide criteria for every PR. Mark N/A with a reason where needed. -->

- [ ] Tests cover the change, or this is a docs-only change.
- [ ] Executable logic is exercised in tests, not string assertions.
- [ ] `make test` passes.
- [ ] Degraded paths are tested where a fetch or dependency can fail.
- [ ] Environment-specific behavior is tested where relevant.
- [ ] New external integrations have an opt-in live end-to-end layer.
- [ ] Docs and specs are updated where needed.
- [ ] No secrets, keys, or tokens are included.
