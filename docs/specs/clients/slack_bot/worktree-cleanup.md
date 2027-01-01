# Spec: Worktree cleanup policy

- **Slug:** worktree-cleanup
- **Project:** clients/slack_bot
- **Date:** 2026-12-21
- **Status:** done

## Request

Define and implement cleanup for failed, cancelled and orphaned build
worktrees. Successful jobs already remove their worktrees. Failed jobs keep
theirs on disk for inspection.

## Scope

**In scope**

- Add a configurable retention period in days with a default of 7 days.
- Add an allowlisted `/markets cleanup` operator command with an ephemeral
  summary.
- Run the same cleanup automatically from the worker on startup and at most
  once per hour.
- Remove worktrees, recorded OpenCode sessions and local git branches for
  failed, cancelled or orphaned jobs whose finished time is at least the
  retention period old.
- Keep remote branches, job records and error diagnostics.
- Skip active, queued, succeeded, recent and unmanaged worktrees.
- Add offline tests and update the operator documentation.

**Out of scope / non-goals**

- Changing successful job cleanup.
- Deleting remote branches.
- Deleting SQLite job records or Slack thread history.
- Cleaning directories with no matching job record.
- A confirmation step for the cleanup command.

## Open questions

| Question | Resolution |
| --- | --- |
| How is cleanup triggered? | Both an allowlisted `/markets cleanup` command and an automatic worker sweep. |
| What retention rule applies? | Failed, cancelled or orphaned jobs finished at least `worktree_retention_days` ago. The default is 7 days. |
| What is preserved? | Job records, remote branches and diagnostics. OpenCode sessions and local branches on boxmine are deleted. Unmanaged directories are skipped. |

## Acceptance criteria

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| cleanup-1 | Given failed, cancelled and orphaned jobs with worktrees, local branches, recorded OpenCode sessions and finished times at or beyond the retention period, when cleanup runs, then the worktrees, local branches and OpenCode sessions are removed, and the job records and remote branches remain. | B1, B7, X | `test_cleanup_removes_eligible_worktrees_branches_and_sessions`, `test_live_cleanup_round_trip`, `test_opencode_adapter_delete_session` | pass |
| cleanup-2 | Given active, queued, succeeded, recent or unmanaged worktrees, when cleanup runs, then none of those worktrees are removed. | B1, B3, X | `test_cleanup_skips_active_recent_and_succeeded_jobs` | pass |
| cleanup-3 | Given an eligible job whose worktree is missing or whose worktree, branch or OpenCode session removal fails, when cleanup runs, then the result reports skipped or failed jobs and other eligible jobs are still cleaned. | B3, PRJ-degraded | `test_cleanup_reports_missing_and_failed_removals`, `test_cleanup_session_delete_failure_keeps_retrying` | pass |
| cleanup-4 | Given an allowlisted user, when they send `/markets cleanup`, then the bot returns an ephemeral summary with removed, skipped and failed job ids. Unauthorized users are refused, and extra arguments return usage. | B1, B6, X | `test_cleanup_command_authorization_and_reply` | pass |
| cleanup-5 | Given the worker runs past the cleanup interval, when `tick` runs, then the automatic sweep runs at most once per hour and cleanup failures do not stop the worker. A command cleanup resets the sweep timer. | B3, X | `test_automatic_cleanup_sweep_runs_hourly`, `test_automatic_cleanup_failure_does_not_stop_worker` | pass |
| cleanup-6 | Given bot configuration, when `worktree_retention_days` is absent, set or invalid, then it defaults to 7, accepts a positive integer or fails cleanly. | B3, B6 | `test_worktree_retention_config`, `test_job_config_defaults_and_overrides` | pass |
| cleanup-7 | Given the operator docs, when they describe worktrees and jobs, then they document the cleanup command, the 7 day default, the hourly automatic sweep, and what is removed and preserved. | B6, X | `test_cleanup_policy_documented` | pass |
| cleanup-8 | Given help or an unknown command, when the bot replies, then the usage text includes `/markets cleanup`. | B6 | `test_help_and_unknown_command` | pass |
| suite-1 | Given the complete change, when `make test` runs, then all offline tests pass. | B5, PRJ-degraded | `make test` | pass |

## Test plan

- New tests: `tests/clients/slack_bot/test_cleanup.py` covers retention
  eligibility, active job safety, local branch and session deletion, remote
  branch preservation, missing and failed removals, command authorization and
  output, and hourly automatic sweeps.
- Extended tests: `tests/clients/slack_bot/test_config.py` covers
  `worktree_retention_days`. `tests/clients/slack_bot/test_commands.py` covers
  help and usage text. `tests/clients/slack_bot/test_opencode_adapter.py` covers
  session deletion. `tests/clients/slack_bot/fakes.py` covers fake session
  deletion.
- Manual/network-gated: `MARKETS_E2E=1` `test_live_cleanup_round_trip` uses a
  temporary real git repository and SQLite job store to run `/markets cleanup`
  through the command handler and confirm the worktree directory and local
  branch are removed, the recorded session delete is called, and the failed
  job record remains. No network or Slack token is required.

## Risks and deferred work

- Worktree paths in old job records remain after removal. Later sweeps treat a
  missing path as skipped and do not fail.
- Remote branches accumulate until a separate branch retention policy exists.
- Unmanaged directories under the worktrees root are left for manual cleanup.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| cleanup-1 | `test_cleanup_removes_eligible_worktrees_branches_and_sessions`, `test_opencode_adapter_delete_session` and `test_live_cleanup_round_trip` passed. | pass |
| cleanup-2 | `test_cleanup_skips_active_recent_and_succeeded_jobs` passed. | pass |
| cleanup-3 | `test_cleanup_reports_missing_and_failed_removals` and `test_cleanup_session_delete_failure_keeps_retrying` passed. | pass |
| cleanup-4 | `test_cleanup_command_authorization_and_reply` passed. | pass |
| cleanup-5 | `test_automatic_cleanup_sweep_runs_hourly` and `test_automatic_cleanup_failure_does_not_stop_worker` passed. | pass |
| cleanup-6 | `test_worktree_retention_config` and `test_job_config_defaults_and_overrides` passed. | pass |
| cleanup-7 | `test_cleanup_policy_documented` passed. | pass |
| cleanup-8 | `test_help_and_unknown_command` passed. | pass |
| suite-1 | `make test` passed. Slack bot tests: 84 passed, 4 skipped offline. | pass |

## Build log

- Issue #88 closed under Feature #108; the legacy ready label was removed during the issue type migration.
- Scope questions answered before spec approval.
- Added cleanup module, command routing, job runner sweep and config field.
- Real git worktree tests confirmed branch preservation and active job safety.
- Added failed removal, missing path, authorization and hourly sweep tests.
- Documented the policy in the Slack bot README and service runbook.
- Policy revised on 2026-12-21 to delete the recorded OpenCode session and
  local branch, while preserving remote branches and job diagnostics.
