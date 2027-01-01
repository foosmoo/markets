# Spec: Slack issue intake, search and updates

- **Slug:** issue-intake-search-updates
- **Project:** clients/slack_bot
- **Date:** 2026-12-21
- **Status:** building

## Request

Make Slack a fast entry point for the GitHub backlog. Allowlisted users can
create issues with confirmation, search and view issues, and update issue
fields. Store Slack mappings and deduplication state locally so retries do not
create duplicate issues.

## Scope

**In scope**

- Add `/markets new-issue <title>` with optional `| <body>` and an ephemeral
  confirmation card before any GitHub write.
- Post a Slack root message as the thread anchor, include its permalink and a
  hidden request marker in the new issue body, and store the mapping in SQLite.
- Extend `/markets issues` with text search and `key=value` filters. Add
  `/markets issue <number>` detail.
- Add issue update commands for comments, labels, assignees, open or closed
  state, and native status.
- Confirm destructive issue updates in Slack before any GitHub write.
- Add Issues read and write to the fine-grained GitHub token and document the
  required permissions.
- Store dedupe records, mappings and pending confirmations in SQLite.
- Cover offline happy paths, failures, duplicates, expiry and unauthorized
  users. Add opt-in live write tests against a dedicated test repo.
- Update the Slack app manifest usage hint and operator docs.

**Out of scope / non-goals**

- Automatic issue status and label changes during build jobs. That is #90.
- Message shortcuts or modal issue forms. These can be added later.
- Editing issue titles or bodies after creation.
- Remote or distributed state storage.
- Deleting GitHub issues.
- Changing the existing read-only status commands for pull requests.

## Decisions

| Topic | Decision |
| --- | --- |
| Creation entry point | Slash command only for now. Add message shortcuts later if needed. |
| Create command | `/markets new-issue <title>[ \| <body>]`. A title-only command creates empty free-form body content. The bot adds the Slack thread link and hidden request marker. Always confirm before writing. |
| GitHub backlink | Post a Slack root message as a thread anchor. Put its permalink in the new issue body with a hidden marker. Reply with the issue link and store the mapping in SQLite. |
| Search syntax | `/markets issues [text] [label=<label>] [assignee=<login>] [status=<slug>] [all=true]` with repeatable key filters. Add `/markets issue <number>` detail. |
| Native status slugs | `draft`, `backlog`, `todo`, `in-progress`, `in-review`, `done`, `not-planned`, `duplicate`. |
| Update confirmation | Confirm creating issues, close, reopen, status changes to done, not-planned or duplicate, label removal and unassignment. Comments, label additions, assignments and other status moves apply directly. |
| Authorization | Reuse the configured channel and user allowlists for all new commands and confirmation actions. |
| Dedupe | Store a request id, state and marker. Repeated confirmation clicks or retries return the existing result. Recover a timed-out create by finding the marker in the repo before creating again. |
| Test target | Unit and fixture tests run offline. Opt-in live write tests use a dedicated test repo selected with `MARKETS_BOT_REPO` and a token with Issues read and write. |
| Delivery | One shared write layer and one spec, delivered as three sequential PRs: intake, search and detail, then updates. |

## Commands

Create:

- `/markets new-issue <title>` shows a confirmation card for a title-only issue
  body plus Slack link and marker.
- `/markets new-issue <title> | <body>` adds free-form body text before the
  Slack link and marker.

Search and detail:

- `/markets issues` keeps the current open issue list output.
- `/markets issues cleanup` searches issue text and defaults to open issues.
- `/markets issues cleanup label=documentation assignee=foosmoo status=todo` combines
  an AND filter. `all=true` includes closed issues.
- `/markets issue 88` shows one issue with native status, state, labels,
  assignees and age.

Updates:

- `/markets issue 88 comment <text>`
- `/markets issue 88 label add <label>`
- `/markets issue 88 label remove <label>`
- `/markets issue 88 assign <login>`
- `/markets issue 88 unassign <login>`
- `/markets issue 88 close`
- `/markets issue 88 reopen`
- `/markets issue 88 status <slug>`

## Acceptance criteria

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| auth-1 | Given a channel or user outside the allowlist, when any new command or confirmation action arrives, then the bot refuses with an ephemeral reply and makes no GitHub or Slack write call. | X | `test_issue_auth_refuses_before_writes` | pending |
| store-1 | Given mappings, dedupe records or pending confirmations, when the bot restarts, then the SQLite store reloads them without losing state. | B7, X | `test_issue_store_restart_reload` | pending |
| create-1 | Given an allowlisted user sends `/markets new-issue <title>`, when handled, then the bot returns an ephemeral confirmation card with title and body preview and writes nothing to GitHub until confirmation. | B1, X | `test_new_issue_confirmation_has_no_side_effects` | pending |
| create-2 | Given confirmation, when the create succeeds, then the bot posts and updates a Slack root message, creates one issue with the optional body, Slack permalink and hidden marker, stores the mapping and replies with the issue link. | B1, B7, X | `test_new_issue_confirmed_creates_issue_and_mapping` | pending |
| create-3 | Given a title without `|`, when confirmed, then the issue body contains only the Slack link and marker. Given a body or invalid title or length, then text is preserved or an ephemeral usage error is returned with no write. | B3, X | `test_new_issue_body_parsing_and_validation` | pending |
| create-4 | Given duplicate confirmation clicks, duplicate Slack retries or a timed-out create that already reached GitHub, when retried, then the bot recovers by marker and returns the existing issue link without creating a duplicate. | B3, X | `test_new_issue_retries_are_idempotent` | pending |
| create-5 | Given GitHub create fails with auth, permission, rate limit, validation, server or timeout errors, when confirmation runs, then the bot returns a safe error, does not store a created mapping and allows a later retry. | B3, PRJ-degraded | `test_new_issue_github_failures_are_safe` | pending |
| search-1 | Given unfiltered `/markets issues`, when handled, then the existing open issue list behavior, ordering, cap and empty reply remain unchanged. | B5, B6 | `test_issue_search_keeps_existing_list_behavior` | pending |
| search-2 | Given text and key=value filters, when `/markets issues` runs, then filters combine with AND, repeatable labels and assignees work, open issues are default, `all=true` includes closed issues and results cap at 10 with a remaining count. | B1, B6, X | `test_issue_search_filters_and_cap` | pending |
| search-3 | Given invalid keys, empty values or invalid status slugs, when search runs, then the bot returns ephemeral usage with no GitHub call. | B3, B6 | `test_issue_search_validation` | pending |
| search-4 | Given `/markets issue <number>`, when handled, then the reply shows title link, native status, open or closed state, labels, assignees, age and a mapped Slack thread link. A pull request number or missing issue returns a clear ephemeral reply. | B1, X | `test_issue_detail_and_missing` | pending |
| search-5 | Given GitHub search, issue read or native status lookup fails, when search or detail runs, then the bot returns an ephemeral degraded result with no stale or fabricated data. | B3, PRJ-degraded | `test_issue_search_and_detail_degrade` | pending |
| update-1 | Given an allowlisted user sends a comment, label add, assign or non-destructive status command, when handled, then the bot calls the matching GitHub write once and replies with the result. | B1, X | `test_issue_update_direct_commands` | pending |
| update-2 | Given a close, reopen, destructive status, label remove or unassign command, when handled, then the bot shows an ephemeral confirmation card and makes no GitHub write until confirmation. | B1, X | `test_issue_destructive_update_requires_confirmation` | pending |
| update-3 | Given a confirmed destructive action, when executed, then the bot applies the change once, stores the operation result and repeated clicks return the stored result without a duplicate write. | B1, B3, X | `test_issue_confirmation_is_idempotent` | pending |
| update-4 | Given an expired, cancelled or wrong-user confirmation, when clicked, then the bot refuses safely and makes no write. | B3, X | `test_issue_confirmation_expiry_cancel_and_owner` | pending |
| update-5 | Given a native status change, when executed, then the bot resolves the status id from repository planning statuses and calls the GraphQL `setIssueStatus` mutation. Missing status or GraphQL failure returns a safe error. | B1, B3, PRJ-env | `test_issue_status_update_uses_graphql` | pending |
| update-6 | Given GitHub write failures with 401, 403, 404, 422, 429, 5xx or timeout, when an update runs, then the reply is safe ephemeral text and contains no traceback or secret. | B3, PRJ-degraded, PRJ-secrets | `test_issue_update_failures_degrade` | pending |
| docs-1 | Given the operator docs and Slack manifest, when reviewed, then command usage, token permissions, test repo setup and cleanup policy are documented and untrusted Slack text is escaped. | B6, PRJ-secrets | `test_issue_commands_documented` | pending |
| live-1 | Given `MARKETS_E2E=1`, flags pointing at a dedicated test repo and a token with Issues read and write, when live issue intake and update tests run, then they create an issue, verify backlink and marker, update/comment/status and close it. | PRJ-e2e, PRJ-env | `test_live_issue_intake_and_update_round_trip` | pending |
| suite-1 | Given each slice is complete, when `make test` runs, then all offline tests pass and live tests stay skipped by default. | B5, PRJ-degraded | `make test` | pending |

## Test plan

- Slice 1, intake: new `tests/clients/slack_bot/test_issue_intake.py` covers
  command parsing, confirmation, Slack anchor and permalink, SQLite mapping,
  marker recovery, duplicate retries, GitHub failures and authorization.
- Slice 2, search and detail: extend `tests/clients/slack_bot/test_commands.py`,
  `test_github.py`, `test_github_failures.py` and formatters. Cover dots and
  escaping in untrusted text, filters, validation and degraded status lookup.
- Slice 3, updates: new `tests/clients/slack_bot/test_issue_updates.py` covers
  direct commands, destructive confirmation, idempotency, expiry, native status
  GraphQL and write failures.
- Opt-in live: `test_live_issue_intake_and_update_round_trip` runs only with
  `MARKETS_E2E=1` and a dedicated test repo. It creates a marked issue and
  verifies fields, then closes it and leaves a clear cleanup note.

## Risks and deferred work

- Fine-grained PAT support for the GraphQL `setIssueStatus` mutation must be
  verified live against the test repo before slice 3 is accepted.
- Updating the fine-grained token and creating the test repo are manual steps.
  Token rotation must update the keyring and boxmine encrypted credential.
- GitHub search indexing can lag after writes. Marker recovery uses repository
  issue listing when needed, not search alone.
- Slack message shortcuts and issue modals are deferred.
- Rate limits use GitHub's defaults and a clear degraded reply. No retry queue.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| auth-1 | `test_issue_auth_refuses_before_writes` passed. | pass |
| store-1 | `test_issue_store_restart_reload` and `test_new_issue_retries_are_idempotent` passed. | pass |
| create-1 | `test_new_issue_confirmation_has_no_side_effects` passed. | pass |
| create-2 | `test_new_issue_confirmed_creates_issue_and_mapping` passed. | pass |
| create-3 | `test_new_issue_body_parsing_and_validation` passed. | pass |
| create-4 | `test_new_issue_retries_are_idempotent` passed, including timeout recovery by marker. | pass |
| create-5 | `test_new_issue_github_failures_are_safe`, `test_new_issue_slack_anchor_failures_are_safe` and `test_create_issue_failures_are_safe` passed. | pass |
| search-1 | Pending | pending |
| search-2 | Pending | pending |
| search-3 | Pending | pending |
| search-4 | Pending | pending |
| search-5 | Pending | pending |
| update-1 | Pending | pending |
| update-2 | Pending | pending |
| update-3 | Pending | pending |
| update-4 | Pending | pending |
| update-5 | Pending | pending |
| update-6 | Pending | pending |
| docs-1 | `test_issue_commands_documented` passed for the README, runbook and manifest. | pass |
| live-1 | Pending | pending |
| suite-1 | `make test` passed. Slack bot tests: 110 passed, 4 skipped offline. | pass |

## Build log

- Review completed on 2026-12-21.
- Scope decisions closed with the user before spec drafting.
- Spec drafted for three sequential PR slices.
- Slice 1 implemented: new-issue command, confirmation, Slack anchor, hidden
  marker, retry recovery, SQLite mappings and dedupe, GitHub create client,
  token permission docs and manifest hint. Offline tests pass. Live write test
  remains pending until the dedicated test repo and token are ready.
