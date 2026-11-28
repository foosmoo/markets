# Spec: Separate source from tests; one root project with packages

- **Slug:** src-tests-restructure
- **Project:** monorepo (`paradex-cli` first)
- **Date:** 2026-11-28
- **Status:** all three staged PRs built and verified.
- **PRs:** `paradex-cli`, `rebalance-arb`, `ibp` (all done).

## Request

Functional modules and their tests currently sit side by side in each project
directory (`paradex_cli.py` next to `test_paradex_cli.py`). Separate them into a
monorepo-root `src/` and `tests/`, with each project a real package under
`src/`, one shared virtualenv and one `pyproject.toml`, delivered in three
staged PRs so each move is reviewable and green on its own.

## Scope

**In scope (PR 1 — paradex-cli)**

- Move the modules to `src/paradex_cli/` and the tests to `tests/paradex_cli/`.
- Make `paradex_cli` a package: `__init__.py`, `__main__.py`, and a
  `paradex-cli` console script.
- Absolute package imports (`from paradex_cli import credentials`, etc.).
- One root `pyproject.toml`: package discovery from `src/`, entry point, pytest
  and coverage config. One root `requirements.txt`; each package owns its make
  targets in `src/<pkg>/Makefile`, and the root `Makefile` aggregates.
- Move the specs to `docs/specs/`.
- Update README, AGENTS.md and Dependabot.
- Remove the old `paradex-cli/` directory (only an untracked venv and caches
  remained).

**Out of scope / non-goals**

- Moving `rebalance-arb` and `ibp` (PRs 2-3). They keep their own venvs and
  Makefiles until then.
- Any behavioural change to the CLI. The command surface, output and exit codes
  are unchanged except that the program name in usage/hints is now
  `paradex-cli`.
- Publishing the package to an index.
- A single `requirements.txt` for all three projects (happens as PRs 2-3 merge).

## Open questions

| Question | Resolution |
| --- | --- |
| How wide? | Monorepo root `src/` + `tests/`, all three projects eventually. |
| Package or flat src? | Real package `src/paradex_cli/` with `pyproject.toml` and a console script. |
| Environment? | One root `.venv`, one `pyproject.toml`, one root `requirements.txt` (Dependabot target). |
| Delivery? | Three staged PRs: paradex-cli, rebalance-arb, ibp. |
| Dependencies source of truth? | Root `requirements.txt` (pinned); `pyproject.toml` handles packaging, entry points and tool config, so there is no pin drift. |
| `paradex_cli.py` references in hints? | Renamed to `paradex-cli`, since the file no longer exists. |

## Acceptance criteria (PR 1)

Prefixes: `layout-*`, `pkg-*`, `tool-*`, `doc-*`, `suite-1`.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| layout-1 | Given the tree, when inspected, then every paradex module is under `src/paradex_cli/` and every test under `tests/paradex_cli/`, and nothing is tracked under `paradex-cli/`. | X | `git ls-files` check | pass |
| layout-2 | Given the source, when searched, then there are no flat `import paradex_*` / `from paradex_*` imports; internal imports are `paradex_cli.*`. | X | grep + suite imports | pass |
| pkg-1 | Given `src/paradex_cli`, when installed, then `paradex-cli` (console script) runs the CLI. | X, PRJ-exec | `test_python_m_entry_point_runs_the_cli` + manual | pass |
| pkg-2 | Given the package, when `python -m paradex_cli` runs, then it behaves the same as the console script. | PRJ-exec | `test_python_m_entry_point_runs_the_cli` | pass |
| tool-1 | Given the root Makefile, when `make test` and `make coverage` run, then the full suite passes and coverage is measured from `src`. | B5 | `make test`, `make coverage` | pass |
| tool-2 | Given `make run`, `make help-commands` and a wrapper, when each runs, then the invocation is rooted in `src` (`python -m paradex_cli`). | PRJ-exec | `test_make_order_plan_echoes_the_command`, `test_make_order_wrappers_all_exist` | pass |
| tool-3 | Given the tooling, when inspected, then the CLI wrappers live in `src/paradex_cli/Makefile`, the root `Makefile` does not include it, and root `test`/`coverage`/`run` delegate to the project. | X | `test_root_aggregates_the_project_targets` | pass |
| doc-1 | Given README and AGENTS.md, when read, then they describe the root package, the root venv, the tests directory and the staged migration. | X | `test_readme_documents_the_order_commands` (path fixed) + manual | pass |
| doc-2 | Given Dependabot config, when read, then the paradex pip entry points at `/`. | X | review | pass |
| suite-1 | Given the move, when the suite runs, then the same behaviour is covered (no test removed) and the projects still to move are untouched. | B5 | `make test`: 281 passed, 1 skipped; 94% | pass |

**Subsequent PRs (tracked here, not built)**

- `rebalance-arb`: **done** — `src/rebalance_arb/`, `tests/rebalance_arb/`,
  `Makefile` (`help` default, `test`, `coverage`, `coverage-html`, `run`),
  console script `rebalance-arb`, deps folded into the root set; the old
  `rebalance-arb/` directory is gone.
- `ibp`: **done** — `src/ibp/`, `tests/ibp/`, `Makefile`, console script `ibp`;
  runtime data moves to the repo-root `data/` (override `IBP_DATA_DIR`), and the
  existing local kline cache was carried over. Its dependencies were already in
  the shared root set.
- Final AGENTS.md/README state: three packages, one venv, no per-project dirs.

## Test plan

- Move with `git mv`, then rewrite imports line-anchored (so prose such as
  `paradex_cli.py` in docstrings is not mangled).
- `pyproject.toml` supplies `pythonpath = ["src"]`, `testpaths = ["tests"]`,
  coverage `source = ["src"]`, tests omitted.
- Fix the two path-sensitive tests for their new depth (`README.md` location,
  `src/paradex_cli/Makefile` location).
- Run the full suite and coverage; exercise the console script, `python -m`,
  `make run`, and a `make -n` wrapper.

## Risks and deferred work

- **One venv replaced three.** All runtime dependencies now live in the root
  `requirements.txt`; the old project venvs are gone.
- **The old `paradex-cli/.venv` was removed.** Anyone with a shell/script
  pointing into it must use the root `.venv`.
- **`paradex-cli/` no longer exists.** The specs moved to `docs/specs/`.
- **Program name in help/hints changed** to `paradex-cli`; no test asserted the
  old strings, but external notes might.
- The root `requirements.txt` is the pin source; `pyproject.toml` deliberately
  does not duplicate versions, to avoid drift.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| layout-1, layout-2, pkg-1, pkg-2, tool-1, tool-2, tool-3, doc-1, doc-2 | make test / manual | pass |
| suite-1 | `make test`, `make coverage` | pass — 281 passed, 1 skipped; 94%; `paradex_l1` and `page` 100% |
| PR 2 (rebalance-arb) | `make test`, `make -C src/rebalance_arb help`, console script | pass — 28 passed; console script and `python -m` run; coverage 78% (existing code, surfaced for the first time) |
| PR 3 (ibp) | `make test`, `make -C src/ibp help`, console script | pass — 8 passed; console script runs the slicer; coverage 69% (existing code, surfaced for the first time) |

## Build log

- Phase 1-2: chose monorepo-root packages, one venv/pyproject, and three staged
  PRs after confirming the three projects' imports and path assumptions.
- PR 1: moved with `git mv`; rewrote imports; added `__init__`/`__main__`; root
  `pyproject.toml`, root `Makefile` and `requirements.txt`, plus
  `src/<pkg>/Makefile` for the project targets; moved specs
  to `docs/specs/`; updated README/AGENTS/Dependabot; removed the old dir.
- A first import rewrite dropped line endings and concatenated adjacent
  imports; restored from the index and redid it newline-safely before running
  the suite.
- Verified: console script and `python -m` both run; `make test`, `make
  coverage`, `make run` and a wrapper all work; `__main__` is covered by a test.
- PR 2: moved rebalance-arb the same way; added its `Makefile` (`help`
  default) and console script; folded its deps into `requirements.txt`. The
  root `coverage` loop caught a missing `coverage` target in the new project
  Makefile, which was fixed. Two test files sharing the basename
  `test_make_targets.py` collided under pytest's default import mode; the test
  directories are now packages (`tests/__init__.py` etc.), so names are unique.
- PR 3: moved ibp the same way. `DATA_DIR` now resolves to `<repo>/data`
  (override `IBP_DATA_DIR`), and the local kline cache in `ibp/data` was moved
  there. `ibp`'s `main()` takes no arguments and has no `--help`; that is
  pre-existing behaviour and the move preserves it. The final suite is 319
  passed, 1 skipped; per-project coverage is paradex 94%, rebalance 78%, ibp 69%
  (the latter two are existing code, surfaced for the first time).
- Revised after review: the CLI wrappers moved from a root `commands.mk`
  (included by the root Makefile) into `src/paradex_cli/Makefile`, owned by the
  package. The root Makefile now only aggregates, and the wrappers run as
  `make -C src/paradex_cli <target>`. PRs 2-3 will follow the same pattern.
