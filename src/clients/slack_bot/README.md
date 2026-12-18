# slack_bot

![building](../../../docs/assets/badges/building.svg)

Phase 1 read-only Slack bot for the markets repo. It accepts `/markets` slash commands over Socket Mode and answers from GitHub.

Package: `src/clients/slack_bot/`. Tests: `tests/clients/slack_bot/`.

The bot runs on the local workstation in Socket Mode. Slack and GitHub tokens live in the OS keyring. Non-secret settings live in `$XDG_CONFIG_HOME/markets-bot/config.toml`, or `~/.config/markets-bot/config.toml` by default.

```bash
# from the repository root
make install
make -C src/clients/slack_bot test
```

## Commands

- `/markets prs` - open pull requests with author, branches, CI state, review state and age.
- `/markets pr <number>` - one pull request with CI workflow detail and review state.
- `/markets issues` - open issues with labels, assignees and age.
- `/markets` or `/markets help` - command help.

Status replies appear in the channel. Help, usage errors, allowlist refusals and GitHub errors appear only to the caller. Lists show the first 10 items and state how many remain.

## Configuration

Create the local config file with the repository and allowlisted workspace IDs:

```toml
repo = "owner/name"
channel_ids = ["C..."]
user_ids = ["U..."]
```

Environment variables override the file:

- `MARKETS_BOT_REPO`
- `MARKETS_BOT_CHANNEL_IDS` (comma-separated)
- `MARKETS_BOT_USER_IDS` (comma-separated)

Tokens are read from keyring service `markets-slack-bot`:

- `slack-bot-token`
- `slack-app-token`
- `github-token`

No token is read from configuration or written to logs.

## Run

```bash
.venv/bin/markets-bot serve
```

The service reads GitHub only. All Phase 1 GitHub calls are GET requests. It never writes to GitHub or the repository.

## Testing

- `make -C src/clients/slack_bot test` runs offline fixture tests.
- `make -C src/clients/slack_bot coverage` reports line coverage.
- `make -C src/clients/slack_bot e2e` runs the opt-in live check against Slack and GitHub. It posts one test message in the configured channel and deletes it.

## Related docs

- Spec: [`docs/specs/clients/slack_bot/status-commands.md`](../../../docs/specs/clients/slack_bot/status-commands.md)
- Roadmap: [`docs/specs/common/slack-ops-roadmap.md`](../../../docs/specs/common/slack-ops-roadmap.md)
