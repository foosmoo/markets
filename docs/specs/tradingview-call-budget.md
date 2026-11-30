# Spec: TradingView call-budget ledger and `--dry-run`

- **Slug:** tradingview-call-budget
- **Project:** tradingview
- **Date:** 2026-11-30
- **Status:** draft

## Request

TradingView's Premium plan allows **50 MCP server requests per day**, and nothing
on the wire reports the remaining balance — the `x-ratelimit-limit` /
`x-ratelimit-remaining` headers are a short-window request counter that recovers
within a session (observed 496 → 499). So the CLI records its own tool calls
locally, reports today's usage against the cap, warns as the cap approaches, and
offers `--dry-run` so a call can be rehearsed without spending one.

The count is honestly partial: calls made from Claude, ChatGPT or any other MCP
client on the same account are invisible to it, and `usage` says so.

## Scope

**In scope**

- `src/tradingview/budget.py`: a ledger of tool calls at
  `$TRADINGVIEW_STATE_DIR/usage.json`, defaulting to
  `$XDG_STATE_HOME/tradingview/usage.json` (`~/.local/state/tradingview/…`).
- Every dispatched `tools/call` is recorded as `{t, tool, outcome}`; entries
  older than a retention window are trimmed on write.
- A `tradingview usage` subcommand: today's count against the cap, the remaining
  balance, and the UTC day it covers; `--json` for the raw object.
- The cap comes from `--limit`, else `$TRADINGVIEW_DAILY_LIMIT`, else **50**.
- Warnings at 80% and at the cap, printed to **stderr** — the same channel the
  other three tools use for warnings, with no syslog side channel.
- `--dry-run` on every typed wrapper and on `call`: print the tool and the JSON
  arguments, dispatch nothing, record nothing, need no tokens.

**Out of scope / non-goals**

- Reading the true server-side balance (it is not exposed) or scraping a plan
  page.
- Counting calls made by other MCP clients, or resetting the server's counter.
- **Blocking** a call past the cap: the ledger is an estimate, so it warns only.
- A logging framework or syslog. Durable, machine-readable logging (for any
  tool, not just this one) is a repo-wide concern and would be its own spec.
- Alerts, watchlists and the other unwrapped tools (separate work).

## Decision register

| ID | Question | Resolution |
| --- | --- | --- |
| D1 | Where does the ledger live? | `$XDG_STATE_HOME/tradingview/usage.json`; `TRADINGVIEW_STATE_DIR` replaces that tool directory outright, as `IBP_DATA_DIR` does for ibp. Non-secret runtime state that is safe to delete; `config` is for user-authored settings such as the credential store. |
| D2 | What does it count? | Only `tools/call` requests that are dispatched. `tools list` is neither counted nor recorded (it is a `tools/list`, not a tool call); whether it consumes a server request is unverified (R4). |
| D3 | Day boundary? | **UTC midnight.** TradingView's own reset is undocumented; UTC is the likeliest backend convention. |
| D4 | Near the cap? | Warn to **stderr** at 80% and 100%; never refuse. No syslog: the other tools do not use one, and the audience is the person at the terminal. |
| D5 | Cap source? | `--daily-cap` (a **global** flag — `--limit` is already taken per subcommand, e.g. screener rows), else `$TRADINGVIEW_DAILY_LIMIT`, else 50 (Premium). |
| D6 | What is a "spent" call? | One that reaches the server: a success, or a server-side rejection (`success: false`), or a failure *after* dispatch. A call aborted before dispatch (no tokens) is not recorded. |
| D7 | Retention? | Trim to the last 14 days on write, so the file stays bounded. |

## Acceptance criteria

Prefixes: `ledger-*`, `usage-*`, `warn-*`, `dryrun-*`, `cap-*`, `suite-1`. The
`Test` column references the cases in the [Test plan](#test-plan).

Source tags: `B1`-`B8` = TDD baseline, `PRJ-*` = project-mandatory (`AGENTS.md`),
`X` = elicited from the user.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| ledger-1 | Given a successful tool call, when it finishes, then the ledger holds one entry naming the tool. | B1 | T1 | pass |
| ledger-2 | Given the server rejects a call (`success: false`), when it finishes, then it is still recorded — the request was spent. | B1, D6 | T2 | pass |
| ledger-3 | Given a failure *after* dispatch (a dead endpoint), when the call finishes, then it is recorded. | B3, D6 | T3 | pass |
| ledger-4 | Given no stored tokens, when a data command runs, then nothing is recorded and the existing `auth login` error is unchanged. | B3, D6 | T4 | pass |
| ledger-5 | Given an unwritable state directory, when a tool call runs, then the call still succeeds and one warning is printed; nothing raises. | PRJ-degraded | T5 | pass |
| ledger-6 | Given entries older than the retention window, when the ledger is written, then only the window remains. | PRJ-degraded, D7 | T6 | pass |
| ledger-7 | Given any ledger file, when inspected, then it holds no token material. | PRJ-secrets | T7 | pass |
| usage-1 | Given calls recorded today (UTC), when `usage` runs, then it reports the count against the cap and exits 0. | B1 | T8 | pass |
| usage-2 | Given calls recorded yesterday, when `usage` runs, then they are excluded from today's count. | B1, D3 | T9 | pass |
| usage-3 | Given no ledger file, when `usage` runs, then it reports `0 of 50` and exits 0. | B3 | T10 | pass |
| usage-4 | Given a ledger, when `usage --json` runs, then stdout parses as JSON carrying the count, cap, remaining and the covered UTC day. | B6 | T11 | pass |
| usage-5 | Given `usage`, when it reports, then the payload flags that only this CLI's calls are included. | B6, X | T12 | pass |
| warn-1 | Given the count crosses 80%, when that call finishes, then one warning is written to stderr. | B1, D4 | T13 | pass |
| warn-2 | Given the count reaches the cap, when that call finishes, then the cap warning is written to stderr. | B1, D4 | T14 | pass |
| warn-3 | Given a warning fires, when the call completes, then it still ran and its exit code is unchanged. | B3, D4 | T15 | pass |
| dryrun-1 | Given a typed wrapper with `--dry-run`, when it runs, then the tool and JSON arguments are printed, the server sees no request, and nothing is recorded. | B1 | T16 | pass |
| dryrun-2 | Given `call … --dry-run`, when it runs, then the same holds for the generic path. | B1 | T17 | pass |
| dryrun-3 | Given no stored tokens, when `--dry-run` runs, then it still prints the plan and exits 0. | B3 | T18 | pass |
| cap-1 | Given `--daily-cap` or `$TRADINGVIEW_DAILY_LIMIT`, when set, then `usage` reports against it rather than 50. | B1, D5 | T19 | pass |
| suite-1 | Given the change, when `make test` runs, then the whole suite passes offline and `make coverage` still runs. | B5 | `make test` | pass |

**Recorded as not applicable**

- *End-to-end layer:* no new external service is contacted; the change is local
  bookkeeping. The live path is already covered by the gated e2e.
- *Environment-specific:* there is no testnet; D3 notes that the UTC boundary may
  disagree with TradingView's undocumented reset.
- *Idempotency:* the ledger is append-only; re-running `usage` changes nothing.

## Test plan

### Harness

| Fake | File | Purpose |
| --- | --- | --- |
| `tmp_state` | `tests/tradingview/conftest.py` | Points `TRADINGVIEW_STATE_DIR` at `tmp_path`, so no test touches the real ledger. |
| `FakeMcpServer` | `tests/tradingview/fakes.py` | Existing loopback MCP server, reused for the dispatched/not-dispatched distinction. |

### Test cases

| ID | Suite | Test case | Expected outcome | Proves |
| --- | --- | --- | --- | --- |
| T1 | `test_budget.py` | `test_successful_call_is_recorded` | One entry, naming the tool. | ledger-1 |
| T2 | `test_budget.py` | `test_rejected_call_is_recorded` | A `success: false` call leaves an entry. | ledger-2 |
| T3 | `test_budget.py` | `test_failure_after_dispatch_is_recorded` | A dead endpoint still records the attempt. | ledger-3 |
| T4 | `test_budget.py` | `test_call_without_tokens_is_not_recorded` | No entry; the `auth login` error is unchanged. | ledger-4 |
| T5 | `test_budget.py` | `test_unwritable_state_dir_does_not_break_the_call` | Call succeeds; one warning; exit code unchanged. | ledger-5 |
| T6 | `test_budget.py` | `test_old_entries_are_trimmed` | Only the retention window survives a write. | ledger-6 |
| T7 | `test_budget.py` | `test_ledger_holds_no_secrets` | A ledger written after a call contains no token value. | ledger-7 |
| T8 | `test_usage.py` | `test_usage_reports_today` | `N of 50 used today`. | usage-1 |
| T9 | `test_usage.py` | `test_usage_excludes_previous_days` | Yesterday's entries are not counted. | usage-2 |
| T10 | `test_usage.py` | `test_usage_without_a_ledger` | `0 of 50`, exit 0. | usage-3 |
| T11 | `test_usage.py` | `test_usage_json` | Object with count, cap, remaining, day. | usage-4 |
| T12 | `test_usage.py` | `test_usage_flags_its_scope` | The payload marks the count as this-CLI-only. | usage-5 |
| T13 | `test_budget.py` | `test_warns_once_at_eighty_percent` | Exactly one stderr warning. | warn-1 |
| T14 | `test_budget.py` | `test_warns_at_the_cap` | The cap warning names the cap. | warn-2 |
| T15 | `test_budget.py` | `test_warning_does_not_change_the_outcome` | The call ran; exit code unchanged. | warn-3 |
| T16 | `test_dry_run.py` | `test_dry_run_makes_no_request` | Printed tool + JSON args; fake saw no calls; ledger untouched. | dryrun-1 |
| T17 | `test_dry_run.py` | `test_dry_run_generic_call` | Same for `call`. | dryrun-2 |
| T18 | `test_dry_run.py` | `test_dry_run_needs_no_tokens` | Prints the plan, exit 0. | dryrun-3 |
| T19 | `test_usage.py` | `test_cap_override` | `--limit`/env change the reported cap. | cap-1 |

## Risks and deferred work

`R*` = risk; `F*` = deferred.

| ID | Item | Disposition | Status |
| --- | --- | --- | --- |
| R1 | The count is this-CLI-only; other MCP clients are invisible, so 50 recorded calls is not 50 account calls. | `usage` says so explicitly (`usage-5`). | accepted |
| R2 | The UTC reset may not match TradingView's boundary; a call near midnight could be miscounted. | Documented in the runbook; the ledger keeps timestamps so a boundary change is a one-line fix. | open |
| R3 | Two CLI runs at once could race the read-modify-write. | Write to a temp file and `os.replace` (atomic); last writer wins. A lock file is deferred. | mitigated |
| R4 | `tools list` may also consume a server request. | Neither counted nor recorded (D2); revisit if evidence appears. | open |
| F1 | Blocking past the cap, or a `--force`. | Not now (D4). | deferred |
| F2 | Counting other clients' calls. | Not possible without a server-side balance. | deferred |
| F3 | Durable/machine-readable logging (syslog, journald) for any tool. | Repo-wide concern; its own spec if wanted. | deferred |

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| ledger-1..7 | `test_budget.py` (T1–T7) pass. Mutation: dropping the recording on success flips `test_successful_call_is_recorded` to fail. | pass |
| usage-1..5, cap-1 | `test_usage.py` (T8–T12, T19) pass. | pass |
| warn-1..3 | T13–T15 pass. Mutation: emptying the threshold list flips `test_warns_once_at_eighty_percent` to fail. | pass |
| dryrun-1..3 | `test_dry_run.py` (T16–T18) pass. Mutation: disabling the `--dry-run` branch flips all three to fail. | pass |
| suite-1 | `make test` passes offline (383 + the new cases); `make coverage` runs. | pass |

## Build log

- Phase 1-2: framed from the live run — the plan cap is 50/day, the wire exposes
  no balance, so the CLI keeps its own ledger; location, counting rule, boundary
  and warning behaviour agreed (D1–D7). Syslog was dropped in favour of stderr
  for consistency with the other three tools (D4).
- Built `budget.py` (read/trim/record, thresholds, `summary`) and wired the CLI:
  globals `--daily-cap` and `--dry-run`, a `usage` subcommand, and recording at
  the single dispatch point (`_run`), so every wrapper and `call` is covered by
  construction. Two deviations from the drafted spec, both recorded above: the
  cap flag is `--daily-cap` because `--limit` is already a per-subcommand row
  limit, and `tools list` is not recorded at all rather than
  recorded-but-uncounted (D2, R4).
- Three mutation checks: disabling `--dry-run`, emptying the threshold list, and
  dropping the success recording each fail their tests.
