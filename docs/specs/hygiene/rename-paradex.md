# Spec: Rename `paradex_cli` to `paradex`

- **Slug:** rename-paradex
- **Project:** monorepo (`src/paradex_cli/` and repository wiring)
- **Date:** 2026-12-19
- **Status:** done

## Request

Rename the `paradex_cli` package and `paradex-cli` console script to `paradex`. The current name collides with the official `tradeparadex/paradex-cli` package on PyPI and `PATH`. Because this monorepo is command-line driven, the `-cli` suffix is unnecessary. The name `paradex` is currently free on PyPI, free in the `tradeparadex` GitHub organization, and distinct from the `paradex_py` SDK import name. The package stays top-level at `src/paradex/` to keep execution separate from `src/clients/` (read-only service adapters) and `src/quant/` (analytics).

## Scope

**In scope**

- Directory moves via `git mv`: `src/paradex_cli/` to `src/paradex/` and `tests/paradex_cli/` to `tests/paradex/`.
- Internal import rewrites from `paradex_cli` to `paradex`, and test import rewrites from `tests.paradex_cli` to `tests.paradex`.
- CLI metadata: `prog="paradex"` and updated usage epilog and docstrings in `src/paradex/cli.py` and `src/paradex/__main__.py`.
- Packaging and build wiring: `pyproject.toml` (`[project.scripts]` and `packages.find`), root `Makefile`, and `src/paradex/Makefile`.
- Security config: `.gitleaks.toml` allowlist (add `src/paradex/credentials.py`, keep prior paths for history scans).
- Cross-package tests that pin the project list or path: `tests/clients/tvc/test_packaging.py` and `tests/quant/risk/test_packaging.py`, plus `tests/paradex/test_make_targets.py` and `tests/paradex/test_cli_subprocess.py`.
- Documentation updates: `README.md`, `AGENTS.md`, `CONTRIBUTING.md`, `.github/SECURITY.md`, `src/paradex/README.md`, `src/quant/risk/README.md`, `docs/runbooks/paradex-e2e.md`, and `docs/runbooks/README.md`.
- Historical specs: move `docs/specs/paradex_cli/` to `docs/specs/paradex/` via `git mv`, keeping internal historical prose intact.

**Out of scope / non-goals**

- Any behavioral change to authentication, deposits, subkeys, market queries, options filtering, or order execution.
- Moving `paradex` under `src/clients/` or consolidating under a single `markets/` root package.
- Renaming runtime state or environment variables: keep keyring service `markets.paradex`, credential path `~/.config/paradex/credentials.json`, and `PARADEX_*` env vars unchanged so no re-authentication or migration is required.
- Installing or wrapping `tradeparadex/paradex-cli` or `tradeparadex/mcp-paradex-py` in this repository.
- Modifying `pyproject.toml` Python version floor (`>=3.14`).
- Publishing to PyPI.
- Rewriting historical specs in `docs/specs/common/` or `docs/specs/hygiene/` (add a brief rename note where relevant rather than altering historical records).

## Open questions

| ID | Question | Proposed resolution |
| --- | --- | --- |
| Q1 | Move `docs/specs/paradex_cli/` to `docs/specs/paradex/`, or keep the folder name? | **Resolved (approved):** Move with `git mv docs/specs/paradex_cli docs/specs/paradex` so `docs/specs/` stays aligned with `src/`. Leave internal historical prose intact. |
| Q2 | Keep the `make run` target at the root pointing at `src/paradex`, or also add `run-paradex`? | **Resolved (approved):** Retire root `make run` and replace it with `make run-paradex` for consistency with `run-rebalance-arb`, `run-ibp`, `run-tvc`, `run-slack-bot`, and `run-risk`. Keep `make -C src/paradex run` as-is. |
| Q3 | Reinstall editable package metadata during verification? | **Resolved (approved):** Yes. Run `make install` and remove any stale `.venv/bin/paradex-cli` shim so `pkg-2` verifies a clean environment. |
| Q4 | Branch base for implementation? | **Resolved (approved):** Implement on `chore/rename-paradex` cut from `origin/develop`. |

## Documentation and tooling surface

Every tracked file that currently references `paradex_cli` or `paradex-cli` falls into one of four groups:

- Package and tests: `src/paradex_cli/` (15 files, including `Makefile` and `README.md`) and `tests/paradex_cli/` (21 files, including `conftest.py` and `fakes.py`).
- Cross-package tests: `tests/clients/tvc/test_packaging.py` and `tests/quant/risk/test_packaging.py`.
- Root config and tooling: `pyproject.toml`, `Makefile`, `.gitleaks.toml`, `.github/SECURITY.md`, `README.md`, `AGENTS.md`, `CONTRIBUTING.md`, `src/quant/risk/README.md`.
- Runbooks and historical specs: `docs/runbooks/paradex-e2e.md`, `docs/runbooks/README.md`, 16 specs in `docs/specs/paradex_cli/`, 2 specs in `docs/specs/common/` (`degraded-paths.md`, `live-e2e.md`), and 4 specs in `docs/specs/hygiene/` (`ci-and-precommit.md`, `package-taxonomy.md`, `src-tests-restructure.md`, `vuln-scanning.md`).

Note on `.gitleaks.toml`: keep the two prior allowlist paths (`src/paradex_cli/credentials.py` and `paradex-cli/paradex_credentials.py`) alongside the new `src/paradex/credentials.py` so git history scanning stays green.

Note on `src/markets.egg-info/`: this generated directory is untracked or rebuilt by `make install`. Running `make install` refreshes `entry_points.txt`, `top_level.txt`, and `SOURCES.txt`.

## Acceptance criteria

Prefixes: `layout-*` (paths and imports), `pkg-*` (console script and packaging), `tool-*` (Makefiles and security config), `doc-*` (documentation), `state-*` (runtime state compatibility), `suite-*` (overall suite).
Source tags: `B1` to `B8` = TDD baseline, `PRJ-*` = project-mandatory (`AGENTS.md`), `X` = elicited from the user.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| layout-1 | Given the repository tree, when inspected with `git ls-files`, then the package lives under `src/paradex/` and tests under `tests/paradex/`, and nothing is tracked under `src/paradex_cli/` or `tests/paradex_cli/`. | X | `git ls-files` check | pass |
| layout-2 | Given `src/` and `tests/`, when searched for `paradex_cli`, then no import (`import paradex_cli`, `from paradex_cli`, `from tests.paradex_cli`) remains. | X | `git grep` check + `make test` | pass |
| pkg-1 | Given an editable reinstall (`make install`), when invoking `.venv/bin/paradex --help` and `.venv/bin/python -m paradex --help`, then both succeed with `prog="paradex"` and zero references to `paradex-cli` in help output. | B5, B6, PRJ-exec | `tests/paradex/test_cli_subprocess.py` | pass |
| pkg-2 | Given the venv after reinstall, when checking `.venv/bin/`, then no `paradex-cli` console script is exposed and `import paradex_cli` fails with `ModuleNotFoundError`. | X, B6 | `tests/paradex/test_cli_subprocess.py` | pass |
| pkg-3 | Given `pyproject.toml`, when inspected, then `[project.scripts]` exposes `paradex = "paradex.cli:main"` and `packages.find` includes `paradex*` instead of `paradex_cli*`. | B5, B6 | `tests/clients/tvc/test_packaging.py`, `tests/quant/risk/test_packaging.py` | pass |
| tool-1 | Given the root `Makefile` and `src/paradex/Makefile`, when running `make test`, `make coverage`, `make run-paradex`, and `make -C src/paradex help`, then all targets resolve `src/paradex` and `tests/paradex`, root `make run` is removed, and all targets pass. | B5, X | `tests/paradex/test_make_targets.py`, `make test` | pass |
| tool-2 | Given `.gitleaks.toml`, when `gitleaks` scans the working tree and history, then `src/paradex/credentials.py` field-name literals are allowlisted and historical paths remain allowlisted. | PRJ-sec | CI `gitleaks` check (not installed locally) | pending (CI) |
| state-1 | Given existing user credentials and environment variables (`markets.paradex` keyring service, `~/.config/paradex/credentials.json`, `PARADEX_*`), when running `paradex auth status`, then credentials resolve identically with no re-login or migration. | B1, PRJ-sec | `tests/paradex/test_paradex_credentials.py` | pass |
| doc-1 | Given `README.md`, `AGENTS.md`, `CONTRIBUTING.md`, `.github/SECURITY.md`, `src/paradex/README.md`, `src/quant/risk/README.md`, and `docs/runbooks/`, when read, then active commands and paths use `paradex` and `src/paradex/`. | X | `git grep` + manual review | pass |
| suite-1 | Given the rename, when `make test` runs across all projects, then test counts match the pre-rename baseline with no test weakened, skipped, or deleted. | B2, B5 | `make test` | pass |

Recorded as not applicable:

- Performance and limits: rename only; no runtime behavior changes.
- Data correctness: no market, sizing, or deposit math changes.
- Environments: mainnet/testnet naming and `--allow-mainnet` guard are unchanged.
- Degraded paths: existing degraded-path behavior and tests move intact.
- Live E2E: no new external integration; existing `MARKETS_E2E=1` tests move intact under `tests/paradex/` (not required to re-run against network for a pure rename).

## Test plan

- Before editing: record the baseline `make test` count from `develop`.
- Reinstall check: remove the stale `.venv/bin/paradex-cli` entry (if `pip install -e . --no-deps` leaves it behind, uninstall `markets` first or delete the stale script and verify) so `pkg-2` tests a clean environment.
- Extended tests:
  - `tests/paradex/test_cli_subprocess.py`: update `CONSOLE_SCRIPT` to `paradex`, update `python -m paradex` invocations, and assert help output uses `paradex` without `paradex-cli`.
  - `tests/paradex/test_make_targets.py`: update `PROJECT = HERE / "src" / "paradex"` and string assertions for `for project in paradex` and `make -C src/paradex`.
  - `tests/clients/tvc/test_packaging.py` and `tests/quant/risk/test_packaging.py`: update the pinned `PROJECTS` assertion string and verify `make run-paradex` / no `run:` target if covered.
- Verification commands: `make install`, `make test`, `make -C src/paradex coverage`, `pre-commit run --all-files`, and `git grep` checks for leftover `paradex_cli` / `paradex-cli` references outside historical specs and `.gitleaks.toml`.
- Live/manual: not required (pure rename). Optional sanity check: run `.venv/bin/paradex --env testnet auth status` against existing keyring entries.

## Risks and deferred work

| ID | Risk or deferred item | Disposition | Status |
| --- | --- | --- | --- |
| R1 | Editable reinstall via `pip install -e . --no-deps` can leave behind the old `.venv/bin/paradex-cli` shim on existing dev machines. | Mitigated locally: `make install` uninstalled `markets 0.1.0` and removed `.venv/bin/paradex-cli`, leaving only `.venv/bin/paradex`. Verified by `pkg-2`. | mitigated |
| R2 | `tradeparadex` could theoretically adopt the name `paradex` on PyPI or as a binary in the future. | Accepted; upstream already ships `paradex-cli`, `paradex-py`, and `mcp-paradex`, and this monorepo does not publish to PyPI. | accepted |
| R3 | Existing test filenames like `test_paradex_cli.py` and `test_cli_split.py` still contain `_cli`. | Leave test filenames as-is to minimize diff noise; only rename the directory and imports. | deferred |
| R4 | Historical specs reference `paradex_cli` / `paradex-cli`. | Keep historical prose intact; add a one-line rename note if moved (Q1). | deferred |
| R5 | Current working branch was `feat/slack-bot-job-runner`. | Mitigated: cut `chore/rename-paradex` from `origin/develop`. | mitigated |

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| layout-1 | `git ls-files src/paradex_cli tests/paradex_cli docs/specs/paradex_cli` returned 0 files. | pass |
| layout-2 | `git grep` across `src/` and `tests/` found zero remaining `paradex_cli` imports; only historical spec filenames and the negative assertion remain. | pass |
| pkg-1 | `test_help_uses_paradex_and_legacy_name_is_absent` passed for both `.venv/bin/paradex --help` and `python -m paradex --help`. | pass |
| pkg-2 | `make install` replaced `.venv/bin/paradex-cli` with `.venv/bin/paradex`; `import paradex_cli` fails with `ModuleNotFoundError`. | pass |
| pkg-3 | `tests/clients/tvc/test_packaging.py` and `tests/quant/risk/test_packaging.py` passed; `pyproject.toml` declares `paradex = "paradex.cli:main"` and `paradex*`. | pass |
| tool-1 | `tests/paradex/test_make_targets.py` passed including `make -n run-paradex` and confirming root `make run` has no target. | pass |
| tool-2 | `.gitleaks.toml` updated to allowlist `src/paradex/credentials.py` alongside historical paths. `gitleaks` is not installed locally; verify in CI. | pending (CI) |
| state-1 | `tests/paradex/test_paradex_credentials.py` passed with `markets.paradex` keyring service, credential path, and `PARADEX_*` env vars unchanged. | pass |
| doc-1 | Updated `README.md`, `AGENTS.md`, `CONTRIBUTING.md`, `.github/SECURITY.md`, `src/paradex/README.md`, `src/quant/risk/README.md`, `docs/runbooks/README.md`, and `docs/runbooks/paradex-e2e.md`; runbook make-target test passed. | pass |
| suite-1 | Baseline 622 passed, 16 skipped. Post-rename `make test`: 623 passed, 16 skipped (paradex 376/10, tvc 90/1, slack_bot 58/2, ibp 13/1, rebalance_arb 29/1, risk 57/1). `src/paradex` coverage 95%; `ruff check` and `bandit -ll` clean. | pass |

## Build log

- Drafted spec after verifying `paradex` is free on PyPI (404), in `tradeparadex`, in `paradex-py`, and on local `PATH`, while `pdex` and `pdx` are both taken on PyPI.
- Audited all tracked references to `paradex_cli` and `paradex-cli` across `src/`, `tests/`, configs, runbooks, and specs.
