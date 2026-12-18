# Spec: Slack operations roadmap

- **Slug:** slack-ops-roadmap
- **Project:** common
- **Date:** 2026-12-17
- **Status:** roadmap agreed; decisions recorded

## Request

Define a roadmap for a Slack bot that manages the markets repo. Record the
open decisions before implementation.

The Slack bot is a service that receives Slack commands and acts on the repo
and GitHub. GitHub Issues and pull requests stay the source of truth. Slack is
the fast command surface.

## Constraints

- The current Slack workspace is on the free plan. Do not depend on Slack
  Canvas or Lists. Those features are unavailable in this workspace.
- A person reviews and merges pull requests. The bot never merges.
- Slack message text is untrusted input.

## Roadmap

### Phase 1: Read-only status commands

Prove the Slack to GitHub status path with no writes.

- Add a separate Slack bot app with bot scopes, slash commands or mentions.
- Add commands such as `/markets prs`, `/markets pr <number>` and
  `/markets issues`.
- Answer from `gh` or the GitHub API. Do not use a model call for status.
- Show PR author, branch, CI state, review state, age and link.
- Restrict use to allowlisted channels and users. Use a read-only GitHub token.
- Return a clear message when GitHub is unavailable.

Exit signal: status answers match GitHub, no command can write, and fixture
tests cover normal and failed GitHub responses.

### Phase 2: Issue intake, query and updates

Make GitHub Issues the backlog and Slack the fast entry point.

- Create an issue from a Slack command or a message action. Reply with the
  issue link.
- Query and search issues from Slack.
- Update labels, assignees, comments and state. Ask before destructive changes.
- Start with labels: backlog, ready, in-progress and blocked.
- Use GitHub as the source of truth. Store only Slack thread mappings and
  deduplication state locally.
- Make retries idempotent so duplicate Slack events do not create duplicate
  issues.

Exit signal: create, query and update work on a test repo, links work both
ways, and permissions are documented.

### Phase 3: Build triggers

Turn a ready issue into an OpenCode session and a pull request.

- Trigger from an issue or Slack thread, such as `/markets build <issue>`.
- Require explicit confirmation and an allowlisted user.
- Create an isolated branch or worktree, then start an OpenCode session.
- Follow the existing build-feature workflow: clarify scope and acceptance
  criteria, write the spec, test first, target develop and open a PR.
- Post progress and the PR link in the Slack thread. Support status and cancel.
- Limit concurrency. Reject work on dirty or conflicting worktrees.
- The bot never merges.

Exit signal: one issue goes from Slack trigger to an open PR with a linked
thread. Offline tests cover agent error, test failure and PR conflict. One
opt-in live end-to-end run passes.

### Phase 4: Bot service design and hardening

Make the bot reliable enough to run continuously.

- Choose the deployment host and Slack connection mode. Socket Mode avoids
  public ingress. Events API needs an HTTPS endpoint.
- Define the Slack adapter, command router, GitHub client, OpenCode client, job
  queue, state store and audit log.
- Choose GitHub credentials and secret storage. Use environment variables or
  the OS keyring.
- Add idempotency, rate limits, retries, job recovery and a kill switch.
- Add structured logs with redaction, a health check, basic metrics and a
  runbook.
- Document backup and upgrade behavior.
- Add contract tests with fake Slack, GitHub and OpenCode services.

Exit signal: the service runs continuously under the documented runbook, with
clear recovery steps and observable failures.

## Decisions

| Decision | Choice | Rationale | Status |
| --- | --- | --- | --- |
| Slack app | Create a separate bot app with its own bot scopes and allowlists. | Keeps the user-token OpenCode Slack plugin separate from the repo bot. | Decided 2026-12-17 |
| Connection mode | Use Socket Mode. | Avoids public HTTPS ingress on the local workstation. | Decided 2026-12-17 |
| Hosting | Run on this workstation for Phases 1 and 2. Revisit an always-on host in Phase 4. | Fastest path to test the commands. | Decided 2026-12-17 |
| GitHub access | Use a repo-scoped fine-grained token for fooosmoo/markets, stored in the environment or OS keyring. | Limits access and fits one user. Revisit a GitHub App in Phase 4 if needed. | Decided 2026-12-17 |
| Backlog model | Use GitHub Issues with labels backlog, ready, in-progress and blocked. Add Projects later if needed. | Simple to query and automate. | Decided 2026-12-17 |
| Access policy | Only the repo owner, fooosmoo, may trigger issue writes and builds. Limit status reads to a dedicated allowlisted channel. | Smallest initial blast radius. | Decided 2026-12-17 |
| OpenCode integration | Use the OpenCode service API with one isolated worktree per job. | Reuses the existing service and keeps jobs separate. | Decided 2026-12-17 |
| State storage | Keep GitHub as the source of truth. Use local SQLite only for Slack thread mappings and dedupe state. | Avoids duplicating backlog state. | Decided 2026-12-17 |

## Guardrails

- GitHub remains the source of truth.
- Build triggers need confirmation from an allowlisted user.
- Slack content is untrusted input.
- Secrets stay in environment variables or the OS keyring.
- Failed GitHub, Slack or OpenCode calls return clear error messages.

## Phase 1 prerequisites

- [x] Dedicated Slack channel: #markets-bot (C0CTU84N065).
- [x] Slack bot manifest: docs/specs/common/slack-bot-app-manifest.yaml.
- [x] Slack bot app created from the manifest and installed to the workspace.
- [x] Slack bot token and app-level token stored in the OS keyring.
- [x] Repo-scoped read-only fine-grained GitHub token stored in the OS keyring.

## Next step

Write the Phase 1 spec for read-only status commands. Cover the commands,
output format, allowlist, GitHub access and tests.
