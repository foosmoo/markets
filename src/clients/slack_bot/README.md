# slack_bot

![building](../../../docs/assets/badges/building.svg)

Slack bot for the markets repo. It accepts `/markets` slash commands over Socket Mode and answers from GitHub. Phase 2 adds a local FIFO build job runner with worktrees, OpenCode harness sessions, Slack threads and question and permission bridges.

Package: `src/clients/slack_bot/`. Tests: `tests/clients/slack_bot/`.

The bot runs in Socket Mode as a systemd system service or from a local shell. Slack and GitHub tokens come from systemd encrypted credentials when `$CREDENTIALS_DIRECTORY` is set, and from the OS keyring otherwise. Non-secret settings live in `$XDG_CONFIG_HOME/markets-bot/config.toml`, or `~/.config/markets-bot/config.toml` by default. Job state lives in SQLite under `$XDG_STATE_HOME/markets-bot/jobs.sqlite3`, or `~/.local/state/markets-bot/jobs.sqlite3`.

```bash
# from the repository root
make install
make -C src/clients/slack_bot test
```

## Commands

Status commands:

- `/markets prs` - open pull requests with author, branches, CI state, review state and age.
- `/markets pr <number>` - one pull request with CI workflow detail and review state.
- `/markets issues` - open issues with labels, assignees and age.
- `/markets health` - service health for the bot, build worker, job store, OpenCode service and credentials. The reply is ephemeral and read-only.

Issue commands:

- `/markets new-issue <title> [| <body>]` - show a confirmation card and create an issue. The bot posts a Slack thread anchor, puts its permalink and a hidden request marker in the issue body, stores the Slack mapping in SQLite and replies with the issue link.

Build commands:

- `/markets build <issue>` - confirm and queue a build for an open issue with the `ready` label.
- `/markets job [id]` - show active, queued and recent jobs, or one job's detail.
- `/markets cancel <id>` - cancel a queued or running job.
- `/markets cleanup` - remove old failed, cancelled or orphaned worktrees.
- `/markets` or `/markets help` - command help.

Status replies appear in the channel. Health replies, help, usage errors, allowlist refusals, GitHub errors and confirmation cards appear only to the caller.

## Job flow

1. `/markets build 42` fetches issue 42 and returns a confirmation card with Confirm and Cancel buttons. Confirmations expire after 10 minutes.
2. Confirm queues a FIFO job and posts a root message in the channel. Later confirmations wait in SQLite while one job is active.
3. When the job starts, the bot fetches origin and creates branch `feat/issue-<number>-<slug>` from origin/develop plus a worktree under the bot state directory.
4. The bot starts an OpenCode build session in the worktree, using the build-feature workflow instructions. It posts thread updates on state changes and a heartbeat every 10 minutes.
5. When OpenCode asks a question through a form, the bot asks in the job thread and waits for the requester's reply. When OpenCode asks for permission, the bot posts Allow once, Allow always and Deny buttons.
6. On harness success, the bot looks up an open pull request for the job branch, stores the PR link and removes the successful worktree. Failed, cancelled and orphaned worktrees stay for inspection.
7. Job timeout defaults to 30 minutes. Timeout cancels the harness and marks the job failed.

## Worktree cleanup

Set `worktree_retention_days` in the config to change the default of 7 days.
An allowlisted user can run `/markets cleanup` to remove worktrees for failed,
cancelled or orphaned jobs finished at least the retention period ago. The
worker runs the same cleanup on startup and hourly.

Cleanup removes the worktree directory, the local git branch and the recorded
OpenCode session for each eligible job. It keeps job records, remote branches,
error diagnostics and Slack history. Active, queued, succeeded, recent and
unmanaged worktrees are skipped.

## Configuration

Create the local config file with the repository and allowlisted workspace IDs:

```toml
repo = "owner/name"
channel_ids = ["C..."]
user_ids = ["U..."]

# Optional:
job_timeout_minutes = 30
heartbeat_minutes = 10
worktree_retention_days = 7
state_db = "/path/to/jobs.sqlite3"
```

Environment variables override repository and allowlist values:

- `MARKETS_BOT_REPO`
- `MARKETS_BOT_CHANNEL_IDS` (comma-separated)
- `MARKETS_BOT_USER_IDS` (comma-separated)

Issue creation writes to GitHub, so the fine-grained token needs Issues read and write in addition to its status and pull request permissions.

Tokens are read from the credential directory when `$CREDENTIALS_DIRECTORY` is set, or from keyring service `markets-slack-bot` otherwise. The credential names are:

- `slack-bot-token`
- `slack-app-token`
- `github-token`

No token is read from configuration or written to logs.

## Slack app

The Slack app manifest is at `docs/specs/common/slack-bot-app-manifest.yaml`. It needs `channels:history`, the `message.channels` event subscription and interactivity enabled. Invite the bot to `#markets-bot`.

## Run

Run from the repository root because the bot creates git worktrees from the current checkout:

```bash
.venv/bin/markets-bot serve
```

The bot reads the local OpenCode service file at `$XDG_STATE_HOME/opencode/service.json` to find the OpenCode service URL and credential. It does not store a new credential for OpenCode. Job progress lines are written to stdout with tokens redacted.

For always-on use, render and install the systemd system units from src/clients/slack_bot/deploy/service.example.toml and install_units.py. Tokens come from systemd encrypted credentials. The config, credential sync, install, upgrade, log and recovery steps are in the [Slack bot service runbook](../../../docs/runbooks/slack-bot.md).

## Testing

- `make -C src/clients/slack_bot test` runs offline fixture tests.
- `make -C src/clients/slack_bot coverage` reports line coverage.
- `make -C src/clients/slack_bot e2e` runs the opt-in live checks against Slack, GitHub, the local OpenCode service and real git worktrees. It posts and deletes one Slack test message, checks a session start, status and cancel, and verifies one real cleanup removes an expired failed worktree and its local branch while keeping the remote branch and job record.

## Related docs

- Phase 1 spec: [`docs/specs/clients/slack_bot/status-commands.md`](../../../docs/specs/clients/slack_bot/status-commands.md)
- Phase 2 spec: [`docs/specs/clients/slack_bot/job-runner-build-triggers.md`](../../../docs/specs/clients/slack_bot/job-runner-build-triggers.md)
- Service runbook: [`docs/runbooks/slack-bot.md`](../../../docs/runbooks/slack-bot.md)
- Roadmap: [`docs/specs/common/slack-ops-roadmap.md`](../../../docs/specs/common/slack-ops-roadmap.md)
