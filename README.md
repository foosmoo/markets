# markets

A market-research workbench grouping market data clients, quant tools, and order execution in one monorepo.

Packages live under `src/` and their tests live under `tests/`. All tools follow the same baseline: no plaintext secret storage, explicit degraded paths with no silent data substitution, and offline tests paired with opt-in live checks.

## Packages

| Area | Package | Status | Purpose | Docs |
| --- | --- | --- | --- | --- |
| Execution | src/paradex/ | ![functional](docs/assets/badges/functional.svg) | Paradex REST client, key-free L1 deposit planner, and guarded limit-order CLI | [README](src/paradex/README.md) · [Runbook](docs/runbooks/paradex-e2e.md) |
| Clients | src/clients/tvc/ | ![functional](docs/assets/badges/functional.svg) | Read-only client for the TradingView MCP server (OAuth 2.1, OS keyring tokens) | [README](src/clients/tvc/README.md) · [Runbook](docs/runbooks/tradingview-e2e.md) |
| Clients | src/clients/slack_bot/ | ![building](docs/assets/badges/building.svg) | Slack Socket Mode bot for GitHub status and local build jobs | [README](src/clients/slack_bot/README.md) · [Runbook](docs/runbooks/slack-bot.md) |
| Quant | src/quant/ibp/ | ![ideation](docs/assets/badges/ideation.svg) | Binance BTCUSDT 5-minute session slicer (US, APAC, London, CME fixing) | [README](src/quant/ibp/README.md) · [Runbook](docs/runbooks/ibp-e2e.md) |
| Quant | src/quant/rebalance_arb/ | ![ideation](docs/assets/badges/ideation.svg) | Nasdaq-100 quarterly rebalance flow and earnings collision scanner | [README](src/quant/rebalance_arb/README.md) · [Runbook](docs/runbooks/rebalance-arb-e2e.md) |
| Quant | src/quant/risk/ | ![mature](docs/assets/badges/mature.svg) | Relative Risk Metric analysis with pluggable price sources (TradingView via tvc, Binance, Yahoo, CSV) | [README](src/quant/risk/README.md) · [Study](docs/quant/risk/v507-tuning-study.md) |
| Agents | src/agents/paradex/ | ![building](docs/assets/badges/building.svg) | Guarded CLI agent for Paradex workflows on pydantic-ai-slim (OpenRouter and OpenAI-compatible) | [README](src/agents/paradex/README.md) · [Runbook](docs/runbooks/paradex-agent-e2e.md) |

## Module Maturity

Each package declares its development stage in its own README using this scale:

| Stage | Meaning | Criteria |
| --- | --- | --- |
| ![ideation](docs/assets/badges/ideation.svg) | Barebones proof of concept | Early exploration with basic offline tests; CLI, degraded paths, and runbooks are incomplete or tentative. |
| ![building](docs/assets/badges/building.svg) | Active build-out | Core workflows run with offline tests and specs; features, edge cases, or interfaces are still evolving. |
| ![functional](docs/assets/badges/functional.svg) | Ready for day-to-day use | Documented CLI, specs, degraded-path tests, and opt-in live or runbook verification cover its intended scope. |
| ![mature](docs/assets/badges/mature.svg) | Complete and stable | Full scope and stable interfaces; high test coverage, degraded-path and live parity checks, and durable ops docs. |

## Development

Run these commands from the repository root:

```bash
make install      # create .venv, install requirements and packages (editable)
make test         # run every project's offline tests
make coverage     # per-project line coverage
make help         # list root targets
```

Each package also defines its own Makefile targets (`test`, `coverage`, `run`, plus CLI wrappers for `paradex`). Run `make -C src/<project> help` to list them.

Install the git hooks once per clone:

```bash
pip install pre-commit   # or: pipx install pre-commit
pre-commit install
pre-commit run --all-files
```

The hooks enforce text and config hygiene to prevent noisy diffs and malformed YAML or TOML, and run `ruff` lint and format checks to catch style drift and common bugs before CI.

CI runs on pull requests and pushes to `develop` and `main`. It runs `make install`, `make test`, `pre-commit`, **bandit** (SAST), and **gitleaks** (secret scanning). Dependencies are audited with **pip-audit** (`.github/workflows/audit.yml`) on pull requests, pushes, and a daily schedule.

## Testing

- `make test` runs the offline suite (unit and integration tests) for every package.
- `make e2e` runs opt-in live tests against real services (Paradex testnet, Binance, Yahoo, the TradingView MCP server, Slack and GitHub), gated by `MARKETS_E2E=1`.
- [docs/runbooks/](docs/runbooks/) covers manual end-to-end journeys for each project.

## Issues

Use native GitHub issue types: Feature for a parent capability, Task for scoped story work under a Feature, and Bug for a defect. Link child issues as sub-issues. Use labels only for extra context and exceptions. See [docs/specs/hygiene/label-scheme.md](docs/specs/hygiene/label-scheme.md).

## Documentation

- [AGENTS.md](AGENTS.md): repository layout, documentation style, branching rules, and build criteria.
- [CONTRIBUTING.md](CONTRIBUTING.md): development setup, branching flow, and pull request checks.
- [SECURITY.md](.github/SECURITY.md): how to report a vulnerability privately.
- [docs/specs/](docs/specs/): feature specifications organized to match `src/`, plus [docs/specs/common/](docs/specs/common/) for cross-package specs and [docs/specs/hygiene/](docs/specs/hygiene/) for repo layout, CI, and security specs.
- [docs/runbooks/](docs/runbooks/): manual verification guides.
- [docs/quant/risk/](docs/quant/risk/): Relative Risk Metric research and allocation notes.

## License

MIT. See [LICENSE](LICENSE).
