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
| paradex-cli | [paradex-e2e.md](paradex-e2e.md) | sign the deposit in your wallet (testnet) |
| tradingview | [tradingview-e2e.md](tradingview-e2e.md) | approve the browser OAuth login (real account) |
| ibp | [ibp-e2e.md](ibp-e2e.md) | none — the live test covers it |
| rebalance-arb | [rebalance-arb-e2e.md](rebalance-arb-e2e.md) | none — the live test covers it |

Run the offline suite before any of these; a red offline suite is cheaper to fix
than a manual run.
