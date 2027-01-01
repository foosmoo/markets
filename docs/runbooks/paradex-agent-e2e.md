# paradex-agent End-to-End Runbook

Part of [the runbooks](README.md).

This runbook verifies `paradex-agent` against a live OpenRouter endpoint and Paradex testnet. It complements the offline suite (`make -C src/agents/paradex test`) and the opt-in live suite (`make -C src/agents/paradex e2e`).

## 0. Prerequisites

- Run `make install` at the repository root.
- Verify Paradex testnet credentials are configured (`make -C src/paradex auth-check`).
- Store an OpenRouter API key in the OS keyring (`markets.paradex_agent`):

```bash
.venv/bin/paradex-agent auth set --provider openrouter --model anthropic/claude-sonnet-4.5
.venv/bin/paradex-agent auth status --check
```

## 1. Offline Verification

Run the offline suite before spending LLM tokens:

```bash
make -C src/agents/paradex test
```

## 2. Read Query

Confirm live OpenRouter routing and Paradex testnet read tool calls:

```bash
.venv/bin/paradex-agent --env testnet --plan-only "Show current BBO and latest funding rate for BTC-USD-PERP."
```

## 3. Omitted-Price BBO Pause and Plan-Only Preview

Verify omitted prices never default to mark or GTC:

```bash
.venv/bin/paradex-agent --env testnet --plan-only --json "Open a 0.001 BTC-USD-PERP long position."
```

Expect exit code 0 and `status: "needs_price_selection"` with live bid, ask, and mark price fields. Then pass an explicit price and instruction:

```bash
.venv/bin/paradex-agent --env testnet --plan-only "Plan a POST_ONLY buy limit order for 0.001 BTC-USD-PERP at 40000."
```

Expect a margin and fee preview with no order submitted.

## 4. Automated Live Suite

Run the opt-in live E2E tests (places and cancels one passive far-from-mark `POST_ONLY` testnet order):

```bash
make -C src/agents/paradex e2e
make -C src/paradex orders
```

Confirm zero test orders remain open on testnet.
