# Spec: Package taxonomy: split `clients` from `quant`

- **Slug:** package-taxonomy
- **Project:** monorepo (all packages)
- **Date:** 2026-12-05
- **Status:** done: Stages A (#45), B (#46), and C (#47) merged.

## Request

Reorganise the monorepo so **external-service adapters** and **analytics/quantitative
tools** are separate groups, because the current flat layout mixes the two and the
top-level name `tradingview` collides with the OS binary and PyPI namespace
installed by the TradingView Desktop app (`apt/snap install tradingview`).

- A **`clients`** group holds the TradingView MCP client, renamed **`tvc`**.
- A **`quant`** group holds the existing `ibp` and `rebalance_arb` plus the new
  **`risk`** tool (the Relative Risk Metric work), whose price data becomes
  **pluggable** across tradingview-mcp, binance, yahoo and csv.
- `paradex_cli` (an execution client) is unchanged and stays top-level.

Delivered in staged PRs so each move is reviewable and CI-green on its own.

## Scope

**In scope**

- `src/clients/tvc/` (renamed from `src/tradingview/`); `tests/clients/tvc/`.
- `src/quant/{ibp,rebalance_arb,risk}/`; `tests/quant/{ibp,rebalance_arb,risk}/`.
- `quant.risk`: the metric math (from PR #44) plus a `Candles` source protocol with
  four implementations (tvc, binance, yahoo, csv) and a source-selecting CLI.
- Repository wiring: `pyproject.toml` (packages, entry points, coverage), the root
  `Makefile` aggregate, per-package `Makefile`s, README, `AGENTS.md`.
- Tests move with their code; behaviour is preserved.

**Out of scope / non-goals**

- `paradex_cli`: not moved, not renamed.
- A single `markets/` root package consolidating everything (deferred; noted as a
  later option).
- Any behavioural change to `ibp`, `rebalance_arb` or the `tvc` client beyond the
  rename/move. Their command surfaces, output and exit codes are unchanged.
- Publishing to an index.

## Documentation and tooling surface

Moves are only half the change; these all reference the old names/paths and are
updated in the same stage that moves the code:

- `README.md`: the package sections and every `make -C src/<pkg>` command.
- `AGENTS.md`: the Layout bullet list (`src/rebalance_arb/`, `src/ibp/`,
  `src/tradingview/`).
- `pyproject.toml`: `[project.scripts]` (`tvc`, `risk-metric`, …),
  `packages.find` include, coverage source.
- Root `Makefile`: `PROJECTS`, the `run-*` targets, and the `help` text.
- `src/clients/tvc/Makefile`, `src/quant/ibp/Makefile`,
  `src/quant/rebalance_arb/Makefile`, and the new `src/quant/risk/Makefile`:
  `ROOT` depth, the `tests/...` and `--cov=src/...` paths, and the `run` module.
- `docs/runbooks/{tradingview-e2e,ibp-e2e,rebalance-arb-e2e}.md` and
  `docs/runbooks/README.md`: the `make -C` invocation paths.
- Historical specs (`docs/specs/clients/tvc/tradingview-client.md`,
  `docs/specs/clients/tvc/tradingview-call-budget.md`, `docs/specs/hygiene/src-tests-restructure.md`): a one-line
  "renamed to `clients.tvc`" note rather than rewriting history.
- Tests that pin paths: `tests/*/test_make_targets.py` and
  `tests/clients/tvc/test_packaging.py`.
- `.github/workflows/ci.yml`: **no per-package paths** (it runs `make install` /
  `make test` and `bandit -r src`), so it needs no change.

## Target structure

```
src/
  paradex_cli/                 # unchanged (execution client)
  clients/
    __init__.py
    tvc/                       # was src/tradingview/
      __init__.py  auth.py  budget.py  client.py  cli.py  tools.py
      __main__.py  Makefile
  quant/
    __init__.py
    ibp/                       # was src/ibp/
    rebalance_arb/             # was src/rebalance_arb/
    risk/                      # new (from PR #44's risk_metric.py)
      __init__.py
      metric.py                # pure math
      candles.py               # Bar + Candles protocol
      sources/{tvc,binance,yahoo,csv}.py
      report.py                # table/JSON rendering
      cli.py  __main__.py  Makefile
```

Console scripts: `paradex-cli` (unchanged), `tvc` (was `tradingview`), `ibp`,
`rebalance-arb`, `risk-metric` (new).

## Open questions

| # | Question | Proposed resolution |
| --- | --- | --- |
| Q1 | Subpackage names under `quant`? | Keep `ibp` and `rebalance_arb` to minimise churn (`quant.rebalance_arb` reads a little redundantly, but renaming adds risk for no behaviour gain). |
| Q2 | Where does the generic `table` renderer live? | Keep it inside each group for now (`clients.tvc.tools` and a small `quant` helper); extract a shared module only if a third user appears. |
| Q3 | PR #44 (`risk_metric` in `src/tradingview/`) disposition? | **Supersede**: close it and land the same content at its final home (`quant.risk`) in Stage B, so `risk_metric` never moves twice. |
| Q4 | Default `risk` source, and CLI flag? | `--source tvc` default (reproduces the `INDEX:BTCUSD` deep-history work); `binance`/`yahoo` for no-auth, `csv` for offline. |
| Q5 | Do `TRADINGVIEW_*` env vars get renamed? | No: they name the service, not the package; keep them (e.g. `TRADINGVIEW_MCP_URL`, `TRADINGVIEW_STATE_DIR`). |

## Acceptance criteria

Prefixes: `layout-*`, `pkg-*`, `tool-*`, `risk-*`, `doc-*`, `suite-*`.
Source tags: `B1`-`B8` = TDD baseline, `PRJ-*` = project-mandatory (`AGENTS.md`),
`X` = elicited from the user.

### Stage A: rename `tradingview` → `clients.tvc`

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| layout-1 | Given the tree, when inspected, then the client is under `src/clients/tvc/` and its tests under `tests/clients/tvc/`, and nothing is tracked under `src/tradingview/`. | X | `git ls-files` check | pass |
| layout-2 | Given the source, when searched, then no `import tradingview` / `from tradingview` remains; internal imports are `clients.tvc.*`. | X | grep + suite imports | pass |
| pkg-1 | Given the package, when installed, then the `tvc` console script and `python -m clients.tvc` both run, and **no `tradingview` script is exposed**. | B5, PRJ-exec | `test_packaging.py` | pass |
| pkg-2 | Given `pyproject.toml`, when inspected, then `packages.find` includes `clients*` and coverage includes `src/clients/tvc`. | B5 | `test_packaging.py` | pass |
| tool-1 | Given the root and package `Makefile`s, when `make test`/`coverage`/`run` run, then they target the new paths and pass. | B5 | `make test`, `make -C src/clients/tvc test` | pass |
| doc-1 | Given README and `AGENTS.md`, when read, then they describe the `clients`/`quant` split and the `tvc` name. | X | manual review | pass |
| suite-1 | Given the rename, when the suite runs, then the same behaviour is covered (no test weakened or removed). | B5 | `make test` counts unchanged | pass |

### Stage B: `quant.risk` with pluggable sources

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| risk-1 | Given each `--source` (tvc, binance, yahoo, csv), when the same symbol/interval is requested, then it yields bars and the metric is computed identically from them. | B1, X | `test_sources.py` (stubbed), `test_cli.py` | pass |
| risk-2 | Given the metric math, when run against the Pine script, then it matches to floating-point precision on closed bars. | B1, PRJ-e2e | `test_risk_metric_e2e.py` | pass |
| risk-3 | Given a source that fails or returns nothing, when `risk-metric` runs, then it exits non-zero with a clear message and **does not substitute** another source's data. | B3, PRJ-degraded | `test_degraded_paths.py` | pass |
| risk-4 | Given the `tvc` source is unused, when the package is imported and the other sources run, then `clients.tvc` is not imported (the MCP dependency is lazy). | B1, X | `test_sources.py` | pass |
| risk-5 | Given `quant.risk`, when installed, then `risk-metric` (console script) and `python -m quant.risk` both run. | B5, PRJ-exec | `test_packaging.py` | pass |
| risk-6 | Given the offset sweep and cycle readings, when run on a fixed series, then the tables and `--json` shape are stable. | B1, B6 | `test_report.py` | pass |

### Stage C: move `ibp` and `rebalance_arb` under `quant`

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| layout-3 | Given the tree, when inspected, then `ibp` and `rebalance_arb` live under `src/quant/` with tests under `tests/quant/`, and nothing is tracked under `src/ibp/` or `src/rebalance_arb/`. | X | `git ls-files` check | pass |
| pkg-3 | Given the packages, when installed, then `ibp` and `rebalance-arb` console scripts and `python -m quant.ibp` / `python -m quant.rebalance_arb` all run. | B5, PRJ-exec | `test_make_targets.py` | pass |
| tool-2 | Given the moved `Makefile`s, when each package's targets run, then paths resolve and the suite passes. | B5 | `make test` | pass |
| suite-2 | Given the moves, when the suite runs, then the same behaviour is covered (no test weakened or removed). | B5 | `make test` counts unchanged | pass |

**Recorded as not applicable**

- *Performance*: moves only; no runtime path changes.
- *Security/secrets*: unrenamed `TRADINGVIEW_*` env vars carry no secrets (tokens
  stay in the keyring); no new credential surface.
- *Data correctness*: `quant.risk` sources surface each provider's prices verbatim;
  the metric math is already pinned (risk-2).

## Test plan

- Moves use `git mv`; imports are rewritten line-anchored so prose/docstrings are
  not mangled.
- `pyproject.toml`: `packages.find` include becomes
  `["paradex_cli*", "clients*", "quant*"]`; `pythonpath`/`testpaths` unchanged;
  entry points updated; coverage `source` stays `src`.
- Path-sensitive tests fixed for their new depth (README path, each `Makefile`
  path, the live-shapes fixture dir).
- New: `test_sources.py` (each source stubbed; a failing source is surfaced, not
  substituted), `test_report.py`, `test_degraded_paths.py` (risk).
- `clients.tvc` keeps its existing `FakeMcpServer`/`FakeKeyring` doubles.
- Network-gated: the risk↔script match (`MARKETS_E2E=1`) and the existing live
  calls.

## Risks and deferred work

| ID | Item | Disposition | Status |
| --- | --- | --- | --- |
| R1 | Moving `ibp` one level deeper may break its `DATA_DIR` resolution (repo-root `data/`). | Add a test that the resolved path is unchanged after the move. | open |
| R2 | `Makefile` `ROOT ?= ../..` depth changes for nested packages. | Per-package `ROOT` becomes `../../..`; a make-target test pins it. | open |
| R3 | Two test files share basenames under pytest's import mode. | `tests/**/__init__.py` already make dirs packages; keep that. | mitigated |
| R4 | Third consumers of the `table` renderer force an extraction. | Deferred until then. | deferred |
| F1 | Single `markets/` root consolidation. | Later, if ever. | deferred |
| F2 | The `tradingview` → `tvc` state-dir/env compatibility (anyone with the old env vars). | Keep `TRADINGVIEW_*` names; no migration needed. | deferred |

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| Stage A (layout-1/2, pkg-1/2, tool-1, doc-1, suite-1) | PR #45. `make test` 456 passed / 10 skipped; no `tradingview` console script and `import tradingview` fails; `make -C src/clients/tvc coverage` 89%; `pre-commit` clean. | pass |
| Stage B (risk-1..risk-6) | `make test` 478 passed / 10 skipped (clients/tvc 90, quant/risk 43); `make -C src/quant/risk coverage` 93%; the opt-in live test (`MARKETS_E2E=1`) matches the script; `pre-commit` clean. `risk-4` proven by a subprocess asserting `clients.tvc` is absent from `sys.modules` after building a non-tvc source. | pass |
| Stage C (layout-3, pkg-3, tool-2, suite-2) | `git mv` of both packages + tests under `src/quant/` / `tests/quant/`; `ibp` and `rebalance-arb` console scripts and `python -m quant.ibp` / `python -m quant.rebalance_arb` run; `ibp` `DATA_DIR` still resolves to `<repo>/data` (parents[3]); `make test` 478 passed / 10 skipped (quant/ibp 13, quant/rebalance_arb 29; counts unchanged); `pre-commit` clean. | pass |
| suite (A + B + C) | No test removed: the client's `risk_metric` tests moved to `tests/quant/risk`; total grew 456 → 478. | pass |

## Build log

- Phase 1-2: framed after confirming the OS/PyPI `tradingview` clash; agreed the
  pragmatic two-group split, `quant` as the analytics parent, `tvc` as the client
  name, and pluggable risk sources.
- Stage A (#45): `git mv src/tradingview src/clients/tvc`, line-anchored import
  rewrite, `pyproject`/Makefiles/docs/tests updated. Kept the service identity
  (keyring service, state dir, server URL) so no re-login is forced.
- Stage B: split the monolith into `quant.risk.metric` (pure math),
  `candles` (Bar + `Source` protocol), `report` (sweep/cycle readings/overlay)
  and `sources/{tvc,binance,yahoo,csv}` behind `build_source`, which imports only
  the chosen source. `risk-metric` console script + `python -m quant.risk`.
  `clients.tvc` no longer holds the analysis.
- Stage C: moved `ibp` and `rebalance_arb` (with their tests) under
  `src/quant/`; `ibp`'s `DATA_DIR` deepened to `parents[3]` so it still resolves
  to `<repo>/data`; `pyproject`, the root and package Makefiles, README,
  AGENTS.md, the runbooks and the path-pinning tests updated. The root
  aggregator runs five projects: `paradex_cli clients/tvc quant/ibp
  quant/rebalance_arb quant/risk`.
