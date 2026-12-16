# Spec: Degraded-path integration across the three packages

- **Slug:** degraded-paths
- **Project:** all three packages
- **Date:** 2026-11-30
- **Status:** built and verified
- **PR:** standalone; tests only.

## Request

`AGENTS.md` requires that "any fetch or dependency that can fail must have its
DEGRADED / partial-data behavior exercised by a test. No substitute data is used
silently." Coverage is uneven: the Paradex suite pins a 5xx and malformed JSON,
but not a timeout or a 429; the rebalance scanner records failures but no test
drives a whole `scan_market` through a fetch failure; and the ibp fetcher has no
failure-path test at all. Close those gaps with focused, offline tests.

## Scope

**In scope**

- Paradex: a request **timeout** and a **429** surface as a non-zero exit with a
  clear message, and nothing is rendered in their place.
- rebalance-arb: a failed constituents fetch yields a **DEGRADED** `scan_market`
  result with no candidates, rather than a crash or invented data.
- ibp: a failed kline fetch **raises** (no substitute rows); an empty upstream
  response yields an empty frame, not fabricated data.
- Extend the shared `FakeParadex` double so an override can raise (for timeouts).

**Out of scope / non-goals**

- Changing any production error handling; this is characterization of the paths
  that already exist, plus the one already-fixed invalid-JSON case.
- Retry/backoff behaviour (the CLI builds clients with `retry_strategy=None`).
- Live failure injection (that needs the network); everything here is offline.

## Open questions

| Question | Resolution |
| --- | --- |
| Which failures? | The ones each layer actually has: HTTP timeout/429 (Paradex), a fetch failure (rebalance, ibp). |
| Substitute data? | Asserted absent: no rows/candidates are produced on failure. |
| New dependency? | None; the existing doubles and `httpx.MockTransport` are enough. |

## Acceptance criteria

Prefixes: `deg-api-*`, `deg-rb-*`, `deg-ibp-*`, `suite-1`.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| deg-api-1 | Given a request timeout, when a Paradex command runs, then it exits non-zero with the error surfaced and renders no rows. | PRJ-degraded | `test_request_timeout_is_surfaced` | pass |
| deg-api-2 | Given a 429, when a Paradex command runs, then it exits non-zero naming the rate limit, with no rows. | PRJ-degraded | `test_rate_limit_is_surfaced` | pass |
| deg-rb-1 | Given the constituents fetch fails, when `scan_market` runs, then the result is DEGRADED with no candidates and no exception. | PRJ-degraded | `test_scan_market_is_degraded_when_constituents_fail` | pass |
| deg-ibp-1 | Given the kline fetch returns an HTTP error, when it is fetched, then it raises rather than returning substitute rows. | PRJ-degraded | `test_fetch_raises_on_http_error` | pass |
| deg-ibp-2 | Given the kline fetch returns an empty body, when it is fetched, then the frame is empty (no fabricated rows). | PRJ-degraded | `test_empty_upstream_is_an_empty_frame` | pass |
| suite-1 | Given the change, when `make test` runs, then the whole suite passes, offline, and `make coverage` still runs. | B5 | `make test`, `make coverage` | pass |

**Recorded as not applicable**

- *Secrets*: nothing stored or printed.
- *Environment-specific*: the failures are transport-level and env-agnostic.

## Test plan

- `tests/paradex_cli/test_degraded_paths.py` (`deg-api-1`, `deg-api-2`), using
  the `sdk` fixture; `FakeParadex.overrides` now accepts an exception value to
  raise (for the timeout).
- `tests/quant/rebalance_arb/test_degraded_paths.py` (`deg-rb-1`), monkeypatching the
  constituents request.
- `tests/quant/ibp/test_degraded_paths.py` (`deg-ibp-1`, `deg-ibp-2`), with a small
  fake `requests` response.
- Offline; no new dependency; `ruff format`/`check`.

## Risks and deferred work

- The Paradex 429 path relies on the SDK converting the status into a
  `ValueError`; the test pins that (an SDK change would surface here).
- Deeper rebalance degradation (partial pricing) is covered piecemeal by the
  existing failure tests; a whole-scan partial case could be added later.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| deg-api-1..2, deg-rb-1, deg-ibp-1..2 | `make test` | pass: 345 passed overall, 8 skipped |
| suite-1 | `make test`, `make coverage` | pass: ibp coverage 69% → 79% |

## Build log

- Phase 1-2: scoped from the `AGENTS.md` degraded-path requirement and the
  uneven existing coverage.
- Build: extended `FakeParadex.overrides` to raise exceptions (timeouts); added
  `test_degraded_paths.py` to each package. The ibp failure test lifted that
  module's coverage from 69% to 79%.
