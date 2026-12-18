# Spec: Read-only status commands for the Slack bot

- **Slug:** status-commands
- **Project:** clients/slack_bot
- **Date:** 2026-12-18
- **Status:** done

## Request

Add the Phase 1 Slack bot service for the markets repo. The bot listens on
Socket Mode for `/markets` slash commands and returns read-only status from
GitHub. Commands cover open pull requests, one pull request and open issues. It
uses the existing Slack bot app, allowlisted channel and users, and the
keyring-stored tokens. It never writes to GitHub or the repository.

## Scope

**In scope**

- New Python package at src/clients/slack_bot/, with tests at
  tests/clients/slack_bot/, console script `markets-bot`, and package Makefile
  targets.
- Socket Mode bot using the official Slack SDK through `slack_bolt`, with bot
  token and app-level token read from the OS keyring.
- Local non-secret config at `$XDG_CONFIG_HOME/markets-bot/config.toml`
  (default `~/.config/markets-bot/config.toml`), with environment overrides.
  Workspace IDs stay out of the repository.
- `/markets prs`, `/markets pr <number>`, `/markets issues`, and `/markets`
  help. Accept `123` or `#123` for the pull request number.
- GitHub reads through the REST API using `httpx` and the keyring-stored
  fine-grained token. All GitHub requests are GET requests.
- Slack allowlist checks on channel ID and user ID before any GitHub call.
- Slack `mrkdwn` replies. Status results use in-channel replies. Help, usage
  errors, refusals and errors use ephemeral replies.
- Clear degraded messages for GitHub failures, including partial data on PR
  detail when only CI or review data fails.
- Fixture tests for GitHub responses, formatter tests with a fixed clock, and an
  opt-in live test gated by `MARKETS_E2E=1`.
- README updates in the root README.md and src/clients/slack_bot/README.md.
  Register the project in the root Makefile and package list.

**Out of scope / non-goals**

- GitHub issue creation, updates, comments, labels or closing. That is Phase 2.
- Build triggers, OpenCode sessions, worktrees or pull request creation. That is
  Phase 3.
- SQLite state, thread mappings or event deduplication. Phase 1 is stateless.
- GitHub Projects queries, GraphQL review decisions, branch protection checks,
  or third-party check runs.
- Slack Canvas, Slack Lists, mentions, direct messages or message shortcuts.
- Deployment, service supervision, retries, metrics or a kill switch. That is
  Phase 4.

## Decisions

| Topic | Decision | Status |
| --- | --- | --- |
| Package location | Package at src/clients/slack_bot/, tests in tests/clients/slack_bot/, spec at docs/specs/clients/slack_bot/status-commands.md. | Decided 2026-12-18 |
| Slack runtime library | Use `slack_bolt` for Socket Mode and slash command dispatch. Keep command parsing, formatting and GitHub calls in plain modules for tests. | Decided 2026-12-18 |
| GitHub access | Use `httpx` REST calls with the `github-token` keyring entry. Do not run the `gh` subprocess in the bot. | Decided 2026-12-18 |
| Configuration | Read non-secret settings from `$XDG_CONFIG_HOME/markets-bot/config.toml` (default `~/.config/markets-bot/config.toml`). Allow environment overrides `MARKETS_BOT_REPO`, `MARKETS_BOT_CHANNEL_IDS` and `MARKETS_BOT_USER_IDS`. Keep workspace IDs out of the repo. | Decided 2026-12-18 |
| Token lookup | Use fixed keyring service `markets-slack-bot` with accounts `slack-bot-token`, `slack-app-token` and `github-token`. Tests inject a fake secret provider. | Decided 2026-12-18 |
| Result visibility | Successful status replies are in-channel. Help, usage errors, allowlist refusals and GitHub errors are ephemeral. | Decided 2026-12-18 |
| List cap | List commands show at most 10 items and state how many more exist. Sort open PRs and open issues by number ascending. | Decided 2026-12-18 |
| CI state | Read GitHub Actions runs and commit statuses for the PR head SHA. Show one overall state using failing, running, passing, then no checks priority. In `/markets pr`, also show one short line per workflow or status context with its state. Lists show the overall state only. | Decided 2026-12-18 |
| Review state | Read pull request reviews. Use each reviewer's latest non-dismissed review. Any current changes requested gives changes requested. Otherwise any approval gives approved. Otherwise pending. | Decided 2026-12-18 |
| Timeout | Each GitHub request uses a 10 second timeout and no retry loop. Acknowledge the slash command immediately, then post the result. | Decided 2026-12-18 |
| Dependency pin | Pin the tested `slack_bolt` and `slack_sdk` versions exactly in requirements.txt. | Decided 2026-12-18 |

## Acceptance criteria

Prefixes: `cfg-*`, `sec-*`, `auth-*`, `cmd-*`, `prs-*`, `pr-*`, `issues-*`,
`ci-*`, `rev-*`, `deg-*`, `fmt-*`, `ro-*`, `live-*`, `suite-1`.

The local config file has keys `repo`, `channel_ids` and `user_ids`. For
example: `repo = "foosmoo/markets"`, `channel_ids = ["C..."]` and
`user_ids = ["U..."]`.

Sources: `B1`-`B8` = TDD baseline, `PRJ-*` = project-mandatory from AGENTS.md,
`X` = elicited from the user.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| cfg-1 | Given a local config file with repo, channel_ids and user_ids, when config loads, then it uses those values without writing them to the repo. | B7, X | `test_config_file_load` | pending |
| cfg-2 | Given environment overrides with comma-separated lists, when config loads, then they override the file values and trim whitespace; given a missing or invalid config, it returns a clear configuration error naming the file or field. | PRJ-env | `test_config_env_override_and_errors` | pending |
| sec-1 | Given keyring entries exist, when tokens load, then the bot reads the three accounts from service `markets-slack-bot`, and no token appears in config values, replies or logs. | PRJ-secrets | `test_tokens_come_from_keyring`, `test_logs_redact_tokens` | pending |
| auth-1 | Given a slash command from a user or channel outside the allowlist, when handled, then the bot returns an ephemeral refusal and makes no GitHub request. | X | `test_unauthorized_channel_and_user_refused` | pending |
| cmd-1 | Given `/markets`, `/markets help` or an unknown subcommand, when handled, then the bot returns usage for prs, pr and issues and makes no GitHub request. | B3 | `test_help_and_unknown_command` | pending |
| cmd-2 | Given `/markets pr` with a missing or non-numeric number, when handled, then the bot returns an ephemeral usage error and makes no GitHub request; given `#42` or `42`, it treats the number as 42. | B3 | `test_pr_argument_validation` | pending |
| prs-1 | Given open PR fixtures, when `/markets prs` runs, then the reply has number, title link, author, head to base branch, CI state, review state and age for each PR, sorted by number ascending. | X | `test_open_prs_list` | pending |
| prs-2 | Given more than 10 open PRs, when `/markets prs` runs, then it lists the first 10 and states the remaining count; given zero open PRs, it says there are no open pull requests. | B3 | `test_open_prs_limit_and_empty` | pending |
| pr-1 | Given one PR with reviews and Actions data, when `/markets pr 42` runs, then the reply has state, draft marker, title link, author, branches, CI state, review state and age. | X | `test_pr_detail` | pending |
| pr-2 | Given GitHub returns 404 for the requested PR, when `/markets pr 42` runs, then the bot returns an ephemeral not-found message and no traceback. | B3 | `test_pr_not_found` | pending |
| issues-1 | Given an issues response that includes a pull request item, when `/markets issues` runs, then it excludes the pull request, lists open issues with number, title link, labels, assignees and age, caps at 10 and handles an empty list. | X | `test_open_issues` | pending |
| ci-1 | Given Actions runs and commit status fixtures, when CI state is computed, then the overall state uses failing, running, passing, then no checks priority and mixed states resolve correctly. | B3, PRJ-degraded | `test_ci_state_aggregation` | pending |
| ci-2 | Given several workflows or status contexts for a PR head SHA, when `/markets pr 42` runs, then it shows one short line per workflow or context with its state; `/markets prs` shows only the overall state. | X | `test_ci_workflow_detail` | pending |
| rev-1 | Given review fixtures, when review state is computed, then the latest non-dismissed review per reviewer is used, changes requested beats approval, and no qualifying review gives pending. | B3 | `test_review_state` | pending |
| deg-1 | Given GitHub times out, returns 5xx, 401/403, 429 or malformed JSON, when a command runs, then the reply is an ephemeral error naming the failure class and contains no stale or fabricated status. | PRJ-degraded | `test_github_failures_degrade` | pending |
| deg-2 | Given PR core data succeeds but the CI or review request fails, when `/markets pr 42` runs, then the reply shows core PR data and marks the failed section unavailable. | PRJ-degraded | `test_pr_detail_partial_degradation` | pending |
| fmt-1 | Given a title, branch or label contains Slack control characters, when formatted, then `&`, `<` and `>` are escaped and the text cannot create a mention or injected link. | B3, PRJ-secrets | `test_slack_text_escaping` | pending |
| ro-1 | Given any Phase 1 command, when exercised with a fake GitHub transport, then every GitHub request is a GET and no repository or GitHub write occurs. | X | `test_github_requests_are_read_only` | pending |
| live-1 | Given `MARKETS_E2E=1` and real keyring tokens, when the live test runs, then it validates Slack bot and app credentials, fetches live repo status from GitHub, posts a test reply to `C0CTU84N065`, and deletes that message. | PRJ-e2e, PRJ-env | `test_live_status_round_trip` | pending |
| suite-1 | Given the finished change, when `make test` and `make coverage` run, then the full suite passes offline, includes tests/clients/slack_bot and the new package targets run from the root Makefile. | B5 | `make test`, `make coverage` | pending |

## Test plan

- New tests live in tests/clients/slack_bot/. Use pytest with
  `httpx.MockTransport` for GitHub responses and realistic JSON fixtures under
  tests/clients/slack_bot/fixtures/.
- Exercise config file and env loading, command parsing, allowlist checks,
  GitHub reads, CI and review state logic, and Slack markdown formatting
  directly with a fake responder. Keep the Bolt adapter thin and test its
  wiring with a stub.
- Inject a fixed clock into age formatting so relative ages are deterministic.
- Cover failure paths with a timeout, 500, 401, 403, 429, malformed JSON and a
  partial PR detail failure. Assert that no substitute status is rendered.
- The live test is opt-in with `MARKETS_E2E=1`. It is skipped when the gate is
  unset and fails clearly when keyring credentials are missing.
- Manual live check: start `.venv/bin/markets-bot serve`, run `/markets prs`,
  `/markets pr <number>` and `/markets issues` in #markets-bot, and compare the
  replies with GitHub.

## Risks and deferred work

- Fine-grained personal access tokens cannot read the Checks API. CI status
  comes from Actions runs and commit statuses. Third-party check runs stay
  invisible until a GitHub App is added in Phase 4.
- Review state does not prove CODEOWNER approval. GraphQL review decision and
  branch rule checks are deferred.
- GitHub rate-limit handling does not cache status or retry. Large lists are
  capped rather than paged.
- Slack message editing, pagination and interactive actions are deferred.
- Socket Mode reconnection relies on Bolt defaults until Phase 4 hardens the
  service.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| cfg-1 | `test_config_file_load` in tests/clients/slack_bot/test_config.py. | pass |
| cfg-2 | `test_config_env_override_and_errors` in tests/clients/slack_bot/test_config.py. | pass |
| sec-1 | `test_tokens_come_from_keyring` and `test_logs_redact_tokens` in tests/clients/slack_bot/test_secrets.py. | pass |
| auth-1 | `test_unauthorized_channel_and_user_refused` in tests/clients/slack_bot/test_commands.py. | pass |
| cmd-1 | `test_help_and_unknown_command` in tests/clients/slack_bot/test_commands.py. | pass |
| cmd-2 | `test_pr_argument_validation` in tests/clients/slack_bot/test_commands.py. | pass |
| prs-1 | `test_open_prs_list` in tests/clients/slack_bot/test_commands.py. | pass |
| prs-2 | `test_open_prs_limit_and_empty` in tests/clients/slack_bot/test_commands.py. | pass |
| pr-1 | `test_pr_detail` in tests/clients/slack_bot/test_commands.py. | pass |
| pr-2 | `test_pr_not_found` in tests/clients/slack_bot/test_commands.py. | pass |
| issues-1 | `test_open_issues` in tests/clients/slack_bot/test_commands.py and test_github.py. | pass |
| ci-1 | `test_ci_state_aggregation` in tests/clients/slack_bot/test_github.py. | pass |
| ci-2 | `test_ci_workflow_detail` in tests/clients/slack_bot/test_commands.py. | pass |
| rev-1 | `test_review_state` in tests/clients/slack_bot/test_github.py. | pass |
| deg-1 | `test_github_failures_degrade` in tests/clients/slack_bot/test_github_failures.py. | pass |
| deg-2 | `test_pr_detail_partial_degradation` in tests/clients/slack_bot/test_commands.py. | pass |
| fmt-1 | `test_slack_text_escaping` in tests/clients/slack_bot/test_commands.py and test_formatting.py. | pass |
| ro-1 | `test_github_requests_are_read_only` in tests/clients/slack_bot/test_github.py. | pass |
| live-1 | `test_live_status_round_trip` passed with `MARKETS_E2E=1`; posted and deleted one message in #markets-bot. | pass |
| suite-1 | `make test` passed for all projects; `make -C src/clients/slack_bot coverage` ran at 88 percent total coverage. | pass |

Manual check: `/markets prs` in #markets-bot returned the expected "No open
pull requests." reply. A 5 second startup smoke run of `markets-bot serve`
stayed running without an error. The Slack Bolt handler is covered by app
wiring and live credential tests.

## Build log

- Tests were written first and failed with stubs before implementation.
- Added `slack_bolt==1.31.2` and `slack_sdk==3.52.0` to requirements.txt.
- Added the package, console script, Makefile and README entries.
- Updated existing packaging contract tests to include clients/slack_bot in the
  root aggregate project list.
- Offline suite: 24 passed, 1 skipped for tests/clients/slack_bot.
- Live suite: `MARKETS_E2E=1` passed.
- Manual Slack check: `/markets prs` in #markets-bot returned no open PRs.
- Full `make test` passed. `ruff check` and `ruff format --check` passed.
