# Spec: Slack bot health check

- **Slug:** health-check
- **Project:** clients/slack_bot
- **Date:** 2026-12-21
- **Status:** done

## Request

Add a read-only `/markets health` slash command. An allowlisted user can check
the bot, build worker, job store, OpenCode service and credential presence
without starting a build or exposing secret values.

## Scope

**In scope**

- Add `/markets health` to the command handler and help text.
- Return an ephemeral report with an overall state of ok or degraded.
- Report bot configuration, worker heartbeat, job store counts, OpenCode
  reachability and credential presence.
- Probe OpenCode with an authenticated `GET /api/info` call. Do not create a
  session or call a model.
- Check credentials from `$CREDENTIALS_DIRECTORY` when set, or the OS keyring
  otherwise. Report names and presence only.
- Add offline tests for healthy and degraded paths, plus an opt-in live probe.

**Out of scope / non-goals**

- Metrics, a kill switch and structured logging from issue #87.
- Live GitHub API checks.
- Starting OpenCode sessions or test builds from the health command.
- Changing the existing authorization rules for status commands.
- A public HTTP health endpoint.

## Open questions

| Question | Resolution |
| --- | --- |
| Which components should the command check? | Bot, worker, job store, OpenCode service and credentials. |
| Should replies be public or ephemeral? | Ephemeral only. |
| How deep should the OpenCode check go? | Lightweight `GET /api/info` only, with no session creation. |

## Acceptance criteria

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| health-1 | Given an authorized user, when they send `/markets health`, then the bot returns an ephemeral report with an overall state and lines for Bot, Worker, Job store, OpenCode and Credentials. | B1, X | `test_health_reports_all_components_ok_ephemeral` | pass |
| health-2 | Given all dependencies are healthy, when the health check runs, then each component is reported ok, the store includes queued and active counts, the worker includes tick freshness and OpenCode includes its version from `GET /api/info`. | B1, B6, X | `test_health_reports_all_components_ok_ephemeral`, `test_opencode_info_uses_get_without_session` | pass |
| health-3 | Given a dependency fails or is stale, when the health check runs, then the reply is degraded, names the failed component with a safe reason and never raises. | B3, PRJ-degraded | `test_health_reports_degraded_dependencies`, `test_health_reports_worker_tick_failure`, `test_opencode_info_failures` | pass |
| health-4 | Given missing credentials or secret values, when the health check runs, then it lists missing credential names only and no token value appears in the reply. | B3, PRJ-secrets | `test_health_never_exposes_credentials`, `test_credential_presence_reports_only_booleans`, `test_credential_presence_keyring_and_failures` | pass |
| health-5 | Given an unauthorized channel or user, when they send `/markets health`, then the bot refuses before calling any probe. Given extra arguments, then it returns usage without calling probes. | B3, B6 | `test_health_authorization_and_arguments` | pass |
| health-6 | Given help or an unknown command, when the bot replies, then the usage text includes `/markets health`. | B6 | `test_help_and_unknown_command` | pass |
| health-7 | Given `MARKETS_E2E=1` and the live OpenCode service, when the live probe runs, then `GET /api/info` returns a version without creating a session. | PRJ-e2e | `test_live_opencode_info_probe` | pass |
| suite-1 | Given the complete change, when `make test` runs, then all offline tests pass and the live check is skipped by default. | B5, PRJ-degraded | `make test` | pass |

## Test plan

- New tests: `tests/clients/slack_bot/test_health.py` covers the command,
  formatting, worker stale and failed states, store failures, missing
  credentials and unauthorized or bad arguments.
- Extended tests: `tests/clients/slack_bot/test_opencode_adapter.py` covers the
  lightweight `GET /api/info` probe and its failure mapping.
  `tests/clients/slack_bot/test_secrets.py` covers credential presence checks.
- Manual/network-gated: run `test_live_opencode_info_probe` on boxmine and send
  `/markets health` in Slack. Verify an ephemeral all-ok reply and that no
  OpenCode session is created.

## Risks and deferred work

- The worker heartbeat uses a freshness threshold. A busy event loop may report
  degraded until the next tick completes.
- Credential presence confirms that a value exists. It does not verify that the
  provider accepts it.
- Metrics, kill switch and structured logs remain in issue #87.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| health-1 | `test_health_reports_all_components_ok_ephemeral` passes. Slack `/markets health` returned the ephemeral report on boxmine. | pass |
| health-2 | `test_health_reports_all_components_ok_ephemeral` and `test_opencode_info_uses_get_without_session` pass. Direct boxmine check reported OpenCode version 2.6.6 and store counts. | pass |
| health-3 | `test_health_reports_degraded_dependencies`, `test_health_reports_worker_tick_failure` and `test_opencode_info_failures` pass. | pass |
| health-4 | `test_health_never_exposes_credentials`, `test_credential_presence_reports_only_booleans` and `test_credential_presence_keyring_and_failures` pass. | pass |
| health-5 | `test_health_authorization_and_arguments` passes. | pass |
| health-6 | `test_help_and_unknown_command` passes. | pass |
| health-7 | `MARKETS_E2E=1` `test_live_opencode_info_probe` passed on boxmine against the systemd service. | pass |
| suite-1 | `make test` passed: all offline tests passed and live tests stayed skipped by default. | pass |

## Build log

- Spec drafted after scope answers.
- Red tests added for health command, probes, store counts and credential presence.
- Implemented health module, command routing, OpenCode info probe, store counts,
  worker monitor and credential presence check.
- Slack bot tests: 74 passed, 3 skipped offline.
- Live probe passed on boxmine and the systemd service returned OpenCode version
  2.6.6. Slack `/markets health` confirmed by the user.
