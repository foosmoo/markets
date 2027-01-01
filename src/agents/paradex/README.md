# paradex-agent

![building](../../../docs/assets/badges/building.svg)

Guarded command-line agent for Paradex workflows, built on `pydantic-ai-slim[openrouter]`. It combines a one-shot and interactive CLI, a typed intent classifier, and in-process tool calls into src/paradex/ behind a deterministic Python confirmation gate.

Package: src/agents/paradex/. Tests: tests/agents/paradex/. Console script: `paradex-agent`.

## Getting Started

```bash
# from the repository root
make install
make -C src/agents/paradex test
```

Configure the LLM endpoint and store its API key in the OS keyring (`markets.paradex_agent`). No API keys are stored in config files or dotenv files:

```bash
.venv/bin/paradex-agent auth set --provider openrouter --model anthropic/claude-sonnet-4.5
.venv/bin/paradex-agent auth status --check
```

Non-secret configuration lives in `$XDG_CONFIG_HOME/paradex-agent/config.toml` with file mode 0600. Config files containing secret fields (such as `api_key`, `token`, `secret`, or `private_key`) are refused with exit code 1.

Swap to any OpenAI-compatible endpoint (OpenAI, Ollama, vLLM, Together, or Groq) by changing config or flags:

```bash
.venv/bin/paradex-agent auth set --provider openai-compatible --base-url http://localhost:11434/v1 --model llama3.2 --no-key
```

## Architecture

Each turn runs a three-stage pipeline:

1. **Classify and interpret (`IntentEnvelope`).** Routes requests into reads, limit-order or position actions, key-free L1-to-L2 deposits, Stage-1 L2-to-L1 withdrawals, explicit stranded-wallet recovery sweeps, clarification questions, or unsupported rejections. Market orders, stop/TP/SL orders, L1 private keys, Stage-2 L1 withdrawal claims, and autonomous loops are rejected.
2. **Read and plan tools (in-process).** Calls src/paradex/ Python functions directly so `Decimal` precision, SDK `margin_status`, `fee_status`, and degraded errors stay intact. Generic deposit requests route only to L1-to-L2 deposit tools. `paraclear-deposit` is exposed only on explicit recovery prompts.
3. **Deterministic confirmation gate.** Every mutating tool uses PydanticAI `DeferredToolRequests` approvals plus Python checks: refuses writes under `--plan-only`, refuses mainnet writes without `--allow-mainnet`, requires an unblocked matching `PlanReceipt` from the current turn, checks main-signer capability for L2 fund moves, and requires explicit TTY `y/N` confirmation.

## Omitted Limit Prices

The agent never assumes `--price mark` or `GTC` when an order or position request omits a limit price. It fetches live Best Bid and Offer (BBO), mark price, and open position context (for reduce and close). In an interactive TTY, it prompts you to pick a limit price and instruction (`POST_ONLY`, `GTC`, or `IOC`). With `--plan-only` or non-TTY `--json`, it returns `status: "needs_price_selection"` with the live quote and exits 0.

## Commands

| Command | Description |
| --- | --- |
| `paradex-agent auth set [--provider P] [--model M] [--base-url U] [--no-key]` | Save non-secret config (0600) and store the API key in the OS keyring |
| `paradex-agent auth status [--check]` | Show active provider, model, keyring service, and masked key status |
| `paradex-agent auth clear` | Delete the stored API key for the active provider from the OS keyring |
| `paradex-agent ask "<prompt>"` | Run a single prompt (shorthand: `paradex-agent "<prompt>"`) |
| `paradex-agent chat` | Start an interactive multi-turn REPL (resets `PlanReceipt` state each turn) |

Common flags (accepted before or after subcommands): `--env {testnet,mainnet,nightly}` (default `testnet`), `--plan-only`, `--allow-mainnet`, `--interactive`, `--pro`, `--provider`, `--model`, `--base-url`, `--config`, `--credentials`, `--json`, and `--timeout`.

## Testing

- `make -C src/agents/paradex test` runs offline tests using PydanticAI `FunctionModel` and Paradex loopback doubles.
- `make -C src/agents/paradex coverage` reports line coverage for src/agents/paradex/.
- `make -C src/agents/paradex e2e` runs opt-in live OpenRouter plus Paradex testnet tests (`MARKETS_E2E=1`).

## Related docs

- Spec: [docs/specs/agents/paradex/paradex-agent.md](../../../docs/specs/agents/paradex/paradex-agent.md)
- Runbook: [docs/runbooks/paradex-agent-e2e.md](../../../docs/runbooks/paradex-agent-e2e.md)
- Paradex driver: [src/paradex/README.md](../../paradex/README.md)
