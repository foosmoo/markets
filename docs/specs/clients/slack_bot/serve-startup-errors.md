# Spec: Clean startup failures for markets-bot serve

- **Slug:** serve-startup-errors
- **Project:** clients/slack_bot
- **Date:** 2026-12-18
- **Status:** done

## Request

Make `markets-bot serve` report an OpenCode harness startup error as a short
message on stderr and exit with status 1. Today a `HarnessError` escapes the CLI
and prints a traceback. Missing config and keyring errors must keep their
current clean failure behavior.

## Scope

**In scope**

- Catch `HarnessError` from `serve()` startup in `src/clients/slack_bot/cli.py`.
- Print `markets-bot: <error>` to stderr and return exit code 1.
- Preserve the existing clean failure behavior for config and keyring errors.
- Add an offline CLI test in `tests/clients/slack_bot/test_cli.py`.

**Out of scope / non-goals**

- Changing OpenCode service discovery or authentication.
- Changing `serve` runtime behavior after startup.
- Starting Slack Socket Mode in the new test.

## Open questions

| Question | Resolution |
| --- | --- |
| Is the error format the same as existing CLI errors? | Yes. Use the existing `markets-bot: <error>` stderr line and exit code 1. |
| Should a stack trace be printed? | No. The CLI prints only the short error line. |

## Acceptance criteria

Source tags: `B1`-`B8` = TDD baseline, `PRJ-*` = project-mandatory from
AGENTS.md, `X` = elicited from the user.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| cli-1 | Given `serve` raises `HarnessError`, when `markets-bot serve` runs, then it prints `markets-bot: <error>` to stderr, returns exit code 1 and prints no traceback. | B1, X | `test_cli_serve_harness_error_is_clean` | pass |
| cli-2 | Given `serve` raises `ConfigError` or `SecretsError`, when `markets-bot serve` runs, then it keeps printing the short `markets-bot: <error>` line to stderr and returns exit code 1. | B5, X | `test_cli_serve_existing_errors_stay_clean` | pass |
| cli-3 | Given `--help`, when the CLI runs, then it still prints usage with `markets-bot` and `serve` and exits with code 0. | B6 | `test_cli_help` | pass |
| suite-1 | Given the finished change, when `make -C src/clients/slack_bot test` runs offline, then the suite passes. | B5, PRJ-degraded | `make -C src/clients/slack_bot test` | pass |

## Test plan

- New tests: monkeypatch `clients.slack_bot.cli.serve` to raise each supported
  exception and assert stderr, stdout and the return code without starting Slack
  Socket Mode.
- Extended tests: keep `test_cli_help` unchanged.
- Manual/network-gated: none. The behavior is an offline CLI error path.

## Risks and deferred work

- The base branch does not yet contain the Phase 2 harness module. Add the
  minimal `HarnessError` type in `clients.slack_bot.harness` so the CLI can
  catch it. OpenCode discovery and authentication stay deferred.
- Runtime failures after `serve()` starts are unchanged.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| cli-1 | `test_cli_serve_harness_error_is_clean` passed in tests/clients/slack_bot/test_cli.py. | pass |
| cli-2 | `test_cli_serve_existing_errors_stay_clean` passed for `ConfigError` and `SecretsError`. | pass |
| cli-3 | `test_cli_help` passed unchanged. | pass |
| suite-1 | `make -C src/clients/slack_bot test` ran 27 passed and 1 skipped live test. Full `make test` passed for all projects. | pass |

## Build log

- Drafted from issue #71. Scope and acceptance criteria were explicit in the
  issue.
- Added the minimal `HarnessError` type because the base branch does not yet
  include the harness module.
- Wrote the CLI test first. It failed because `HarnessError` escaped `main`.
- Added `HarnessError` to the CLI catch tuple. The package suite passed offline.
- `ruff check` and `ruff format --check` passed on the changed Python files.
