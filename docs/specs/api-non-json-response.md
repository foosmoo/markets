# Spec: Fail clearly on a successful response that is not JSON

- **Slug:** api-non-json-response
- **Project:** paradex-cli
- **Date:** 2026-11-30
- **Status:** built and verified
- **PR:** standalone bug fix; follows the finding in `sdk-http-integration`.

## Request

`paradex_py` treats a 2xx response whose body is not JSON as "no content": its
`HttpClient._handle_response` logs a warning and returns `None`. Commands then
fail in our code with an unhelpful error — `AttributeError: 'NoneType' object
has no attribute 'get'` for the dict consumers, and a marshmallow
`ValidationError` for `fetch_account_summary` (which schema-loads the `None`
inside the SDK). The integration test `deg-2` pinned the intended behaviour and
was left `xfail`.

Raise a clear error at the HTTP boundary instead, before the SDK can swallow the
body: the client our factories build should refuse a 2xx body it cannot parse.

## Scope

**In scope**

- A small `httpx.Client` subclass in `paradex_client.py` that, on a 2xx response
  other than 204/205, parses the body and raises `ApiResponseError` (a
  `ValueError`, so the CLI reports it like any other failure) when it is not
  JSON. Used by both client factories.
- Error statuses (4xx/5xx) are left to the SDK, which formats them as before.
- Tests: the unit behaviour of the guard, and the CLI-level public and
  authenticated cases; `deg-2` is un-`xfail`ed.

**Out of scope / non-goals**

- Retrying, circuit-breaking or otherwise reworking the SDK's error handling.
- Changing any command's success-path output.
- Guarding 204/205, which legitimately carry no body.
- A JSON body of literal `null` (still parses; still `None` downstream) — noted
  as a residual edge, not handled.

## Open questions

| Question | Resolution |
| --- | --- |
| Layer? | The HTTP boundary, so it holds for every endpoint and for the schema-loaded `account` path, not just our dict consumers. |
| Error type? | `ApiResponseError(ValueError)`; `main()` already catches `ValueError`. |
| Error statuses? | Untouched — the guard only inspects 2xx, so a 500's message is still the SDK's. |
| Empty 2xx body? | Also refused (it is not JSON); 204/205 are excluded. |

## Acceptance criteria

Prefixes: `resp-*`, `suite-1`.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| resp-1 | Given a public endpoint answers 2xx with a non-JSON body, when the command runs, then it exits non-zero with a clear error and no traceback. | PRJ-degraded | `test_malformed_json_is_an_error` | pass |
| resp-2 | Given an authenticated endpoint does the same, when the command runs, then it also exits non-zero with a clear error (the schema-loaded path is covered). | PRJ-degraded | `test_non_json_on_an_authenticated_command` | pass |
| resp-3 | Given a 4xx/5xx with a non-JSON body, when the command runs, then the SDK's own HTTP error is still what is surfaced. | B4 | `test_error_status_is_left_to_the_sdk` | pass |
| resp-4 | Given a valid JSON body, or a 204 No Content, when the client runs, then it is returned unchanged. | B4 | `test_valid_json_and_204_pass_through` | pass |
| suite-1 | Given the change, when `make test` runs, then the whole suite passes, the previous `deg-2` xfail is green, and `make coverage` still runs. | B5 | `make test`, `make coverage` | pass |

**Recorded as not applicable**

- *Secrets*: no storage, no key material.
- *Environment-specific*: the guard is env-agnostic.
- *Idempotency*: a read path; no state.

## Test plan

- `test_paradex_client.py`: `resp-3`, `resp-4`, and the raise/return of the guard
  via `httpx.MockTransport`.
- `test_sdk_integration.py`: `resp-1` (reusing the malformed-JSON case) and
  `resp-2` (a non-JSON `account` response).
- `ruff format`/`check`; no new dependency.

## Risks and deferred work

- The guard parses every successful body once more before the SDK does; the cost
  is negligible for these payload sizes.
- A 2xx body of literal `null` still reaches commands as `None`; separate edge.
- Any endpoint that legitimately returns a non-JSON 2xx would now be an error;
  Paradex's API is JSON, and 204/205 are excluded.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| resp-1..4 | `make test` | pass — 296 passed, 1 skipped |
| suite-1 | `make test`, `make coverage` | pass — paradex coverage 95% |

## Build log

- Phase 1-2: framed from the `sdk-http-integration` finding; the HTTP boundary
  was chosen after confirming the SDK returns `None` there and that the
  authenticated path fails inside the SDK before our code runs.
- Build: `_JsonGuardClient` + `ApiResponseError` in `paradex_cli.client`; the
  integration fixtures now build their clients through the guard, so the
  malformed-JSON cases exercise it. `deg-2` in `sdk-http-integration` is green.
- 296 passed, 1 skipped (no xfails); pre-commit and ruff pass.
