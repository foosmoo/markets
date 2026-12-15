# markets

A market-research workbench built on Python 3.14. It groups market data clients, quantitative analysis tools, and guarded order execution into one monorepo sharing a single `.venv`.

Packages live under `src/` and their tests live under `tests/`. All tools follow the same baseline: no plaintext secret storage, explicit degraded paths with no silent data substitution, and offline tests paired with opt-in live checks.

## Packages

| Area | Package | Command | Status | Purpose | Docs |
| --- | --- | --- | --- | --- | --- |
| Execution | src/paradex_cli/ | `paradex-cli` | ![building](docs/assets/badges/building.svg) | Paradex REST client, key-free L1 deposit planner, and guarded limit-order CLI | [README](src/paradex_cli/README.md) · [Runbook](docs/runbooks/paradex-e2e.md) |
| Clients | src/clients/tvc/ | `tvc` | ![functional](docs/assets/badges/functional.svg) | Read-only client for the TradingView MCP server (OAuth 2.1, OS keyring tokens) | [README](src/clients/tvc/README.md) · [Runbook](docs/runbooks/tradingview-e2e.md) |
| Quant | src/quant/ibp/ | `ibp` | ![ideation](docs/assets/badges/ideation.svg) | Binance BTCUSDT 5-minute session slicer (US, APAC, London, CME fixing) | [README](src/quant/ibp/README.md) · [Runbook](docs/runbooks/ibp-e2e.md) |
| Quant | src/quant/rebalance_arb/ | `rebalance-arb` | ![ideation](docs/assets/badges/ideation.svg) | Nasdaq-100 quarterly rebalance flow and earnings collision scanner | [README](src/quant/rebalance_arb/README.md) · [Runbook](docs/runbooks/rebalance-arb-e2e.md) |
| Quant | src/quant/risk/ | `risk-metric` | ![mature](docs/assets/badges/mature.svg) | Relative Risk Metric analysis with pluggable price sources (`tvc`, `binance`, `yahoo`, `csv`) | [README](src/quant/risk/README.md) · [Study](docs/quant/risk/v507-tuning-study.md) |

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

Each package also defines its own Makefile targets (`test`, `coverage`, `run`, plus CLI wrappers for `paradex_cli`). Run `make -C src/<project> help` to list them.

Install the git hooks once per clone:

```bash
pip install pre-commit   # or: pipx install pre-commit
pre-commit install
pre-commit run --all-files
```

The hooks check whitespace, EOF, and YAML hygiene, plus `ruff` lint and format checks.

CI runs on Python 3.14 for pull requests and pushes to `develop` and `main`. It runs `make install`, `make test`, `pre-commit`, **bandit** (SAST), and **gitleaks** (secret scanning). Dependencies are audited with **pip-audit** (`.github/workflows/audit.yml`) on pull requests, pushes, and a daily schedule.

## Testing

- `make test` runs the offline suite (unit and integration tests) for every package.
- `make e2e` runs opt-in live tests against real services (Paradex testnet, Binance, Yahoo, and the TradingView MCP server), gated by `MARKETS_E2E=1`.
- [`docs/runbooks/`](docs/runbooks/) covers manual end-to-end journeys for each project.

## Documentation

- [`AGENTS.md`](AGENTS.md): repository layout, documentation style, branching rules, and build criteria.
- [`docs/specs/`](docs/specs/): feature specifications organized to match `src/`, plus [`docs/specs/common/`](docs/specs/common/) for cross-package specs and [`docs/specs/hygiene/`](docs/specs/hygiene/) for repo layout, CI, and security specs.
- [`docs/runbooks/`](docs/runbooks/): manual verification guides.
- [`docs/quant/risk/`](docs/quant/risk/): Relative Risk Metric research and allocation notes.
