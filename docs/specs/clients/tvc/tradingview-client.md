# Spec: TradingView MCP client (`tvc`)

> **Renamed (2026-12-05):** this client now lives at `src/clients/tvc/` (package
> `clients.tvc`, console script `tvc`); see
> [`package-taxonomy.md`](package-taxonomy.md). The `src/tradingview/` paths
> below are kept as the record of the original build.

- **Slug:** tradingview-client
- **Project:** tradingview (new package)
- **Date:** 2026-11-30
- **Status:** done

## Request

Add a new `src/tradingview/` package: a personal, on-demand Python client for the
official TradingView MCP server (`https://mcp.tradingview.com/mcp`). It logs in
with a TradingView account over OAuth 2.1 (browser flow, tokens in the OS
keyring), then exposes the server's read-only tools through a `tradingview` CLI
— typed subcommands for the common ones plus a generic `call` that reaches any
tool. The protocol work rides on the official MCP Python SDK (`mcp==2.3.0`); we
are a *consumer* of an MCP, not an MCP server, so nothing here is named after the
protocol.

## Scope

**In scope**

- New package `src/tradingview/` with tests in `tests/tradingview/`, its own
  `Makefile`, and a `tradingview` console script (+ `python -m tradingview`).
- OAuth 2.1 client wiring on top of the SDK's `OAuthClientProvider`: a
  keyring-backed `TokenStorage`, a loopback redirect/callback handler, and a
  `connect(server_url)` helper around the streamable-HTTP transport.
- `auth login` / `auth status` / `auth logout`.
- Client layer: session bring-up, `tools list`, and `call <tool> --args <json>`.
- Typed read-only wrappers: `ohlcv`, `search`, `symbol`, `technicals`,
  `screener`, `news`. Table output by default, `--json` for the raw payload.
- Repository wiring: `pyproject.toml` packages/entry point, root `Makefile`
  aggregate, README section, AGENTS.md layout note.
- A gated live end-to-end test (read-only) against the real server.

**Out of scope / non-goals**

- **Write tools** (watchlists, alerts, Pine `create`/`update`). Deferred to a
  separate spec, and would need an explicit guard flag.
- **Persisting market data.** No caching of quotes/bars/screener results to
  `data/`, a database or any dataset — the TradingView terms forbid bulk
  collection and storage. Fetch on demand, print, discard.
- **Automated trading / webhooks.** Out of scope and forbidden by the terms.
- A separate reusable `mcp_client` package: the generic layer stays inside
  `tradingview/` until a second MCP consumer exists, then it is extracted.
- Publishing the package to an index; any change to the three existing projects.

## Decision register

Resolved before the build; kept here as the record of what was agreed and why.

| ID | Question | Resolution |
| --- | --- | --- |
| D1 | Build an MCP or consume one? | Consume. No package/script named `*mcp*`. |
| D2 | Where does it live? | `src/tradingview/`, flat, matching `ibp`/`rebalance_arb`. |
| D3 | Transport implementation? | Official `mcp` SDK; the SDK already implements OAuth 2.1 (discovery, DCR, PKCE, refresh). We only add storage + the browser callback. |
| D4 | Token storage? | OS keyring via the SDK's `TokenStorage` protocol. No plaintext fallback. |
| D5 | v1 tool breadth? | Typed wrappers for the common read-only tools + generic `call` for the rest. |
| D6 | Console script? | `tradingview`. |
| D7 | Live e2e? | Yes, read-only, gated by `MARKETS_E2E=1`. |
| D8 | Delivery? | Committed spec, one feature branch → PR into `develop`. |
| D9 | Reusable generic layer now? | No; inside `tradingview/` until a second server appears. |

## Acceptance criteria

Prefixes: `auth-*`, `client-*`, `tool-*`, `cli-*`, `pkg-*`, `e2e-*`, `env-*`,
`suite-1`. The `Test` column references the test cases defined in the
[Test plan](#test-plan) (`T*`), which is the single place a case's name and
expected outcome are stated.

Source tags: `B1`-`B8` = TDD baseline, `PRJ-*` = project-mandatory
(`AGENTS.md`), `X` = elicited from the user.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| auth-1 | Given a completed login against the loopback auth server, when tokens are persisted, then the keyring holds them and no token material is written to disk in plaintext. | PRJ-secrets | T1, T2 | pass |
| auth-2 | Given valid stored tokens, when a data command runs, then the browser is not opened and the call proceeds. | B1 | T3 | pass |
| auth-3 | Given a fake authorization server, when `auth login` runs, then discovery, client registration, the PKCE exchange and token persistence complete and the flow is actually executed (not string-matched). | PRJ-exec | T4 | pass |
| auth-4 | Given the keyring backend is unavailable, when `auth login` runs, then it exits non-zero with a clear message and stores nothing (no file fallback). | PRJ-degraded | T5 | pass |
| auth-5 | Given no stored tokens, when any data command runs, then it exits non-zero pointing at `tradingview auth login`. | B3 | T6 | pass |
| auth-6 | Given stored tokens, when `auth status` runs, then it reports presence/expiry and prints no token material. | B4, X | T7 | pass |
| auth-7 | Given a stored session whose access token has lapsed, when a command runs, then it refreshes silently — discovering the token endpoint first if it has to — rather than demanding a new login. | B1, PRJ-degraded | T26 | pass |
| auth-8 | Given the endpoints learned at login are stored, when the access token lapses, then the refresh reuses them with no discovery round trip. | B1 | T27 | pass |
| auth-9 | Given discovery is needed and fails, when the refresh cannot proceed, then the error names discovery rather than telling the user to log in. | PRJ-degraded | T28 | pass |
| human-1 | Given `-H|--human`, when a daily, weekly or monthly `ohlcv` runs, then `t` renders as `YYYY-MM-DD` (UTC) and no epoch appears. | B1 | T29 | pass |
| human-2 | Given `-H|--human`, when an intraday `ohlcv` runs, then `t` renders as `YYYY-MM-DD HH:MM` (UTC). | B1 | T29 | pass |
| human-3 | Given `-H|--human`, when `news` runs, then `published` renders as `YYYY-MM-DD HH:MM`; without the flag both keep their epochs. | B1 | T30 | pass |
| client-1 | Given the fake MCP server, when the session is entered, then initialize + `tools/list` run and the tool list is returned. | PRJ-exec | T8 | pass |
| client-2 | Given the fake server, when `call <tool> --args` runs, then the tool's `structured_content` is returned. | B1 | T9 | pass |
| client-3 | Given the server returns `is_error=True`, when a tool is called, then the CLI exits non-zero and prints the error text; no data is fabricated. | B3, PRJ-degraded | T10 | pass |
| client-4 | Given the gateway returns a rate/plan limit, when a tool is called, then the message names the limit and the exit code is non-zero. | B3, PRJ-degraded | T11 | pass |
| client-5 | Given a transport/network failure, when a tool is called, then it exits non-zero with the error surfaced. | B3, PRJ-degraded | T12 | pass |
| client-6 | Given an unknown tool name, when `call` is used, then the error is surfaced rather than a traceback. | B3 | T13 | pass |
| tool-1 | Given the fake server, when `ohlcv SYMBOL` runs, then bars render as a table and `--json` emits the same payload as JSON. | B1, B6 | T14 | pass |
| tool-2 | Given the fake server, when `search QUERY` runs, then symbol/description/exchange are printed. | B4 | T15 | pass |
| tool-3 | Given the fake server, when `technicals SYMBOL` runs, then the rating snapshot is printed. | B4 | T16 | pass |
| tool-4 | Given the fake server, when `screener` runs with filters, then rows and `totalCount` are printed. | B4 | T17 | pass |
| tool-5 | Given the fake server, when `news SYMBOL` runs, then headlines are printed. | B4 | T18 | pass |
| cli-1 | Given the CLI, when `--help` runs on it and on each subcommand, then the subcommands and their flags are listed. | B6 | T19 | pass |
| cli-2 | Given any data command, when `--json` is passed, then stdout parses as JSON. | B6 | T20 | pass |
| cli-3 | Given success and each failure path, when a command finishes, then the exit code is 0 / non-zero as specified. | B6 | T21 | pass |
| pkg-1 | Given the package, when installed, then the `tradingview` console script and `python -m tradingview` both run. | B5, PRJ-exec | T22 | pass |
| pkg-2 | Given the tooling, when `make test` and `make -C src/tradingview test` run, then both execute the package tests. | B5 | T23 | pass |
| pkg-3 | Given `pyproject.toml`, when inspected, then the package and entry point are declared and coverage includes `src/tradingview`. | B5 | T24 | pass |
| e2e-1 | Given `MARKETS_E2E=1` and a logged-in paid account, when a few read-only calls run against the real server, then they return well-formed data. | PRJ-e2e | T25 | pass |
| env-1 | Given TradingView publishes no testnet, when the suite runs, then the only environment exercised is the live one, and plan-tier variation is covered by the limit/`notice` handling. | PRJ-env | T11 | pass |
| suite-1 | Given the change, when `make test` runs, then the whole suite passes offline and `make coverage` still runs. | B5 | `make test`, `make coverage` | pass |

**Recorded as not applicable**

- *Idempotency*: v1 is read-only; the only side effects are keyring writes, and
  `auth login` is safe to re-run.
- *Data correctness*: prices, units and timezones are the server's, surfaced
  verbatim; the client does no recomputation.
- *Compatibility*: new package, no prior public surface.

## Test plan

### Harness

| Fake | File | Purpose |
| --- | --- | --- |
| `FakeKeyring` | `tests/tradingview/fakes.py` | In-memory `keyring` double (monkeypatched), plus a helper that asserts nothing was written to disk. |
| `FakeAuthServer` | `tests/tradingview/fakes.py` | Loopback `http.server` serving the discovery, DCR and token endpoints, so the OAuth flow runs for real. |
| `FakeMcpServer` | `tests/tradingview/fakes.py` | A real `mcp.server.MCPServer` with canned tools on a loopback port, so the client speaks the actual protocol. |

### Test cases

| ID | Suite | Test case | Expected outcome | Proves |
| --- | --- | --- | --- | --- |
| T1 | `test_auth.py` | `test_tokens_are_stored_in_the_keyring` | Tokens are written through `TokenStorage` into the `FakeKeyring`. | auth-1 |
| T2 | `test_auth.py` | `test_no_token_material_hits_disk` | After a login, no file under the temp HOME contains the access/refresh token. | auth-1 |
| T3 | `test_auth_flow.py` | `test_valid_tokens_do_not_open_a_browser` | With valid stored tokens, the redirect handler is never invoked and the call proceeds. | auth-2 |
| T4 | `test_auth_flow.py` | `test_login_runs_the_full_flow` | Against `FakeAuthServer`, discovery → DCR → PKCE exchange → persist all execute. | auth-3 |
| T5 | `test_auth.py` | `test_unavailable_keyring_refuses_and_stores_nothing` | No backend → non-zero exit, clear message, no file fallback created. | auth-4 |
| T6 | `test_cli.py` | `test_data_command_without_tokens_points_at_login` | No tokens → non-zero exit naming `tradingview auth login`. | auth-5 |
| T7 | `test_cli.py` | `test_auth_status_redacts_token_material` | `auth status` reports presence/expiry, prints no token material. | auth-6 |
| T8 | `test_client.py` | `test_session_lists_tools_from_the_fake_server` | initialize + `tools/list` return the fake server's tool names. | client-1 |
| T9 | `test_cli.py` | `test_generic_call_returns_structured_content` | `call <tool> --args` prints the fake tool's `structured_content`. | client-2 |
| T10 | `test_cli.py` | `test_tool_error_is_surfaced_nonzero` | `is_error=True` → non-zero exit, error text printed, no fabricated data. | client-3 |
| T11 | `test_client.py` | `test_rate_limit_is_reported` | A rate/plan-limit response names the limit and exits non-zero. | client-4, env-1 |
| T12 | `test_client.py` | `test_transport_failure_is_surfaced` | A dropped/failed transport exits non-zero with the error surfaced. | client-5 |
| T13 | `test_cli.py` | `test_unknown_tool_is_surfaced` | Unknown tool → error message, not a traceback. | client-6 |
| T14 | `test_tools.py` | `test_ohlcv_table_and_json` | Bars render as a table; `--json` emits the same payload as JSON. | tool-1 |
| T15 | `test_tools.py` | `test_search_prints_symbols` | Symbol, description and exchange are printed. | tool-2 |
| T16 | `test_tools.py` | `test_technicals_prints_ratings` | The rating snapshot is printed. | tool-3 |
| T17 | `test_tools.py` | `test_screener_prints_rows` | Rows and `totalCount` are printed. | tool-4 |
| T18 | `test_tools.py` | `test_news_prints_headlines` | Headlines are printed. | tool-5 |
| T19 | `test_cli.py` | `test_help_lists_subcommands` | Root and per-subcommand `--help` list subcommands and flags. | cli-1 |
| T20 | `test_cli.py` | `test_json_output_is_parseable` | `--json` stdout parses with `json.loads`. | cli-2 |
| T21 | `test_cli.py` | `test_exit_codes` | Success exits 0; each failure path exits non-zero. | cli-3 |
| T22 | `test_packaging.py` | `test_module_and_script_entrypoints` | `python -m tradingview` and the `tradingview` script both run. | pkg-1 |
| T23 | `test_packaging.py` | `test_root_aggregates_tradingview` | `make test` runs the package tests; `make -C src/tradingview test` exists and runs them. | pkg-2 |
| T24 | `test_packaging.py` | `test_packaging_declared` | `pyproject.toml` declares the package, entry point and coverage source. | pkg-3 |
| T25 | `test_e2e_tradingview.py` | `test_live_readonly_calls` | Gated live: a few read-only calls return well-formed data. | e2e-1 |
| T26 | `test_auth_flow.py` | `test_an_expired_token_is_refreshed_not_re_authorized` | The token endpoint is called with `grant_type=refresh_token`; no browser opens. | auth-7 |
| T27 | `test_auth_flow.py` | `test_login_persists_the_metadata_for_later_refreshes`, `test_refresh_uses_the_stored_metadata_without_discovery` | The endpoints are stored at login and reused, with no discovery request. | auth-8 |
| T28 | `test_auth_flow.py` | `test_discovery_failure_is_named_not_reported_as_logged_out` | A discovery failure raises an error naming discovery. | auth-9 |
| T29 | `test_human_dates.py` | `test_daily_and_longer_intervals_print_a_date_only`, `test_intraday_intervals_print_the_time`, `test_the_human_flag_renders_dates`, `test_the_human_flag_works_after_the_subcommand` | Daily+ prints a date, intraday prints date + time, and the flag works on either side of the subcommand. | human-1, human-2 |
| T30 | `test_human_dates.py` | `test_news_always_shows_the_time`, `test_without_the_flag_the_epochs_are_untouched` | News shows date + time; without the flag nothing changes. | human-3 |

### Dependencies

- Add `mcp==2.3.0` and `keyring` to `requirements.txt`. The `mcp` tree is large
  (`httpx2`, starlette, uvicorn, jsonschema, pyjwt, opentelemetry-api) and is
  accepted as a `bandit`/`pip-audit` surface.

## Risks and deferred work

`R*` = risk (uncertainty to manage); `F*` = deferred work (intentionally not now).

| ID | Item | Disposition | Status |
| --- | --- | --- | --- |
| R1 | Client/auth wiring unverified: how `OAuthClientProvider` attaches to the streamable-HTTP transport (`http_client=` vs `auth=`). | Confirmed by slice 1's spike: `streamable_http_client(url, http_client=AsyncClient(auth=provider))`. | mitigated |
| R2 | `mcp` v2 API is young; the released `2.3.0` may differ from the `main` source read. | Pin `2.3.0` exactly; a bump is its own change. | mitigated |
| R3 | Keyring needs a desktop session (Secret Service); CI has none. | `FakeKeyring` in tests; `auth-4` covers the no-backend path; live e2e needs a local session. | mitigated |
| R4 | Terms of use are restrictive (personal use, no bulk, no automated trading). | Design is on-demand and stores nothing; a reviewer confirms no caching path creeps in. | open |
| R5 | TradingView's edge (CloudFront) answers 403 to HTTP requests with **no User-Agent**. The SDK builds the OAuth discovery and registration requests from scratch, so they carry none: AS-metadata discovery 403'd and registration fell back to `mcp.tradingview.com/register` (404), failing the login. | Fixed — a request hook gives every request a `markets-tradingview/…` User-Agent, and the fake auth server now mirrors the 403. | mitigated |
| R6 | The plan limit is advertised in `x-ratelimit-limit` / `x-ratelimit-remaining` response headers (500 on the account used here); the body/status shape when the limit is exhausted is still unseen. | The client turns a limit into a non-zero exit; pin the exhausted shape in the live run. | open |
| F1 | Write tools (watchlists, alerts, Pine create/update). | Separate spec, behind an explicit guard flag. | deferred |
| F2 | Extraction of a shared `mcp_client` package. | When a second MCP consumer appears. | deferred |
| F3 | Richer output formatting beyond table/JSON. | Later, if needed. | deferred |

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| auth-1..6 | `make -C src/tradingview test` (26 passed, 1 skipped). Mutation: making `_write` swallow keyring errors flips `test_unavailable_keyring_refuses_and_stores_nothing` to fail. | pass |
| client-1..6 | Same suite. Mutation: ignoring `result.is_error` in `_emit` flips `test_tool_error_is_surfaced_nonzero` to fail. | pass |
| tool-1..5 | T14–T18 pass. | pass |
| cli-1..3 | T19–T21 pass. Mutation: disabling the `--json` branch flips `test_json_output_is_parseable` to fail. | pass |
| pkg-1..3 | T22–T24 pass (console script and `python -m` both run; root `make test` aggregates). | pass |
| e2e-1 | Live login verified as far as the authorize step: discovery, dynamic client registration (a `client_id` is issued) and the authorization URL — with the loopback redirect and `scope=mcp:read mcp:tools` — all succeed. The gated test itself awaits the browser approval. | partial |
| auth-7 | T26 passes. Verified live: `tools list` succeeds against the real server from a two-day-old session, i.e. the refresh really fired. | pass |
| auth-8, auth-9 | T27/T28 pass. Mutation: ignoring the stored metadata flips T27 to fail. Verified live: `oauth_metadata` was absent, `tools list` refreshed and persisted `token_endpoint: https://www.tradingview.com/mcp/oauth/token`, so later refreshes need no discovery. | pass |
| human-1..3 | T29/T30 pass. Mutation: making `format_ohlcv` ignore `human` flips the date tests. | pass |
| live-r5 | Live run exposed the UA-less 403 (R5); `test_oauth_requests_carry_a_user_agent` and `test_login_runs_the_full_flow` fail when the hook is removed. | pass |
| env-1 | T11 covers the limit path; review note: TradingView publishes no testnet. | pass |
| suite-1 | `make test` → 303 + 29 + 13 + 26 passed, 9 skipped (4 projects); `make coverage` runs; tradingview coverage 82%. | pass |

## Build log

- Phase 1-2: framed as an MCP *consumer*; agreed `src/tradingview/`, the `mcp`
  SDK, keyring storage, read-only v1, gated live e2e, one PR.
- Slice 1 (spike): installed `mcp==2.3.0` + `keyring`, confirmed the released API
  (`Client`, `OAuthClientProvider`, `TokenStorage`, `streamable_http_client(url,
  http_client=AsyncClient(auth=provider))`) and that a Secret Service keyring
  backend is present here. R1 closed.
- Slice 2 (auth): `auth.py` on the SDK provider — a keyring `TokenStorage`, a
  loopback redirect handler, and `login/logout/status`. Tests T1–T7.
- Slice 3 (client/cli): `client.py` (`list_tools`, `call_tool`, error
  translation) and `cli.py` (argparse, `--json`, exit codes). Tests T8–T13,
  T19–T21.
- Slice 4 (tools): `tools.py` formatters and the typed wrappers. Tests T14–T18.
- Slice 5 (packaging/docs): entry point, root Makefile, README/AGENTS, `Makefile`
  target; gated live test T25.
- Two findings the tests forced out: the fake auth server had to protect **POST**
  (not just GET) `/mcp`, since that is what the MCP client sends; and the MCP
  transport collapses a non-2xx status into a generic JSON-RPC error, so the
  rate-limit path can only key on the error **message** — the real gateway's
  status/message shape remains unverified (A3), to be confirmed by the live e2e.
- First live login attempt failed at registration with `404 {"detail":"Not
  Found"}`. Traced by logging every outgoing request: the requests the SDK's
  OAuth flow yields carry **no** User-Agent (and none of the client defaults),
  and TradingView's CloudFront answers 403 to UA-less requests — my own `curl`
  to the same URL got 200. Discovery of the AS metadata therefore 403'd (it is
  served from `www.tradingview.com`, not the MCP host), so the provider fell
  back to its legacy `<server-origin>/register` guess instead of the real
  `registration_endpoint`. Fixed with a request hook that fills in a User-Agent.
  Live facts captured: the AS metadata lives at
  `https://www.tradingview.com/.well-known/oauth-authorization-server`, the
  resource metadata at `…/oauth-protected-resource/mcp` (the root path is
  deprecated), DCR succeeds, and responses carry `x-ratelimit-*` headers.
- First live calls (about ten, against the real server) confirmed the documented
  tool set — **38 tools** — but the names are **prefixed** (`mcp-tv-*`,
  `mcp-watchlist-*`). The bare documented names still resolve as aliases on the
  gateway, at the cost of a "not listed by server" warning on every call, so the
  wrappers use the canonical names. The results arrive as
  `{"data": ..., "success": true}`, and an application failure is
  `{"error": ..., "success": false}` *inside* a successful MCP result — so the
  CLI unwraps `data` and treats `success: false` as an error. `run_screener`
  requires a filter/preset/symbolset (checked locally to save a call). Payloads
  captured from the server are recorded in
  `tests/tradingview/fixtures/live_payloads.json` and rendered by
  `test_live_shapes.py`. The gated e2e ran while the access token was still live,
  so it did **not** exercise a refresh — see the next bullet for what that hid.
- A later live run showed every command bouncing to "not logged in" once the
  access token lapsed, despite a stored refresh token. Two SDK gaps: `_initialize`
  never sets `token_expiry_time`, and `is_token_valid()` reads a `None` expiry as
  valid forever — so the stale token was sent and the request 401'd into a full
  re-authorization; and `_refresh_token` builds its URL from `oauth_metadata`,
  which the SDK only discovers *inside* that 401 branch, so it guessed
  `<server-origin>/token` and got 404 (the real endpoint is
  `https://www.tradingview.com/mcp/oauth/token`). Fixed with an
  `ExpiryAwareProvider` that restores the expiry on load and runs the SDK's own
  discovery before a refresh, plus `KeyringTokenStorage.get_tokens` reporting the
  *remaining* lifetime. Note httpx's `send()` does not merge client-level headers
  into a pre-built request, so the discovery client needs the request hook — a
  `headers=` argument is silently ignored and the edge answers 403. Verified
  live: `tools list` succeeds from a two-day-old session.
- Hardened the refresh path after a live flake (the gated e2e failed once,
  unreproducibly, in 1.5s): the endpoints discovered at login are now persisted
  (keyring `:oauth_metadata`) and reused, so a refresh needs no discovery round
  trip and cannot be broken by one failing. When discovery *is* needed and fails,
  `DiscoveryFailed` names discovery instead of surfacing as "not logged in".
  Live-verified: the endpoint
  (`https://www.tradingview.com/mcp/oauth/token`) is written on the first refresh
  and reused after.
- Added `-H|--human` after the e2e showed raw epoch columns: `t` renders as
  `YYYY-MM-DD` for daily and longer bars and `YYYY-MM-DD HH:MM` for intraday, and
  news `published` always gets date + time. The **interval** decides, not a
  midnight check, because daily bars carry the session open — 14:30 UTC for NYSE,
  13:30 across the DST boundary. The short form is `-H` because argparse reserves
  `-h` for help, and `--json` is untouched (it stays raw).
