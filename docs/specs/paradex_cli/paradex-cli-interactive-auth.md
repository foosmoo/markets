# Spec: Paradex Interactive Authentication and RPI Quote Routing

- **Slug:** paradex-cli-interactive-auth
- **Project:** paradex-cli
- **Date:** 2026-12-17
- **Status:** done

## Request

`paradex-cli` currently authenticates through `paradex-py` using default "Pro" sessions (`POST /v1/auth/{pubkey}` without `token_usage`) and fetches standard API quote endpoints (`/bbo/{market}` and `/orderbook/{market}`). Those sessions cannot match **Retail Price Improvement** (RPI, retail-only maker quotes with tighter spreads and zero interactive taker fees) and cannot see RPI quotes on Paradex testnet or mainnet. Default `paradex-cli` to stateless `interactive` mode (`token_usage=interactive`), add mutually exclusive `--interactive` and `--pro` CLI flags plus `PARADEX_AUTH_MODE=interactive|pro` (and `PRO=1` / `INTERACTIVE=1` in `src/paradex_cli/Makefile`), route `bbo`, `orderbook`, and order preview **Best Bid and Offer** (BBO, top resting bid and ask quotes) reads to `/interactive` in `interactive` mode (and standard paths in `pro` mode), surface `token_usage` in `auth status` and order previews, and verify a real filled **Immediate Or Cancel** (IOC) buy and `--reduce-only` close on live Paradex testnet under `MARKETS_E2E=1`.

## Scope

**In scope**

- `src/paradex_cli/credentials.py`:
  - Leave the `credentials.json` disk schema and all read, write, and migration functions untouched (zero persistent auth-mode state on disk).
  - Add `DEFAULT_AUTH_MODE = "interactive"`, `VALID_AUTH_MODES = ("interactive", "pro")`, `normalise_auth_mode(value)`, and an in-memory `auth_mode: str = DEFAULT_AUTH_MODE` field on `Credential` (validated in `__post_init__`) so `_load_credential(ctx)` carries `ctx.auth_mode` through existing 3-argument `make_authenticated_client(ctx.env, credential, ctx.timeout)` call sites.
- `src/paradex_cli/client.py`:
  - Add `auth_params_for_mode(auth_mode) -> dict[str, str] | None` returning `{"token_usage": "interactive"}` for `"interactive"` and `None` for `"pro"`, plus `market_book_target(market, auth_mode)` returning `f"{market}/interactive"` for `"interactive"` and `market` for `"pro"`.
  - Add `_build_l2_client` so `ParadexL2` and `ParadexSubkey` pass `auth_params={"token_usage": "interactive"}` when in `interactive` mode while keeping `ws_enabled=False`, custom `_JsonGuardClient`, and test `Recorder` compatibility intact.
- `src/paradex_cli/formatting.py`, `src/paradex_cli/cmd_auth.py`, `src/paradex_cli/cmd_markets.py`, `src/paradex_cli/cmd_orders.py`, and `src/paradex_cli/cli.py`:
  - Add `auth_mode: str = "interactive"` to `Context`.
  - Add mutually exclusive `--interactive` and `--pro` flags inside `_add_global_options` (accepted before or after subcommands) and stateless `resolve_auth_mode(*, interactive: bool = False, pro: bool = False) -> str` with precedence `--interactive`/`--pro` > `PARADEX_AUTH_MODE` > `"interactive"`. Invalid `PARADEX_AUTH_MODE` values or conflicting flags fail non-zero before touching credentials or the network, matching `PARADEX_ENV`.
  - Overlay `ctx.auth_mode` inside `_load_credential(ctx)` so all 3-argument `make_authenticated_client` call sites and existing unit-test monkeypatches keep working unchanged.
  - Surface `token_usage` (`interactive` or `pro`) in `auth status` (including `auth status --check`) and in `order plan`, `order place`, and `order modify` previews (`token usage` row in human output and `"token_usage"` in `--json`).
  - Route `bbo`, `orderbook`, and order preview BBO fetches to `/bbo/{market}/interactive` and `/orderbook/{market}/interactive` in `interactive` mode and standard `/bbo/{market}` and `/orderbook/{market}` in `pro` mode, with no silent fallback between modes on failure.
- `src/paradex_cli/Makefile`, `src/paradex_cli/README.md`, and `docs/runbooks/paradex-e2e.md`:
  - Add `PRO=1` and `INTERACTIVE=1` wrapper flags in `src/paradex_cli/Makefile`.
  - Document `interactive` vs `pro` mode, RPI routing, `300ms` speed bump, retail rate limits, and CLI switches in quasi-STE with zero em-dashes.
- Tests (`tests/paradex_cli/test_interactive_auth.py`, `fakes.py`, `test_paradex_cli.py`, `test_sdk_integration.py`, `test_notional_sizing.py`, `test_paradex_e2e.py`):
  - Offline unit, SDK `httpx.MockTransport`, degraded-path, and doc/Makefile tests, plus a live `MARKETS_E2E=1` testnet test verifying the interactive **JSON Web Token** (JWT) `"token_usage": "interactive"` claim, interactive BBO, filled `IOC` buy, and `--reduce-only` IOC close restoring the pre-test position.

**Out of scope / non-goals**

- Persisting `auth_mode` in `credentials.json` or adding an `auth mode` subcommand (explicitly rejected in favor of stateless Option 1).
- WebSocket interactive connections (`ws_enabled` stays `False`).
- Posting `instruction="RPI"` maker orders (CLI order placement remains `GTC`, `POST_ONLY`, and `IOC`).
- EVM / SIWE `/v2/auth` interactive login (`paradex-cli` holds no Ethereum private keys).

## Open questions

| Question | Resolution |
| --- | --- |
| How should interactive vs. pro authentication be selected? | Stateless Option 1: default to `interactive`, with CLI flags (`--interactive` / `--pro`) and `PARADEX_AUTH_MODE=interactive\|pro` overriding (`CLI > PARADEX_AUTH_MODE > interactive`), leaving `credentials.json` unchanged. |
| Which switch names and vocabulary should be used? | `--interactive` / `--pro` flags (and `PARADEX_AUTH_MODE=interactive\|pro`), matching Paradex's `token_usage=interactive`, `interactive_fee`, and `/interactive` endpoints. |
| Should `bbo`, `orderbook`, and order previews route to `/interactive`? | Yes: route `bbo`, `orderbook`, and order preview BBOs to `/bbo/{market}/interactive` and `/orderbook/{market}/interactive` in `interactive` mode, and standard endpoints in `pro` mode. |
| How should `auth status` and order previews report the mode, and how should live E2E verify it? | Surface `token_usage` (`interactive` or `pro`) in `auth status --check` and order previews (human and `--json`), and have `MARKETS_E2E=1` verify the live JWT claim, interactive BBO, filled `IOC` buy, and `--reduce-only` close. |

## Acceptance criteria

Prefixes: `mode-*` stateless resolution and strict errors, `auth-*` JWT handshake and status output, `bbo-*` quote/book endpoint routing, `deg-*` degraded paths, `e2e-*` live testnet fill and close, `doc-*` documentation and Makefile wrappers, `suite-*` full suite and security checks.

Source tags: `B1`-`B8` = TDD baseline, `PRJ-*` = project-mandatory (`AGENTS.md`), `X` = elicited from the user.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| mode-1 | Given no auth-mode flags or env var, when `resolve_auth_mode` runs, then it returns `"interactive"` without reading or writing `credentials.json`; when `PARADEX_AUTH_MODE` or `--interactive`/`--pro` is passed (before or after subcommands), precedence is `CLI > PARADEX_AUTH_MODE > "interactive"`, and saved `credentials.json` keeps its exact minimal v3 disk shape. | B1, B4, PRJ-secrets, X | `test_stateless_auth_mode_precedence_and_strict_errors` | pass |
| mode-2 | Given `--interactive` and `--pro` together or an invalid `PARADEX_AUTH_MODE` value, when the CLI runs, then it fails non-zero before touching credentials or the network and never falls back silently. | B3, PRJ-no-silent | `test_stateless_auth_mode_precedence_and_strict_errors` | pass |
| auth-1 | Given default `interactive` mode versus `--pro` (or `PARADEX_AUTH_MODE=pro`) for either a main key or an active subkey, when `account` or `auth status --check` authenticates over `httpx.MockTransport`, then `interactive` sends `POST /v1/auth/{pubkey}` with `token_usage=interactive` and `pro` sends no `token_usage` parameter. | B1, B7, X | `test_interactive_vs_pro_auth_handshake_for_main_and_subkey` | pass |
| auth-2 | Given `auth status [--check]` and `order plan\|place\|modify`, when run in `interactive` or `pro` mode, then human and `--json` outputs report `token_usage` (`interactive` or `pro`). | B6, X | `test_interactive_vs_pro_auth_handshake_for_main_and_subkey`, `test_interactive_vs_pro_bbo_orderbook_and_order_previews` | pass |
| bbo-1 | Given distinct `/bbo/{market}/interactive` vs `/bbo/{market}` and `/orderbook/{market}/interactive` vs `/orderbook/{market}` responses, when `bbo`, `orderbook`, `order plan`, `order place`, or `order modify` runs, then `interactive` fetches the `/interactive` path and `pro` fetches the standard path. | B1, B7, X | `test_interactive_vs_pro_bbo_orderbook_and_order_previews` | pass |
| deg-1 | Given a `5xx` or timeout on `/orderbook/{market}/interactive` or `/bbo/{market}/interactive` while the standard endpoint returns `200`, when `orderbook` or `order plan` runs in `interactive` mode, then `orderbook` exits `1` and `order plan` reports `bbo_status == "unavailable"` with `bbo is None`, never substituting Pro quotes. | B3, PRJ-degraded, PRJ-no-silent | `test_interactive_degraded_paths_never_silently_fall_back_to_pro` | pass |
| e2e-1 | Given `MARKETS_E2E=1` on live Paradex testnet with active interactive BBO quotes, when `test_interactive_ioc_fill_and_reduce_only_close_on_testnet` runs, then the issued JWT contains `"token_usage": "interactive"`, an `IOC` buy fills against live testnet liquidity, and a `finally:` `--reduce-only` `IOC` sell closes the exact filled delta to restore the pre-test position. | PRJ-e2e, PRJ-env, X | `test_interactive_ioc_fill_and_reduce_only_close_on_testnet` | pass |
| doc-1 | Given `src/paradex_cli/Makefile`, `src/paradex_cli/README.md`, `docs/runbooks/paradex-e2e.md`, and `docs/specs/paradex_cli/paradex-cli-interactive-auth.md`, when checked with `make -n` and doc contract tests, then `PRO=1` and `INTERACTIVE=1` dry-run cleanly, `cli.py` stays under `800` lines, and all docs obey quasi-STE with zero em-dashes (`\u2014`). | B6, PRJ-exec, X | `test_interactive_docs_and_makefile_contract`, `test_cli_is_a_thin_facade_over_command_modules` | pass |
| suite-1 | Given all changes, when `make -C src/paradex_cli coverage`, `make test`, `.venv/bin/pre-commit run --all-files`, and `.venv/bin/bandit -c pyproject.toml -r src -ll` run, then all suites pass with zero regressions and `paradex_cli` coverage stays ~94%+. | B5, B8, PRJ-exec | `make test`, `make -C src/paradex_cli coverage`, `pre-commit`, `bandit` | pass |

**Recorded as not applicable**

- *Secrets*: No new secret storage paths and zero changes to `credentials.json` on disk.
- *Performance*: Interactive sessions apply Paradex's server-side `300ms` speed bump and retail rate limits (`3/s`, `30/min`); single CLI invocations are unaffected apart from polling slightly longer after an interactive `IOC` fill in `e2e`.

## Test plan

- New tests: `tests/paradex_cli/test_interactive_auth.py` covering `mode-1..2`, `auth-1..2`, `bbo-1`, `deg-1`, and `doc-1`.
- Extended tests: `tests/paradex_cli/fakes.py` (`/interactive` routes and `auth_params` forwarding), `tests/paradex_cli/test_paradex_cli.py`, `tests/paradex_cli/test_sdk_integration.py`, `tests/paradex_cli/test_notional_sizing.py`, and `tests/paradex_cli/test_paradex_e2e.py` (`e2e-1`).
- CI and security checks: `make -C src/paradex_cli coverage`, `make test`, `MARKETS_E2E=1` live testnet run, `.venv/bin/pre-commit run --all-files`, and `.venv/bin/bandit -c pyproject.toml -r src -ll`.

## Risks and deferred work

- **Interactive speed bump and rate limits:** Interactive JWTs incur a `300ms` server-side matching speed bump and lower rate limits (`3` orders/sec, `30` orders/min); exceeding them causes Paradex to downgrade the session to Pro behavior for the window.
- **Testnet RPI spread vs price bands:** If testnet RPI quotes temporarily sit empty or outside `price_bands_width`, `test_interactive_ioc_fill_and_reduce_only_close_on_testnet` skips cleanly rather than fabricating liquidity.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| mode-1..2 | `.venv/bin/pytest tests/paradex_cli/test_interactive_auth.py -k precedence -v` | pass |
| auth-1..2 | `.venv/bin/pytest tests/paradex_cli/test_interactive_auth.py tests/paradex_cli/test_sdk_integration.py -v` | pass |
| bbo-1 | `.venv/bin/pytest tests/paradex_cli/test_interactive_auth.py tests/paradex_cli/test_paradex_cli.py tests/paradex_cli/test_notional_sizing.py -v` | pass |
| deg-1 | `.venv/bin/pytest tests/paradex_cli/test_interactive_auth.py -k degraded -v` | pass |
| e2e-1 | `MARKETS_E2E=1 .venv/bin/pytest tests/paradex_cli/test_paradex_e2e.py tests/paradex_cli/test_paradex_live.py -v` (`10 passed in 36.56s`) | pass |
| doc-1 | `.venv/bin/pytest tests/paradex_cli/test_interactive_auth.py tests/paradex_cli/test_cli_split.py -v` (`cli.py` < `800` lines, zero em-dashes) | pass |
| suite-1 | `make -C src/paradex_cli coverage` (`375 passed, 10 skipped`, `95%` across `3147` stmts), `make test` (`375+90+13+29+57` passed), `.venv/bin/pre-commit run --all-files` (`8/8 Passed`), `.venv/bin/bandit -c pyproject.toml -r src -ll` (`0` medium/high) | pass |

## Build log

- Phase 1-2: Verified live testnet and production Paradex OpenAPI schemas for `/auth`, `/bbo/{market}/interactive`, and `/orderbook/{market}/interactive`, verified `ParadexApiClient(auth_params={"token_usage": "interactive"})` issues JWTs with `"token_usage": "interactive"`, settled on stateless Option 1 (`interactive` default with `--pro` and `PARADEX_AUTH_MODE`), cut `feat/paradex-cli-interactive-auth` from `develop`, and obtained Phase 2 approval for this spec.
- Phase 3-5: Implemented stateless `resolve_auth_mode`, `Credential.auth_mode` in-memory propagation, `_build_l2_client` (`token_usage=interactive` for `ParadexL2` and `ParadexSubkey`), `/interactive` routing on `bbo`, `orderbook`, and order preview BBOs, `token_usage` rendering in `auth status` and order previews, `PRO=1` / `INTERACTIVE=1` Make wrappers, README/runbook docs, offline tests (`375 passed`, `95%` coverage), and live testnet E2E (`10 passed in 36.56s` including filled `IOC` buy + `--reduce-only` close).
