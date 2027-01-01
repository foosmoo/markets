# AGENTS.md

Guidance for agents working in the `markets` monorepo.

## Layout

A Python monorepo. Packages live under `src/` and their tests under
`tests/`, sharing the root `.venv`. Service clients are grouped under
`src/clients/`; analytics live under `src/quant/`.

- `src/paradex/`: Paradex REST client, deposit planner and limit-order CLI.
- `src/clients/tvc/`: read-only client for the TradingView MCP server (`tvc`
  CLI; OAuth login, tokens in the OS keyring).
- `src/quant/ibp/`: Binance BTCUSDT 5-minute session slicer.
- `src/quant/rebalance_arb/`: NDX rebalance flow scanner.
- `src/quant/risk/`: Relative Risk Metric analysis (`risk-metric` CLI) with
  pluggable price sources (tvc / binance / yahoo / csv).
- `src/agents/paradex/`: guarded CLI agent (`paradex-agent` CLI) built on
  `pydantic-ai-slim[openrouter]` calling `paradex` workflows in-process.
- `tests/paradex/`, `tests/clients/tvc/`, `tests/quant/ibp/`,
  `tests/quant/rebalance_arb/`, `tests/quant/risk/`, `tests/agents/paradex/`:
  their tests.

At the root, `make install` creates `.venv` and installs the packages;
`make test`, `make coverage` and `make e2e` aggregate the project targets. Each
package owns its own targets in `src/<project>/Makefile`; `make -C src/<project>
help` lists them (`test`, `coverage`, `run`, plus the CLI wrappers for Paradex).
Coverage lives in `pyproject.toml`. Run project commands from the repository
root with `make -C`.

## Module maturity

Every package under `src/` declares one of four maturity stages in its `README.md`
and in the root `README.md` package table:

- `ideation`: barebones proof of concept with basic offline tests; interfaces,
  degraded paths, and runbooks are still tentative.
- `building`: active build-out; core workflows have offline tests and specs while
  features or interfaces evolve.
- `functional`: usable end-to-end for its intended scope, with documented CLI,
  specs, degraded-path tests, and opt-in live or runbook coverage.
- `mature`: complete scope and stable interfaces, with high test coverage,
  degraded-path and live verification, and durable operational docs.

Update both READMEs when adding a module or promoting an existing one.

## Scratch space

Put throwaway artifacts (research and decision notes, one-off scripts, drafts)
in `.scratch/` at the repository root, which is gitignored. Keep durable docs in
`docs/` (`docs/specs/<package>/` for package specs, `docs/specs/common/` for
cross-package specs, and `docs/specs/hygiene/` for repo layout, CI, and
security specs), and promote an artifact out of `.scratch/`
into `docs/` if it turns out to be worth keeping. `.scratch/` is per-clone and
never shared, so nothing there is backed up.

## Documentation style

Use quasi-STE (Simplified Technical English) for durable documentation under `docs/` and repository guides:

- **Use short, single-idea sentences.** Prefer active voice and simple verb tenses. Aim for under 25 words per sentence in explanatory and procedural prose.
- **Define domain and model terms on first use.** Do not drop unexplained variable names, internal shorthand, or abbreviations into prose or table headers. Use one consistent term per concept. Keep standard financial and statistical terms natural (drawdown, volatility, moving average, VWAP, threshold).
- **Keep headings short and plain.** Use simple noun phrases for document and section titles. Put budgets, version numbers, parameters, and caveats in the opening sentences rather than overloading headings.
- **Avoid em-dashes.** Do not use em-dashes in prose or headings. Use periods, colons, commas, or parentheses instead.
- **Reserve backticks for code and commands.** Use backticks only for fenced code blocks, runnable commands, and inline code snippets. Keep ordinary prose, file paths, symbols, numbers, dates, dollar amounts, and percentages in plain text unless part of a command or code snippet.
- **Keep tables compact.** Use short column and row headers without bolding every first-column label, and move longer parameter definitions into superscript legends below the table.
- **Render math cleanly.** Use `$...$` inline and `$$...$$` display blocks for formulas. Escape literal currency dollar signs as `\$`. Avoid wrapping inline math directly inside parentheses (`($...$)`) or using backslash-punctuation spacing (`\,`, `\;`, `\!`), which GitHub Markdown parses before MathJax.

## Issue types and labels

Use native GitHub issue types and statuses. Do not use labels for workflow
state or issue type.

- Feature: a parent capability, equivalent to a Rally Feature. Keep child work under it with native sub-issues.
- Task: scoped work under a Feature, equivalent to a Rally Story.
- Bug: broken behavior or a regression, equivalent to a Rally Defect.
- Use labels only for extra context and exceptions: documentation, dependencies, issue:blocked, pr:held and pr:do-not-merge.
- Keep the legacy ready label until #90 moves the Slack build trigger to Todo status.

See docs/specs/hygiene/label-scheme.md.

## Branching and merging

Long-lived branches:

- `main`: releases only. Nothing lands here except a merge from `develop`.
- `develop`: the default and integration branch. All feature PRs target it.
- `feat/*`, `fix/*`, `chore/*`: short-lived branches cut from `develop`.

Flow: cut a short-lived branch from `develop`, open a PR into `develop` (a person
merges it), then open a PR from `develop` into `main` to release.

- Feature → `develop` and `develop` → `main` are both pull requests. A PR and at
  least one CODEOWNER approval are required.
- **Merging is a human step.** Agents open pull requests but never merge them; a
  person reviews and merges. This keeps a human in the loop.
- **Report the PR URL.** After opening a pull request, include its URL in the
  reply so it can be opened directly.
- **Keep the description about the change.** Do not add process commentary such
  as "not merging" or "awaiting merge" to the PR body; the workflow already
  covers who merges.
- **After a `develop` → `main` PR merges, fast-forward `develop` back onto
  `main`** (`git checkout develop && git merge --ff-only main && git push origin
  develop`) so the two branches stay identical and the next feature branch starts
  even.
- Rulesets on `develop` and `main` require a pull request, at least one CODEOWNER
  approval, and passing checks. Always target `develop` for feature PRs
  explicitly. Because `develop` is the default branch, tooling and GitHub's
  "Compare & pull request" will target it by default.

## Building a feature

When implementing a feature or change from a request, use the build-feature
skill in .agents/skills/build-feature/: clarify scope, agree acceptance
criteria, write the spec, then build test-first and verify. The criteria below
are mandatory for that skill and are additive to its TDD baseline.

## Build acceptance criteria (mandatory)

- **End-to-end layer for new integrations.** A feature that talks to an external
  service for the first time gets an opt-in, network-gated live end-to-end test.
  Unit tests alone are not sufficient, as the deposit work showed.
- **Degraded paths are tested.** Any fetch or dependency that can fail must have
  its DEGRADED / partial-data behavior exercised by a test. No substitute data is
  used silently.
- **No plaintext secret storage.** Do not add new plaintext credential stores.
  Follow the documented remediation path (read-only tokens, OS keyring, `op read`,
  or `age`/`sops`).
- **Environment-specific behavior is covered.** Testnet vs prod behavior must be
  tested, not assumed, before automating a service for the first time.
- **Executable logic is executed in tests.** Generated pages or scripts with real
  logic are not validated by string assertions alone; exercise the logic against a
  stub.
