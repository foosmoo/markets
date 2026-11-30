# Spec: CLI subprocess e2e against a local fake server

- **Slug:** cli-subprocess-e2e
- **Project:** paradex-cli
- **Date:** 2026-11-30
- **Status:** built and verified (301 paradex tests, 95% coverage)
- **PR:** standalone; tests only, no production change.

## Request

The CLI is only exercised in-process (`cli.main([...])`). Nothing runs the
installed console scripts as a user would, so an entry-point, packaging or
argument-parsing regression can slip. Add a process-level layer that starts the
console script as a child process against a loopback fake server and checks the
exit code and output.

To reach a local server without adding a base-URL override to the CLI, the child
is redirected by a **test-only** ``sitecustomize`` placed on ``PYTHONPATH``: it
patches ``ParadexApiClient`` to use ``PARADEX_TEST_API_URL``. Production never
sees that file or that environment variable.

## Scope

**In scope**

- Factor the existing doubles into `tests/paradex_cli/fakes.py` (shared by the
  in-process and subprocess tests) and add `FakeServer`, the same canned routes
  over a loopback `http.server`.
- `tests/support/sitecustomize.py`: a no-op unless `PARADEX_TEST_API_URL` is set.
- `tests/paradex_cli/test_cli_subprocess.py`: run `python -m paradex_cli` and the
  installed `paradex-cli` script as children and assert on stdout/stderr/exit.

**Out of scope / non-goals**

- Any production change; no `PARADEX_API_URL` and no new dependency. The
  override exists only inside the child process the test starts.
- L1 subprocess coverage (the in-process tests cover the deposit path).
- A full end-to-end run against real services (that is the live suite).

## Open questions

| Question | Resolution |
| --- | --- |
| How does the child reach the fake? | A test-only `sitecustomize` on `PYTHONPATH`; production is untouched. |
| Where do the doubles live? | `tests/paradex_cli/fakes.py`, so both layers share the routes. |
| Which entries are tested? | `python -m paradex_cli` and the installed `paradex-cli` script. |
| Offline? | Yes: the server binds `127.0.0.1` on an ephemeral port. |

## Acceptance criteria

Prefixes: `sub-*`, `suite-1`.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| sub-1 | Given the fake server, when `python -m paradex_cli markets` runs as a child, then it exits 0, prints the served market, and the server saw `GET markets`. | PRJ-exec | `test_module_entry_reaches_the_fake_server` | pass |
| sub-2 | Given an authenticated command, when it runs as a child, then it performs the `/auth` handshake and reads the account from the fake. | PRJ-exec | `test_authenticated_command_performs_the_handshake` | pass |
| sub-3 | Given a write-shaped command (`order plan`), when it runs as a child, then it exits 0, prints the preview, and posts no order. | B6 | `test_order_plan_runs_without_submitting` | pass |
| sub-4 | Given the installed console script, when it runs, then it behaves as the module entry does. | PRJ-exec | `test_console_script_entry_point` | pass |
| sub-5 | Given the fake returns a 5xx, when the child runs, then it exits non-zero with the error surfaced. | PRJ-degraded | `test_api_error_is_surfaced` | pass |
| sub-6 | Given the repository, when searched, then there is no production base-URL override; the redirection lives only in `tests/support`. | X | review + the server receipt assertions | pass |
| suite-1 | Given the change, when `make test` runs, then the whole suite passes, offline, and `make coverage` still runs. | B5 | `make test`, `make coverage` | pass |

**Recorded as not applicable**

- *Secrets*: a temp store with the throwaway test credential; nothing new.
- *Environment-specific*: the child is pinned to `--env testnet` and a loopback
  server, so no real environment is touched.
- *Idempotency*: reads, plus a preview that submits nothing.

## Test plan

- `tests/paradex_cli/fakes.py` — payloads, `FakeParadex` (MockTransport) and
  `FakeServer` (stdlib HTTP), extracted from `conftest.py`.
- `tests/paradex_cli/test_cli_subprocess.py` — `sub-1..5` via `subprocess`.
- `tests/support/sitecustomize.py` — the test-only redirect.
- No new dependency; offline; `ruff format`/`check`.

## Risks and deferred work

- `sitecustomize` is imported at interpreter start; it is guarded by the env var
  and only ever on `PYTHONPATH` for these tests.
- Child tests are slower than in-process ones (interpreter startup); five small
  cases keep it a few seconds.
- L1/deposit subprocess coverage is deferred; the route for that is the live
  suite.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| sub-1..5 | `make test` | pass — 301 passed, 6 skipped |
| sub-6 | review, no production override | pass — no base-URL env var in `src/`; the redirect is `tests/support/sitecustomize.py` |
| suite-1 | `make test`, `make coverage` | pass — paradex coverage 95% |

## Build log

- Phase 1-2: framed from the missing process-level layer; the test-only shim was
  chosen over a production `PARADEX_API_URL` to avoid a base-URL footgun.
- Build: doubles factored into `tests/paradex_cli/fakes.py` (with `FakeServer`)
  and fixtures kept in `conftest.py`; `tests/support/sitecustomize.py` redirects
  the child. `test_cli_subprocess.py` runs `python -m paradex_cli` and the
  installed `paradex-cli` against loopback.
- One refactor slip was caught by the suite: `FakeParadex.handle` briefly lost
  per-test route overrides to the shared resolver; restored before commit.
