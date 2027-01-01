# Spec: Slack operations roadmap

- **Slug:** slack-ops-roadmap
- **Project:** common
- **Date:** 2026-12-17
- **Status:** Phase 1 and Phase 2 done; Phase 3 and Phase 4 in progress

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

### Phase 1: Read-only status commands (done)

Prove the Slack to GitHub status path with no writes.

- Built `/markets prs`, `/markets pr <number>` and `/markets issues`.
- Added allowlist checks, read-only GitHub access, degraded messages and tests.
- Spec: docs/specs/clients/slack_bot/status-commands.md.

Exit signal: met. Status answers match GitHub, no command can write, and
fixture tests cover normal and failed GitHub responses.

### Phase 2: Local job runner and build triggers (done)

Turn an existing GitHub issue into a harness-built pull request.

- Trigger from an existing GitHub issue, such as `/markets build <issue>`.
  Issue creation stays in the GitHub UI until Phase 4.
- Require explicit confirmation through Slack interactivity and an allowlisted
  user.
- Keep a local SQLite job store with harness-independent fields: job id, repo,
  work item, requester, Slack thread, state, worktree, branch, base ref,
  timestamps, result PR URL and error.
- Keep harness-specific details, such as an OpenCode session reference, in an
  adapter-owned metadata field or separate table. Do not make them part of job
  identity or core lifecycle.
- Put harness operations behind an adapter boundary: start job, read status,
  stream updates and cancel. The first adapter uses the OpenCode service API.
- Create one isolated branch and worktree per job. Run one job at a time, add a
  timeout, support cancel and define restart recovery.
- Follow the build-feature workflow: clarify scope and acceptance criteria,
  write the spec, test first, target develop and open a PR. The bot never
  merges.
- Post progress, status and the PR link in the Slack thread. Add status and
  cancel commands.
- Update the existing fine-grained GitHub token with Contents read and write,
  Pull requests read and write, Issues read, Actions read and Commit statuses
  read.

Exit signal: met. Shipped in PR #73. A live build of issue #71 opened PR #72.
The Phase 2 spec is docs/specs/clients/slack_bot/job-runner-build-triggers.md.

### Phase 3: Production service and operations (in progress)

Make the bot reliable enough to run continuously.

Tracking issue: #87. Closed work: #86 (service deployment, #96), #88 (worktree cleanup, #97).

- Choose the always-on deployment host and process supervision.
- Tune Socket Mode reconnect behavior. Handle job recovery after restart.
- Add rate limits, structured logs with redaction, a health check, basic
  metrics and a kill switch.
- Document backup, upgrade and recovery behavior in a runbook.
- Add contract tests with fake Slack, GitHub and harness services.
- Revisit a GitHub App if token limits or multi-user access require it.

Exit signal: the service runs continuously under the documented runbook, with
clear recovery steps and observable failures.

### Phase 4: Service expansion: issue intake and updates (in progress)

Make Slack a fast entry point for the GitHub backlog.

Tracking issues: #89, #90, #91. Issue creation shipped in #98. Search, detail and updates remain.

- Create an issue from a Slack command or message action. Reply with the issue
  link. Creating issues in the GitHub UI stays supported.
- Query and search issues from Slack.
- Update labels, assignees, comments and state. Ask before destructive changes.
- Use native GitHub issue statuses for workflow: Backlog, Todo, In progress,
  In review, Done, Not planned and Duplicate.
- Use native GitHub issue types Feature, Task and Bug. Use documentation and
  dependencies labels where they add context, plus issue:blocked for blocked
  work. Follow the label scheme from #91.
- Store Slack thread mappings and deduplication state locally.
- Make retries idempotent so duplicate Slack events do not create duplicate
  issues.
- Add Issues read and write to the existing fine-grained GitHub token.
- Manage issue workflow state during the build lifecycle: move the issue from
  Todo to In progress when a build starts, set In review when a PR opens, and
  define failure and cancellation transitions.
- Follow the label scheme from #91: native issue types, issue: and pr: exception
  labels, and no labels that duplicate native GitHub state or issue types.
- Retire the legacy ready label after the build trigger reads Todo status in
  #90.
- Reuse the confirmation, job state and operational foundation from Phases 2
  and 3.

Exit signal: create, query and update work on a test repo, links work both
ways, and permissions are documented.

## Decisions

| Decision | Choice | Rationale | Status |
| --- | --- | --- | --- |
| Slack app | Create a separate bot app with its own bot scopes and allowlists. | Keeps the user-token OpenCode Slack plugin separate from the repo bot. | Decided 2026-12-17 |
| Connection mode | Use Socket Mode. | Avoids public HTTPS ingress on the local workstation. | Decided 2026-12-17 |
| Hosting | Run on this workstation for Phases 1 and 2. Choose an always-on host in Phase 3. | Fastest path to test the commands. | Decided 2026-12-18 |
| GitHub access | Use a repo-scoped fine-grained token for fooosmoo/markets, stored in the OS keyring. Update the existing token permissions per phase. Revisit a GitHub App in Phase 3 if needed. | Limits access and fits one user. | Decided 2026-12-18 |
| Issue intake timing | Build triggers use existing GitHub issues created in the GitHub UI. Slack issue intake and updates come in Phase 4. | Operationalize the core trigger loop before expanding the Slack command surface. | Decided 2026-12-18 |
| Backlog model | Use GitHub Issues with native issue statuses (Backlog, Todo, In progress, In review, Done, Not planned, Duplicate), native issue types (Feature, Task, Bug), and labels only for extra context and exceptions (documentation, dependencies, issue:blocked). Add Projects later if needed. | Uses native workflow state, issue types and the #91 label scheme. | Revised 2027-01-01 |
| Access policy | Only the repo owner, fooosmoo, may trigger issue writes and builds. Limit status reads to a dedicated allowlisted channel. | Smallest initial blast radius. | Decided 2026-12-17 |
| Harness integration | Use a harness adapter boundary. The first adapter uses the OpenCode service API with one isolated worktree per job. | Keeps job records independent from any one coding harness. | Decided 2026-12-18 |
| State storage | Keep GitHub as the source of truth. Use local SQLite for job records, adapter-owned harness metadata, Slack thread mappings and dedupe state. | Keeps durable work items in GitHub while local runtime state stays flexible. | Decided 2026-12-18 |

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

Finish the remaining Phase 3 and Phase 4 work tracked under Feature #108. #87
covers the remaining operations controls, #89 covers issue search and updates,
and #90 covers build lifecycle status and labels.
