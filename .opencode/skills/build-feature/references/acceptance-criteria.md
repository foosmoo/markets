# Acceptance criteria

Two layers. The **baseline** always applies. **Project-mandatory** criteria are
read from `AGENTS.md` and merged in additively. Everything else is elicited from
the user before the build starts.

## Baseline (always applied)

1. **Test-first.** Every new behavior has an automated test that failed before the
   change and passes after.
2. **Standard location and command.** Tests live where the project keeps tests and
   run under the project's normal command (`make test`).
3. **Breadth.** Happy path, boundary/edge cases, and error/failure paths are each
   covered.
4. **Behavior, not implementation.** Tests assert observable outcomes, not private
   internals or call sequences.
5. **No collateral damage.** The full existing suite still passes, and no
   unrelated test was weakened, skipped, or deleted to go green.
6. **Public surface pinned.** Any public interface the change touches — CLI flags,
   function signatures, output format — has a contract test.
7. **Realistic inputs.** Where the project has a fixtures or integration layer,
   the feature is exercised against realistic data, not only mocks.
8. **Refactor-safe.** The suite stays green through refactoring.

## Dimensions to probe with the user

Ask about each only where it is relevant to the request; record "not applicable"
with a reason rather than skipping silently.

- **Compatibility** — output schema, CLI flags, signatures, config keys; is
  backward compatibility required, and for how long?
- **Performance and limits** — latency budgets, memory, rate limits, dataset size.
- **Data correctness** — units, rounding, precision, timezone, trading calendar.
- **Failure modes** — degraded/partial data, retries, timeouts, partial writes.
  What must never happen (e.g. silently substituting data)?
- **Security and secrets** — credential storage, redaction, no plaintext secrets.
- **Observability** — logging, error messages, exit codes, machine-readable output.
- **Documentation** — README section, `--help` text, docstrings.
- **Environments** — testnet vs prod, sandbox, feature flags; which are covered.
- **Idempotency and side effects** — repeat safety, effects on external systems.

## Merge rule

Project-mandatory criteria are **additive** and cannot be waived by the model. If a
project criterion conflicts with the request or with an elicited criterion, stop
and surface the conflict; do not resolve it silently.

## From a criterion to a test

Every criterion is written as a falsifiable Given/When/Then and mapped to at least
one test in the spec's verification table. If a criterion cannot be automated, name
it and agree the manual verification method with the user.
