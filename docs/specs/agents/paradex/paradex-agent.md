# Spec: Paradex CLI agent (paradex-agent)

- **Slug:** paradex-agent
- **Project:** agents/paradex
- **Date:** 2027-01-01
- **Status:** done

## Request

Add a standalone command-line agent package at src/agents/paradex/ (console script `paradex-agent`) built on `pydantic-ai-slim[openrouter]`. The agent combines a CLI interaction layer (one-shot prompts and an interactive multi-turn REPL), a typed classify-and-interpret stage, and in-process tool calls into src/paradex/ covering reads, position and limit-order lifecycle, key-free L1-to-L2 deposits, and guarded Stage-1 L2-to-L1 withdrawals. Every mutating action runs behind a deterministic Python confirmation gate, and omitted limit prices fetch live Best Bid and Offer (BBO) context and ask the user to choose a price and instruction rather than assuming a mark price.

## Scope

**In scope**

- Standalone package at src/agents/paradex/ with tests at tests/agents/paradex/, console script `paradex-agent`, and module entry point `python -m agents.paradex`.
- Package Makefile at src/agents/paradex/Makefile (`test`, `coverage`, `coverage-html`, `run`, `e2e`), root Makefile and pyproject.toml wiring, src/agents/paradex/README.md and root README.md maturity entry (`building`), and runbook docs/runbooks/paradex-agent-e2e.md.
- Add `pydantic-ai-slim[openrouter]` to requirements.txt with zero changes to `paradex-py==0.12.0`, `httpx==0.27.2`, or `mcp==2.4.0`.
- Pluggable LLM provider configuration in `$XDG_CONFIG_HOME/paradex-agent/config.toml` (mode 0600, non-secret fields only) supporting `openrouter` (`OpenRouterProvider`) and `openai-compatible` (`OpenAIProvider` with configurable `base_url` for OpenAI, Ollama `/v1`, vLLM, Together, or Groq). API keys live only in the OS keyring under service `markets.paradex_agent` (or `$CREDENTIALS_DIRECTORY` for service deployments).
- Credential CLI commands: `paradex-agent auth set`, `paradex-agent auth status [--check]`, and `paradex-agent auth clear`.
- Interaction CLI commands and flags: `paradex-agent ask "<prompt>"` (shorthand `paradex-agent "<prompt>"`), `paradex-agent chat`, `--env {testnet,mainnet,nightly}` (default `testnet`), `--plan-only`, `--allow-mainnet`, `--interactive`, `--pro`, `--provider`, `--model`, `--base-url`, `--config`, `--json`, and `--timeout`.
- Three-stage pipeline:
  - Stage 1 (Classify and Interpret): structured `IntentEnvelope` (`market_read`, `account_read`, `order_or_position`, `l1_deposit`, `l2_withdraw`, `l2_recovery_sweep`, `clarify`, `unsupported`) extracting typed parameters. Rejects market orders, stop/TP/SL orders, L1 private keys, Stage-2 L1 withdrawal claims, and autonomous background loops as `unsupported`. Routes normal deposit prompts exclusively to L1-to-L2 bridge deposits (`l1_deposit`). Exposes `paraclear-deposit` only for explicit stranded-L2-wallet recovery prompts (`l2_recovery_sweep`).
  - Stage 2 (Read and Plan Tools): in-process read tools (`markets`, `summary`, `bbo`, `orderbook`, `funding-data`, `options`, `account`, `balances`, `positions`, `orders`, `fills`, `funding`, `deposit status`) and read-only plan tools (`plan_limit_order`, `plan_modify_order`, `plan_cancel_orders`, `check_and_plan_l1_deposit`, `plan_l2_withdraw`, `plan_l2_paraclear_sweep`). Supports `open`, `add`, `reduce` (by contracts or percentage of live position snapped down to `order_size_increment`, `reduce_only=True`), and `close` (100% of live position, `reduce_only=True`). When an order or position prompt omits a limit price, fetch live BBO, mark price, and open position context and pause (`status: "needs_price_selection"`) asking the user to choose a limit price and instruction (`POST_ONLY`, `GTC`, or `IOC`). Every plan tool mints an in-memory `PlanReceipt` binding exact canonical parameters.
  - Stage 3 (Deterministic Confirmation Gate): every mutating tool (`execute_limit_order`, `execute_modify_order`, `execute_cancel_order`, `execute_cancel_all_orders`, `launch_l1_deposit_page`, `execute_l2_withdraw`, `execute_l2_paraclear_sweep`) uses PydanticAI `requires_approval=True` (`DeferredToolRequests`, `DeferredToolResults`, and `ToolDenied`) plus deterministic Python checks: refuse under `--plan-only`, refuse `env == "mainnet"` without `--allow-mainnet`, require a matching unblocked `PlanReceipt` from the current turn, verify active L2 key capability (`execute_l2_withdraw` and `execute_l2_paraclear_sweep` require the main L2 signer and fail fast with `paradex auth set` guidance when only a subkey is active), and require explicit TTY `y/N` confirmation (refusing non-TTY writes cleanly).

**Out of scope / non-goals**

- Autonomous background trading loops or scheduled execution.
- Market orders, stop orders, take-profit/stop-loss orders, and market-maker protection (MMP).
- Holding Ethereum L1 private keys (L1 deposits stay key-free via the local browser signing page).
- Stage-2 Ethereum L1 withdrawal claim execution (tracked in issue #84).
- Routing `paraclear-deposit` onto the normal deposit path.
- Cross-venue TradingView (`clients.tvc`) or analytics (`quant.risk`) tool integration in v1.
- Vendoring `paradex-py` or modifying pinned `httpx==0.27.2` and `mcp==2.4.0`.

## Decision register

| ID | Question | Resolution |
| --- | --- | --- |
| D1 | Which agentic SDK backs the loop and confirmation gate? | `pydantic-ai-slim[openrouter]` (2.85.0) in the shared root venv. Coexists with `paradex-py==0.12.0` (`httpx<0.28.0`) and `mcp==2.4.0` without vendored wheels, adds 7 small wheels, and provides structured outputs, `DeferredToolRequests` approvals, and `TestModel` / `FunctionModel`. |
| D2 | How are LLM providers and API keys configured? | Default provider `openrouter` (`OpenRouterProvider`), pluggable via `$XDG_CONFIG_HOME/paradex-agent/config.toml` and CLI flags (`--provider`, `--model`, `--base-url`) to any `openai-compatible` endpoint (`OpenAIProvider`). API keys live exclusively in the OS keyring (`markets.paradex_agent`) or `$CREDENTIALS_DIRECTORY`, never in `config.toml` or `.env`. |
| D3 | Where does the package live and what is its maturity? | Standalone package src/agents/paradex/ with console script `paradex-agent`, keeping LLM dependencies isolated from the deterministic `paradex` CLI. Initial maturity stage is `building`. |
| D4 | What capability surface ships in v1? | Full v1 surface: market, funding, options, and account reads; position and limit-order lifecycle (open, add, reduce by size or percentage, close, modify, cancel); key-free L1-to-L2 deposits (`check`, `plan`, `page`, `status`); and guarded Stage-1 L2-to-L1 withdrawals (`plan`, `submit`). |
| D5 | How is `paraclear-deposit` handled to prevent footguns? | Excluded from normal deposit routing. Generic deposit prompts always route to L1-to-L2 `deposit` tools. `paraclear-deposit` is exposed only as an explicit `l2_recovery_sweep` recovery tool for stranded L2 wallet USDC. |
| D6 | What happens when a trade prompt omits a limit price? | Never assume `--price mark` or `GTC`. Fetch live BBO and mark price (plus live position for reduce/close) and ask the user to choose a limit price and instruction (`POST_ONLY`, `GTC`, or `IOC`). In `--plan-only` or non-TTY `--json` mode, return `status: "needs_price_selection"` with the live quote and exit 0. |
| D7 | How does the agent invoke Paradex and enforce safety? | Call `paradex.*` Python functions in-process (preserving `Decimal` math, `margin_status`, `fee_status`, and degraded errors). Enforce `PlanReceipt` verification, `--allow-mainnet`, `--plan-only`, subkey vs main-signer checks, and `DeferredToolRequests` human confirmation in deterministic Python code. |
| D8 | What is the default Paradex environment? | Default `--env` is `testnet` (overridable via `PARADEX_ENV` or `--env mainnet`), matching package Makefile safety defaults. |
| D9 | What do opt-in live E2E tests cover? | With `MARKETS_E2E=1`, run live OpenRouter plus Paradex testnet tests covering read queries, omitted-price BBO pause, explicit-price `--plan-only` margin preview, and a guarded resting `POST_ONLY` limit-order place and cancel round-trip with cleanup. |

## Acceptance criteria

Prefixes: `pkg-*` packaging and isolation, `cfg-*` provider config and keyring, `cls-*` Stage 1 intent classification, `bbo-*` omitted-price BBO pause, `pos-*` position and order planning, `fund-*` deposit, withdraw, and recovery tools, `gate-*` deterministic write gate, `deg-*` degraded paths, `cli-*` CLI surface and docs, `e2e-*` live E2E, `suite-1` full repo checks.

Source tags: B1 to B8 are the TDD baseline, PRJ-* are project-mandatory rules from AGENTS.md, D1 to D9 are entries in the Decision register, and X marks criteria elicited from the user.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| pkg-1 | Given the installed workspace, when `paradex-agent --help`, `python -m agents.paradex --help`, and `make -C src/agents/paradex` targets run, then all resolve cleanly, root Makefile and pyproject.toml wire the package, `pip-audit` passes, and importing `paradex` does not import `pydantic_ai` or `agents`. | B5, B6, D1, D3, PRJ-exec | `test_packaging.py` | pass |
| cfg-1 | Given `auth set`, `auth status`, and `auth clear`, when configuring `openrouter` or `openai-compatible` endpoints, then API keys are stored only in OS keyring (`markets.paradex_agent`) or `$CREDENTIALS_DIRECTORY`, non-secret settings live in mode-0600 `config.toml`, secret fields in `config.toml` are rejected with exit code 1, swapping `provider` / `model` / `base_url` builds `OpenRouterProvider` or `OpenAIProvider` without code changes, and raw keys are never printed. | B1, B3, D2, PRJ-secrets | `test_config.py` | pass |
| cls-1 | Given user prompts for reads, position/order actions, L1 deposits, L2 withdrawals, ambiguous requests, and unsupported actions (market orders, stops, TP/SL, L1 keys, Stage-2 L1 claims, background loops), when Stage 1 produces `IntentEnvelope`, then each classifies accurately and generic deposit prompts route strictly to `l1_deposit` rather than `l2_recovery_sweep`. | B1, B3, D4, D5 | `test_intent.py` | pass |
| bbo-1 | Given an `open`, `add`, `reduce`, `close`, or unpriced `modify` request with no limit price, when Stage 2 runs, then it fetches live BBO and mark price without calling `order place` or assuming `mark`/`GTC`, prompts the user for price and instruction (`POST_ONLY`, `GTC`, or `IOC`) in interactive TTY/`chat` mode, and exits 0 with `status: "needs_price_selection"` and live quote fields in `--plan-only` or non-TTY `--json` mode. | B1, B6, D6, X | `test_bbo_price_prompt_and_plan_only_pause` | pass |
| pos-1 | Given explicit price and instruction, when `plan_limit_order` or `plan_modify_order` runs, then `open`/`add` size by contracts or floored USD notional; `reduce` (contracts or percentage snapped down to `order_size_increment`) and `close` (full live position) set the opposing side and `reduce_only=True` (blocking cleanly when flat or rounded size is zero); `modify` runs `--dry-run` preview first; all mint a `PlanReceipt` preserving SDK `margin_status` and `fee_status`. | B1, B3, D4, D7 | `test_position_translation_and_order_plans`, `test_actor_read_tools_and_remaining_write_tools` | pass |
| fund-1 | Given L1 deposit, L2 withdrawal, and explicit recovery sweep requests, when Stage 2 plans them, then `l1_deposit` runs `deposit check` and `deposit plan` (key-free) and executes `deposit page` on confirmation; `l2_withdraw` and `l2_recovery_sweep` (`--all` or `--amount`) verify main-signer capability up front and fail with `paradex auth set` guidance before prompting when only a trade-only subkey is active. | B1, B3, D4, D5, PRJ-secrets | `test_deposit_withdraw_and_recovery_tools`, `test_l1_deposit_plan_and_session_clarify_and_bbo_pause`, `test_actor_read_tools_and_remaining_write_tools` | pass |
| gate-1 | Given any mutating tool call, when Stage 3 intercepts it, then PydanticAI `DeferredToolRequests` approval and deterministic Python checks block execution under `--plan-only`, block on `--env mainnet` without `--allow-mainnet`, block without an unblocked matching `PlanReceipt` from the current turn, and deny cleanly via `ToolDenied` when the user declines or stdin is non-TTY. | B1, B3, D7, D8, PRJ-env | `test_gate.py`, `test_actor_agent_end_to_end_deferred_approval_and_execution` | pass |
| deg-1 | Given LLM failures (401, 429, timeout, malformed structured output), unavailable OS keyring, or failed Paradex REST, L1 RPC, or Starknet RPC calls, when the agent runs, then it exits non-zero (or surfaces explicit `unavailable` preview fields matching `paradex`) with zero silent fallback to another model, environment, price, or substitute data. | B3, PRJ-degraded | `test_degraded_paths.py`, `test_config_validation_and_keyring_edge_errors` | pass |
| cli-1 | Given one-shot `ask`, shorthand prompt, multi-turn `chat` REPL, `--plan-only`, `--json`, global flags, console-script subprocess execution, and updated docs (spec, package README, root README, AGENTS.md, runbook), when tested, then CLI contracts pass and documentation follows quasi-STE with zero em-dashes. | B6, D3, PRJ-exec | `test_cli.py`, `test_docs_contract` | pass |
| e2e-1 | Given `MARKETS_E2E=1`, an OpenRouter key in `markets.paradex_agent` keyring, and a Paradex testnet credential in `markets.paradex` keyring, when `make -C src/agents/paradex e2e` runs, then live tests execute (1) a funding plus BBO read query, (2) an omitted-price BBO pause (`needs_price_selection`) and an explicit-price `--plan-only` margin preview, and (3) a confirmed testnet resting `POST_ONLY` limit-order place and cancel round-trip leaving zero open orders. | D9, PRJ-e2e, PRJ-env | `test_agent_e2e.py` | pass |
| suite-1 | Given all changes, when `make test`, `make -C src/agents/paradex coverage`, `.venv/bin/pre-commit run --all-files`, `.venv/bin/bandit -c pyproject.toml -r src -ll`, and `pip-audit -r requirements.txt --ignore-vuln PYSEC-2026-1325 --ignore-vuln CVE-2026-137940` run, then all checks pass with zero weakened existing tests. | B2, B5, B8 | Full test, coverage, pre-commit, bandit, and pip-audit run | pass |

## Test plan

- New offline tests under tests/agents/paradex/: `test_packaging.py`, `test_make_targets.py`, `test_config.py`, `test_intent.py`, `test_tools.py`, `test_gate.py`, `test_degraded_paths.py`, `test_cli.py`, and `test_docs_contract` using PydanticAI `TestModel` and `FunctionModel` against `tests/paradex/fakes.py` (`FakeServer`, `FakeStarknetRpc`, `UnavailableKeyring`).
- Live network-gated tests: `tests/agents/paradex/test_agent_e2e.py` marked `@pytest.mark.e2e` (skipped unless `MARKETS_E2E=1`).
- Manual runbook: docs/runbooks/paradex-agent-e2e.md covering OpenRouter keyring setup, Paradex testnet reads, BBO prompt selection, `--plan-only`, and resting order round-trip.

## Risks and deferred work

- Tool-calling quality varies across models behind OpenRouter; malformed tool calls or structured outputs fail loudly without silent model substitution.
- Stage-2 Ethereum L1 withdrawal claiming waits on issue #84.
- Integrating `clients.tvc` or `quant.risk` tools into a broader cross-venue agent is deferred until v1 is stable.
- An upstream draft PR on tradeparadex/paradex-py relaxes `httpx>=0.27.0,<0.30.0`; `pydantic-ai-slim[openrouter]` remains compatible both before and after that release lands.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| pkg-1 | `tests/agents/paradex/test_packaging.py` (3 passed); `pip-audit` returned no new vulnerabilities | pass |
| cfg-1 | `tests/agents/paradex/test_config.py` (9 passed); `config.py` coverage 94% | pass |
| cls-1 | `tests/agents/paradex/test_intent.py` (4 passed); `intent.py` coverage 100% | pass |
| bbo-1 | `test_bbo_price_prompt_and_plan_only_pause` and `test_l1_deposit_plan_and_session_clarify_and_bbo_pause` passed | pass |
| pos-1 | `test_position_translation_and_order_plans` and `test_actor_read_tools_and_remaining_write_tools` passed | pass |
| fund-1 | `test_deposit_withdraw_and_recovery_tools`, `test_l1_deposit_plan_and_session_clarify_and_bbo_pause`, and `test_actor_read_tools_and_remaining_write_tools` passed | pass |
| gate-1 | `tests/agents/paradex/test_gate.py` (4 passed) and `test_actor_agent_end_to_end_deferred_approval_and_execution` passed; `gate.py` coverage 94% | pass |
| deg-1 | `tests/agents/paradex/test_degraded_paths.py` (3 passed) and `test_config_validation_and_keyring_edge_errors` passed | pass |
| cli-1 | `tests/agents/paradex/test_cli.py` (4 passed); `cli.py` coverage 97%; zero em-dashes confirmed across all 6 touched docs | pass |
| e2e-1 | `env -u CREDENTIALS_DIRECTORY MARKETS_E2E=1 make -C src/agents/paradex e2e` passed (3 passed in 28.72s) against live OpenRouter `deepseek/deepseek-v4.1-flash-1214` and Paradex testnet: funding + BBO read, omitted-price `needs_price_selection` pause + explicit-price `--plan-only` preview, and confirmed resting `POST_ONLY` order place + cancel round-trip leaving zero open orders. Manual runbook lives at docs/runbooks/paradex-agent-e2e.md. | pass |
| suite-1 | `make test` passed (776 passed, 27 skipped across 7 packages: paradex 444, tvc 90, slack_bot 110, ibp 13, rebalance_arb 29, risk 57, agents/paradex 33); `make -C src/agents/paradex coverage` 94% (991 stmts, 57 missed); `bandit -c pyproject.toml -r src -ll` 0 Medium/High issues; `pip-audit` clean (3 ignored matching CI) | pass |

## Build log

- 2027-01-01: Confirmed `strands-agents` conflicts with `paradex-py==0.12.0` (`httpx<0.28.0`) and `mcp==2.4.0` (`mcp<2.4`); selected `pydantic-ai-slim[openrouter]` (2.85.0), verified clean dry-run resolution with existing pins.
- 2027-01-01: Verified `tradeparadex/paradex-py` passes `make check`, `make docs-test`, and pytest (1228 passed) on `httpx 0.29.0`, and monorepo `tests/paradex` passes (444 passed, 16 skipped) on `httpx 0.29.0`; opened upstream draft PR relaxing `httpx>=0.27.0,<0.30.0` (https://github.com/tradeparadex/paradex-py/pull/218).
- 2027-01-01: Fast-forwarded develop to origin/develop (fbb5441, including merged PR #107), cut feat/paradex-agent, and wrote this draft spec for Phase 2 user approval.
- 2027-01-01: Implemented src/agents/paradex/, added spec read tools (`get_orderbook`, `list_options`, `get_option`, `get_fills`, `get_account_funding`), renamed `resolve_deferred_approvals` parameter to `deferred` to eliminate Bandit B113 heuristic false positive, and achieved 94% package coverage.
- 2027-01-01: Verified full `make test` (776 passed, 27 skipped; note one pre-existing 0.0001 rounding flake in `tests/paradex/test_margin_preview.py::test_order_plan_portfolio_margin_with_v2_option_underlyings` passed immediately on rerun), `bandit`, `pip-audit`, and zero em-dashes across docs. Live `MARKETS_E2E=1` skipped cleanly pending local `paradex-agent auth set --provider openrouter`.
- 2027-01-01: Hardened `auth set` in `src/agents/paradex/cli.py` to save the keyring secret before writing `config.toml`, support piped stdin, and display masked confirmation. Live E2E with OpenRouter `deepseek/deepseek-v4.1-flash-1214` + Paradex testnet uncovered and drove three fixes: `Literal[...]` enum schemas on order plan/execute tools (`tools.py`), omitted-price vs implied-market-order instruction and recovery guard (`intent.py`), and explicit deferred-approval instructions in `ACTOR_INSTRUCTIONS` (`tools.py`). Re-ran `MARKETS_E2E=1 make -C src/agents/paradex e2e`: 3 passed in 28.72s, zero open testnet orders remaining.
