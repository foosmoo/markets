# Runbooks

Human-driven journeys through the real tools, one per project, in the order the
tools are meant to be used. They complement the automated layers:

| Layer | Command | Touches the network |
| --- | --- | --- |
| Offline suite | `make test` | no |
| Live suite (opt-in) | `make e2e` (sets `MARKETS_E2E=1`) | yes |
| These runbooks | manual | yes, and some need a person at the keyboard |

| Project | Runbook | The manual step |
| --- | --- | --- |
| paradex | [paradex-e2e.md](paradex-e2e.md) | sign the deposit in your wallet (testnet) |
| tvc | [tradingview-e2e.md](tradingview-e2e.md) | approve the browser OAuth login (real account) |
| ibp | [ibp-e2e.md](ibp-e2e.md) | none (covered by the live test) |
| rebalance-arb | [rebalance-arb-e2e.md](rebalance-arb-e2e.md) | none (covered by the live test) |
| slack_bot | [slack-bot.md](slack-bot.md) | render systemd services from config, sync encrypted credentials and verify them |
| paradex-agent | [paradex-agent-e2e.md](paradex-agent-e2e.md) | store OpenRouter API key in keyring and confirm resting testnet order |

Run the offline suite before any of these; a red offline suite is cheaper to fix
than a manual run.
