---
name: build-feature
description: Plan and implement a feature or change from a user request. Clarifies scope, agrees on acceptance criteria (a TDD baseline plus project-specific ones), writes a spec, then builds test-first and verifies against the criteria. Use when asked to build, add, implement, or change code from a feature request.
---

# Build Feature

Turn a user request into shipped, tested code. Never write production code before
its acceptance criteria are agreed and its first test fails for the right reason.

This is a loop, not a checklist you tick once. Each phase has an exit condition;
do not pass one on assumption.

## Guardrails (apply for the whole build)

- No production code without a prior failing test that exercises the new behavior.
- Never widen scope silently. New scope means going back to Phase 1 for that item.
- Never weaken, skip, or delete an unrelated existing test to make things pass. If
  an existing test blocks the feature, stop and surface it.
- No test-only branches or test-detection code in production paths.
- An acceptance criterion that cannot be automated must be named, and how it will
  be verified agreed with the user. Never quietly drop one.
- Project-mandatory criteria (see `AGENTS.md`) are additive and cannot be waived.
- Prefer the smallest change that satisfies the criteria.

## Characterization and coverage mode

Some requests add no new behavior: they close test-coverage gaps, pin existing
behavior, or add regression tests around code that already works. The test-first
baseline still applies, but "red" means something different here.

- Do not invent a failing test for behavior that already exists. A
  characterization test is expected to pass the first time it runs.
- Satisfy the baseline by proving the test would fail if the behavior
  regressed: temporarily mutate the production line it covers, watch the test
  fail, then revert. Record that check in the spec's verification table.
- Treat a coverage percentage as a proxy guard, not the criterion. Prefer
  assertions on observable outcomes over tests that merely touch lines.
- If a characterization test exposes a real bug, stop and surface it as its own
  scoped item, exactly as in a normal build.
- Do not add `# pragma: no cover` without a one-line justification; forcing a
  branch with a monkeypatch is preferred when it is cheap and meaningful.

## Phase 1 — Frame and scope (no code)

1. Restate the request in your own words in one short paragraph.
2. List explicit non-goals: what you will not touch.
3. Identify the surface: new module, CLI flag, function signature, output format,
   file.
4. Surface every ambiguity you can see: inputs/outputs, data sources,
   environments, existing code touched, edge cases, failure behavior.
5. Ask the entire question round from `references/clarification-guide.md` at once,
   with concrete options where possible. Do not drip-feed questions one at a time.
6. **Exit** when scope is unambiguous and the user has confirmed it.

## Phase 2 — Acceptance criteria

1. Read `references/acceptance-criteria.md`; take the TDD baseline as
   always-applicable.
2. Read `AGENTS.md` (and any configured `instructions`) for project-mandatory
   criteria; merge them additively.
3. Probe the remaining dimensions with the user.
4. Write each criterion as a falsifiable Given/When/Then statement, and map each
   to at least one planned test.
5. Write the spec to `docs/specs/<package>/<slug>.md` (using `docs/specs/common/<slug>.md` for cross-package specs, or `docs/specs/hygiene/<slug>.md` for repo layout, CI, and security specs) using `templates/spec.md`, where `<slug>` is a short kebab-case name.
6. **Gate:** present the spec and criteria list and get explicit approval before
   writing production code. If the user edits criteria, update the spec first.

## Phase 3 — Red

For each slice, smallest first:

1. Write the test that expresses one criterion.
2. Run it and confirm it fails for the right reason: an assertion failure, not an
   import, collection, or fixture error. Fix setup until the failure is
   meaningful.
3. Keep the failing test in the plan until its criterion is satisfied in Phase 5.

## Phase 4 — Green

1. Write the minimal production code to make the failing test pass.
2. Run the test, and run the project's standard command (`make test`) as you go.
3. Add no behavior beyond the criteria.

## Phase 5 — Refactor and verify

1. Refactor with the suite green; re-run after each change.
2. Run the project's full checks: `make test`; coverage if the project has it;
   lint/type checks if configured.
3. Complete the verification table in the spec: every criterion to the test(s)
   that prove it, to pass/fail.
4. State plainly what was deferred, what is verified manually, and what risks
   remain.
5. Report to the user: criteria met, files changed, how to run the tests, and
   anything unproven.

## Definition of done

- Every acceptance criterion maps to a passing test, or is explicitly listed as
  manually verified with the method stated.
- The full project suite passes and nothing unrelated was weakened.
- The spec at `docs/specs/<package>/<slug>.md` (or `docs/specs/common/<slug>.md` / `docs/specs/hygiene/<slug>.md`) reflects what was actually built.

## References

- `references/acceptance-criteria.md` — the baseline and the dimensions to probe.
- `references/clarification-guide.md` — the batched scope question round.
- `templates/spec.md` — the spec artifact to fill in.
