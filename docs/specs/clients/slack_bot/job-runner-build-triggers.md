# Spec: Local job runner and build triggers

- **Slug:** job-runner-build-triggers
- **Project:** clients/slack_bot
- **Date:** 2026-12-18
- **Status:** done

## Request

Add the Phase 2 Slack bot workflow. An allowlisted user triggers a build from an
existing GitHub issue with `/markets build <issue>`. The bot confirms the
request, queues a job, creates an isolated worktree, runs a coding harness in
it, updates the Slack thread and finishes with a pull request link. A local
SQLite job store tracks queued and active jobs without tying the core record to
one harness. The agent can ask questions and request permissions in the Slack
thread.

## Scope

**In scope**

- New trigger command `/markets build <issue>` for an existing open GitHub issue
  with the `ready` label.
- Ephemeral confirmation card with Confirm and Cancel buttons. Only the
  requester can act. Confirmations expire after 10 minutes. On confirm, queue
  the job and post a root job message in the channel.
- FIFO local job queue. One job runs at a time. Later confirmed triggers wait
  in SQLite until the active job finishes.
- Local SQLite job store with harness-independent job records and a separate
  adapter-owned metadata record.
- Harness adapter boundary with start, status, updates, cancel, form answers and
  permission replies.
- First adapter: the existing local OpenCode service API. No new credential is
  stored for it.
- One isolated branch and git worktree per job, based on origin/develop.
- Job timeout, default 30 minutes, configurable.
- Restart recovery for queued, running and waiting jobs.
- Slack thread updates on state transitions plus a periodic heartbeat.
- Timestamped job progress logs to stdout while `markets-bot serve` runs.
  Tokens are redacted by the existing log filter.
- Question bridging: when the harness form is pending, post the question in the
  job thread and wait for a reply from the requester. Deliver the answer through
  the adapter.
- Permission bridging: when the harness asks for permission, post Allow once,
  Allow always and Deny buttons in the job thread. Only the requester can act.
  Deliver the decision through the adapter.
- Slack event subscription for thread replies and interactivity enabled in the
  manifest. Invite the bot to #markets-bot so it receives channel messages.
- Status and cancel commands: `/markets job [id]` and `/markets cancel <id>`.
- GitHub reads for issue lookup and open pull request lookup by branch.
  Existing bot token permissions cover these reads.
- Offline tests with fake harness, GitHub and Slack clients, degraded-path
  tests, and an opt-in live test gated by `MARKETS_E2E=1`.

**Out of scope / non-goals**

- Slack issue creation, issue comments, label edits or issue closing. Phase 4.
- Automatic merge, review approval or bypassing repository rulesets.
- Parallel jobs or multiple workers. The queue is FIFO and one job runs at a
  time.
- Remote or distributed deployment, metrics, health checks and the production
  runbook. Phase 3.
- Rich progress streaming of agent tokens or individual tool calls.
- Automatic retries of failed builds.
- A Slack modal builder for arbitrary forms in Phase 2. Thread replies cover the
  question flow.

## Decisions

| Topic | Decision | Status |
| --- | --- | --- |
| Trigger UX | `/markets build <issue>` accepts `42` or `#42`. Reject missing, invalid, closed or pull request items. Reply ephemerally with issue summary and Confirm/Cancel buttons. Only the requester can confirm. Confirmations expire after 10 minutes. On confirm, queue the job and post a root job message in the channel. Use its thread for updates. | Decided 2026-12-18 |
| Issue readiness | Require an open issue with the `ready` label. Reject issues without `ready`, with a message to add the label first. | Decided 2026-12-18 |
| Concurrency | Use a FIFO queue. Allow one active job at a time. While an active job is running or waiting for input or permission, queued jobs wait in order. | Decided 2026-12-18 |
| Timeout | Default job timeout is 30 minutes. Configure with `job_timeout_minutes` in the local config. The timeout covers total job time, including waiting for input or permission. On timeout, cancel the harness, mark the job failed with a timeout reason and post a thread update. | Decided 2026-12-18 |
| Job store | Use SQLite at `$XDG_STATE_HOME/markets-bot/jobs.sqlite3`, default `~/.local/state/markets-bot/jobs.sqlite3`, with optional `state_db` config override. Core `jobs` table holds job id, repo, issue number, requester, Slack channel and thread, state, branch, base ref, worktree path, timestamps, timeout, PR URL and error. Separate `job_harness` table holds adapter name, opaque reference and adapter metadata JSON. States: queued, running, waiting_input, waiting_permission, succeeded, failed, cancelled and orphaned. | Decided 2026-12-18 |
| Branch and worktree | When a queued job starts, fetch origin and create branch `feat/issue-<number>-<slug>` from origin/develop, with a short sanitized title slug. Worktree lives under the bot state directory in a per-job folder. If the branch or worktree already exists, fail before starting the harness. | Decided 2026-12-18 |
| Cleanup | Remove the worktree after a successful job once the PR link is recorded. Keep worktrees from failed or cancelled jobs for inspection. Leave the remote branch in place. | Decided 2026-12-18 |
| PR detection | After the harness reports success, look up an open pull request whose head branch is the job branch. Store its URL and mark the job succeeded. If no pull request exists, mark the job failed with a clear reason. | Decided 2026-12-18 |
| Underspecified issue | The prompt includes issue title, body and labels and asks the agent to use the build-feature workflow. When the agent asks questions through an OpenCode form, bridge them to the Slack thread and wait for the requester's reply. | Decided 2026-12-18 |
| Harness permissions | Use the normal OpenCode build agent and existing permissions. When the session raises a permission request, post the action and resources to the Slack thread with Allow once, Allow always and Deny buttons. Only the requester can act. Do not widen permissions silently. | Decided 2026-12-18 |
| Progress updates | Post Slack thread updates on state changes: queued, started, harness running, waiting input, waiting permission, succeeded with PR link, failed, cancelled and orphaned. Add a periodic still-active heartbeat every 10 minutes, configurable with `heartbeat_minutes`. Do not stream intermediate tokens or tool calls. | Decided 2026-12-18 |
| Restart recovery | On startup, inspect queued and running or waiting jobs. Queued jobs remain in FIFO order and start when a worker is free. A running or waiting job with an adapter reference is checked again: still active stays tracked, waiting states resync pending questions or permissions, finished resolves the result, unknown or missing marks the job orphaned and posts a thread update. | Decided 2026-12-18 |
| Live test | Under `MARKETS_E2E=1`, use a temporary scratch git repository and the real local OpenCode service to start, track and cancel a tiny session. Question and permission bridges run with fake-driven offline tests. Do not push or create a real PR from the automated live test. A manual full-flow run on a GitHub issue stays documented. | Decided 2026-12-18 |

## Acceptance criteria

Prefixes: `cfg-*`, `store-*`, `trig-*`, `job-*`, `ask-*`, `perm-*`, `hb-*`,
`log-*`, `adapter-*`, `sec-*`, `live-*`, `suite-1`.

Sources: `B1`-`B8` = TDD baseline, `PRJ-*` = project-mandatory from AGENTS.md,
`X` = elicited from the user.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| cfg-1 | Given a local config and environment overrides, when Phase 2 config loads, then `job_timeout_minutes` defaults to 30, `heartbeat_minutes` defaults to 10, `state_db` defaults under the XDG state path, and invalid values return clear configuration errors. | B7, PRJ-env | `test_job_config_defaults_and_overrides` | pending |
| store-1 | Given a fresh database, when the job store initializes, then it creates the schema and stores a job with all core fields and a separate adapter metadata record. | B1 | `test_job_store_schema_and_round_trip` | pending |
| store-2 | Given jobs in each state, when transitions run, then only valid transitions succeed, multiple queued jobs preserve FIFO order and only one job is running or waiting at once. | B3 | `test_job_store_transitions_and_fifo` | pending |
| store-3 | Given existing queued, running and waiting jobs, when the job store reloads, then it returns them in queue order for recovery without duplicating rows. | PRJ-degraded | `test_job_store_restart_reload` | pending |
| trig-1 | Given an allowlisted user in the allowlisted channel, when `/markets build 42` runs with an open ready issue, then the reply is an ephemeral summary with Confirm and Cancel buttons and no job exists before confirmation. | X | `test_build_trigger_confirmation_prompt` | pending |
| trig-2 | Given a malformed number, missing issue, closed issue, pull request item or issue without the ready label, when `/markets build` runs, then it returns a clear ephemeral error and creates no job. | B3, X | `test_build_trigger_validation` | pending |
| trig-3 | Given a confirmation card, when a different user clicks Confirm, then it is refused; when the requester confirms before expiry, then a queued job is created and a root channel message starts the thread; after expiry or Cancel, no job starts. | B3, PRJ-secrets | `test_confirmation_authorization_expiry_and_cancel` | pending |
| trig-4 | Given an active job, when another request is confirmed, then the new job is queued behind it and starts only after the active job finishes, in FIFO order. | X | `test_fifo_queue_accepts_while_active` | pending |
| adapter-1 | Given a fake OpenCode service, when the adapter starts a job, then it creates a session in the worktree directory, sends the issue prompt with build-feature guidance and returns an opaque reference; core job fields do not store harness-specific data. | B1, X | `test_opencode_adapter_start_and_ref` | pending |
| adapter-2 | Given a fake OpenCode service, when status is checked, then idle, busy, succeeded, failed and interrupted sessions map to the adapter status contract. | B3 | `test_opencode_adapter_status_mapping` | pending |
| adapter-3 | Given a running session, when cancel is called, then the adapter interrupts the session once and reports a cancelled state; service failures return clear degraded errors. | B3, PRJ-degraded | `test_opencode_adapter_cancel_and_failures` | pending |
| adapter-4 | Given a fake OpenCode service with pending forms and permission requests, when the adapter polls, then it returns pending questions or permissions and submits answers or decisions to the correct session endpoint. | B3 | `test_opencode_adapter_forms_and_permissions` | pending |
| job-1 | Given a confirmed queued job, when the worker runs a successful fake harness and the branch has an open PR, then the job creates the branch and worktree, posts queued and started updates in the Slack thread, stores the PR URL and removes the successful worktree. | X | `test_job_success_to_pr_and_cleanup` | pending |
| job-2 | Given a session ends in failure, when the worker handles it, then the job is marked failed with the reason, the worktree is kept and a failure update is posted. | PRJ-degraded | `test_job_harness_failure` | pending |
| job-3 | Given a job runs longer than the configured timeout, when the worker times it out, then it cancels the harness, marks the job failed with a timeout reason and posts an update. | PRJ-degraded | `test_job_timeout_cancels_and_fails` | pending |
| job-4 | Given a queued, running or waiting job, when an allowlisted user cancels it, then a queued job is removed, a running job is interrupted, the job becomes cancelled and a thread update is posted; invalid id or finished job returns a clear error. | B3, X | `test_job_cancel_command` | pending |
| job-5 | Given the harness succeeds but no open PR exists for the job branch, when the worker finishes, then the job is failed with a clear no-PR reason. | PRJ-degraded | `test_job_missing_pr_fails` | pending |
| job-6 | Given the bot starts with queued, running and waiting jobs, when recovery runs, then queued jobs keep FIFO order, active jobs are reattached or resynced, and unknown or missing sessions become orphaned with a thread update. | PRJ-degraded, PRJ-env | `test_job_restart_recovery` | pending |
| job-7 | Given an issue, when the harness prompt is built, then it includes the issue title, body, labels, build-feature guidance and instructions to ask questions through a form when scope or acceptance criteria are missing. | X | `test_build_prompt_contains_issue_and_guardrails` | pending |
| job-8 | Given `/markets job` or `/markets job <id>`, when an allowlisted user asks, then it shows active, queued and recent job state with branch, timestamps, PR link or error; non-allowlisted users are refused. | B3, X | `test_job_status_commands` | pending |
| ask-1 | Given the harness has a pending form, when the worker polls, then it marks the job waiting_input, posts the question in the thread, accepts only a reply from the requester in that thread, delivers the answer, resumes running and rejects invalid answers without delivering them. | B3, PRJ-secrets | `test_question_bridge_round_trip` | pending |
| perm-1 | Given the harness has a pending permission request, when the worker polls, then it marks the job waiting_permission, posts Allow once, Allow always and Deny buttons, accepts only the requester, delivers the matching permission reply and resumes running. | B3, PRJ-secrets | `test_permission_bridge_round_trip` | pending |
| hb-1 | Given a running or waiting job, when the heartbeat interval passes, then one heartbeat update is posted in the job thread; no heartbeat posts after the job finishes or before the interval passes. | X | `test_heartbeat_updates` | pending |
| log-1 | Given `serve` runs a job, when it queues, starts, creates a worktree, starts the harness or finishes, then timestamped progress lines go to stdout and tokens are redacted. | X | `test_job_progress_logs`, `test_configure_logging_outputs_redacted_stdout` | pending |
| sec-1 | Given tokens and job logs, when commands, prompts and errors are built, then no token appears in prompts, Slack replies or logs, and Slack control characters from issue, form or permission text are escaped. | PRJ-secrets | `test_job_output_redacts_secrets_and_escapes_slack` | pending |
| live-1 | Given `MARKETS_E2E=1` and the local OpenCode service, when the live test runs, then it starts, tracks and cancels a trivial session in a temporary scratch worktree and leaves no worktree behind. | PRJ-e2e, PRJ-env | `test_live_opencode_job_round_trip` | pending |
| suite-1 | Given the finished change, when `make test` and `make coverage` run, then the full suite passes offline and the new tests cover the job store, adapter, worker, Slack flow and degraded paths. | B5 | `make test`, `make coverage` | pending |

## Test plan

- New tests live under tests/clients/slack_bot/. Extend the existing fakes with
  a fake harness and a fake job store/clock, and use `httpx.MockTransport` for
  the OpenCode service API.
- Exercise SQLite against temporary files, including schema setup, transitions,
  FIFO queue order, single active enforcement, waiting states and restart reload.
- Exercise the worker with a controllable fake harness and fake GitHub branch to
  PR lookup. Cover success, failure, timeout, cancellation, missing PR, restart
  recovery, cleanup and a queued job starting after the active one.
- Exercise Slack slash commands, block actions and message events directly with
  fake responder and action payloads. Keep the Bolt action and message wiring
  thin and test it with stubs.
- Exercise the question bridge with form field fixtures and invalid replies, and
  the permission bridge with allow once, allow always and deny payloads.
- Cover degraded paths: OpenCode service unavailable, worktree creation error,
  GitHub lookup failure, timeout during cancel, a lost harness reference and a
  failed answer delivery.
- The live test uses a temporary git repository, a temporary state directory and
  the real local OpenCode service behind `MARKETS_E2E=1`. It is skipped when
  the gate is unset and does not push or create a real PR.
- Manual check: invite the bot to #markets-bot, trigger a real issue build, watch
  thread updates, answer a form or permission prompt if one appears, verify the
  PR link and confirm no merge occurs.

## Risks and deferred work

- OpenCode service API authentication and discovery are local to this machine.
  Remote or multi-machine operation is deferred to Phase 3.
- Slack message events require the bot to be invited to #markets-bot and the
  manifest to add `channels:history` plus the `message.channels` event.
- Waiting states count against the job timeout. A user who does not answer in
  time gets a timeout failure.
- Question bridging uses thread replies and simple field rendering, not a Slack
  modal builder.
- Failed and cancelled worktrees stay on disk until manual cleanup. Phase 3
  adds operational cleanup policy.
- Pull request creation relies on the local harness and repository credentials.
  The bot token is not injected into prompts.
- GitHub branch and PR lookup is limited to open pull requests by head branch.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| cfg-1 | `test_job_config_defaults_and_overrides` in tests/clients/slack_bot/test_config.py. | pass |
| store-1 | `test_job_store_schema_and_round_trip` in tests/clients/slack_bot/test_job_store.py. | pass |
| store-2 | `test_job_store_transitions_and_fifo` in tests/clients/slack_bot/test_job_store.py. | pass |
| store-3 | `test_job_store_restart_reload` in tests/clients/slack_bot/test_job_store.py. | pass |
| trig-1 | `test_build_trigger_confirmation_prompt` in tests/clients/slack_bot/test_build_triggers.py. | pass |
| trig-2 | `test_build_trigger_validation` in tests/clients/slack_bot/test_build_triggers.py. | pass |
| trig-3 | `test_confirmation_authorization_expiry_and_cancel` in tests/clients/slack_bot/test_build_triggers.py. | pass |
| trig-4 | `test_fifo_queue_accepts_while_active` in tests/clients/slack_bot/test_build_triggers.py. | pass |
| adapter-1 | `test_opencode_adapter_start_and_ref` in tests/clients/slack_bot/test_opencode_adapter.py. | pass |
| adapter-2 | `test_opencode_adapter_status_mapping` in tests/clients/slack_bot/test_opencode_adapter.py. | pass |
| adapter-3 | `test_opencode_adapter_cancel_and_failures` in tests/clients/slack_bot/test_opencode_adapter.py. | pass |
| adapter-4 | `test_opencode_adapter_forms_and_permissions` in tests/clients/slack_bot/test_opencode_adapter.py. | pass |
| job-1 | `test_job_success_to_pr_and_cleanup` in tests/clients/slack_bot/test_job_runner.py. | pass |
| job-2 | `test_job_harness_failure` in tests/clients/slack_bot/test_job_runner.py. | pass |
| job-3 | `test_job_timeout_cancels_and_fails` in tests/clients/slack_bot/test_job_runner.py. | pass |
| job-4 | `test_job_cancel_command` in tests/clients/slack_bot/test_job_runner.py. | pass |
| job-5 | `test_job_missing_pr_fails` in tests/clients/slack_bot/test_job_runner.py. | pass |
| job-6 | `test_job_restart_recovery` and `test_job_restart_recovery_missing_session_and_queue` in tests/clients/slack_bot/test_job_runner.py. | pass |
| job-7 | `test_build_prompt_contains_issue_and_guardrails` in tests/clients/slack_bot/test_job_runner.py. | pass |
| job-8 | `test_job_status_commands` in tests/clients/slack_bot/test_job_runner.py. | pass |
| ask-1 | `test_question_bridge_round_trip` in tests/clients/slack_bot/test_job_runner.py. | pass |
| perm-1 | `test_permission_bridge_round_trip` in tests/clients/slack_bot/test_job_runner.py. | pass |
| hb-1 | `test_heartbeat_updates` in tests/clients/slack_bot/test_job_runner.py. | pass |
| log-1 | `test_job_progress_logs` in tests/clients/slack_bot/test_job_runner.py and `test_configure_logging_outputs_redacted_stdout` in tests/clients/slack_bot/test_app.py. | pass |
| sec-1 | `test_job_output_redacts_secrets_and_escapes_slack` in tests/clients/slack_bot/test_job_runner.py. | pass |
| live-1 | `test_live_opencode_job_round_trip` passed with `MARKETS_E2E=1`; Slack round trip test also passed. | pass |
| suite-1 | `make test` passed for all projects; `make -C src/clients/slack_bot coverage` ran at 80 percent total coverage. | pass |

Manual check still open: trigger a real issue build from #markets-bot, watch the
thread updates, answer a form or permission prompt if one appears, verify the PR
link and confirm no merge occurs. A 5 second startup smoke run of
`markets-bot serve` stayed running without an error.

## Build log

- Tests were written first and failed with missing modules before implementation.
- Added SQLite job store, harness boundary, OpenCode adapter, worktree manager,
  Slack messenger, job runner, block actions, message events and command
  extensions.
- Updated the Slack app manifest with `channels:history`, `message.channels`
  and interactivity.
- Offline suite: 53 passed, 2 skipped for tests/clients/slack_bot.
- Live suite: `MARKETS_E2E=1` passed both Slack status round trip and OpenCode
  scratch worktree start, status and cancel.
- Full `make test` passed. `ruff check` and `ruff format --check` passed.
- Questions, permissions, FIFO queuing, heartbeat, timeout, cancellation and
  restart recovery are covered by offline tests with fake harness and Slack
  clients.
