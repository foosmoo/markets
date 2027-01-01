# Contributing

Thank you for reading this guide. It shows that you care about the quality of the contribution, and that is appreciated. Contributions of all kinds are welcome: bug reports, documentation fixes, tests, and code.

## Development setup

Run these commands from the repository root:

```bash
make install
make test
make coverage
```

`make e2e` runs the opt-in live tests against real services. They are gated by `MARKETS_E2E=1` and may need credentials.

Install the git hooks once per clone:

```bash
pip install pre-commit
pre-commit install
pre-commit run --all-files
```

## Branching flow

The flow is: feature branch (no PR) → develop (PR) → main (PR).

The repository uses two long-lived branches:

- main holds releases only.
- develop is the default and integration branch. All feature pull requests target it.

For each change:

1. Update develop and cut a short-lived branch. Use a prefix such as feat, fix, chore, docs, test, refactor, style, or ci.

   ```bash
   git checkout develop
   git pull
   git checkout -b feat/<name> develop
   ```

2. Commit with a conventional message, for example `feat(paradex): added foo` or `fix(clients/tvc): resolved bar`.
3. Open a pull request into develop. A pull request and at least one approval from a CODEOWNER are required.
4. Wait for the required checks to pass: tests, pre-commit lint, bandit (SAST), gitleaks (secrets), and pip-audit.
5. A maintainer merges the pull request.

To release, open a pull request from develop into main. It follows the same rules. After it merges, fast-forward develop back onto main:

```bash
git checkout develop
git merge --ff-only main
git push origin develop
```

Do not push directly to develop or main.

## Issue types

Use native GitHub issue types: Feature for a parent capability, Task for a scoped story under a Feature, and Bug for a defect. Attach Tasks and Bugs to the Feature as sub-issues. Use documentation, dependencies and issue:blocked labels when they add context. See docs/specs/hygiene/label-scheme.md.

## Tests and specs

- Tests live under tests/, mirroring src/.
- Every new behaviour needs a test. AGENTS.md lists the mandatory acceptance criteria, including offline tests, degraded-path coverage, and opt-in live tests.
- Feature specs live under docs/specs/, organized by package. Put cross-package specs under docs/specs/common/ and repository hygiene specs under docs/specs/hygiene/.

## Documentation

Follow the documentation style in AGENTS.md: short sentences, plain language, and no em-dashes.

Keep throwaway notes, drafts, and one-off scripts in .scratch/ at the repository root. That directory is gitignored.

## Use of LLM tools

Large language model (LLM) tools are welcome here. This repository uses them for day-to-day development. AGENTS.md and the skill under .agents/skills/ guide agent contributors, and the Agent Skills format means OpenCode, Cursor, Antigravity, and other supporting tools can all load it.

Shift the effort left. Decide the requirements and acceptance criteria before the build starts, and let the spec drive the code. Each criterion should be falsifiable, and each one should map to a test. Cover the positive path and the negative and degraded paths. The test output is the evidence that the criteria are met; reading every line is not.

The person who opens a pull request stays responsible for the change and its evidence. Review focuses on requirements, interfaces, and risk. Do not paste secrets, keys, or tokens into a prompt.

You do not need to label a change as AI-generated. Describe what the change does and how to verify it, as for any other pull request.

## Reporting a bug

Check the existing issues first to avoid duplicates. Open a Bug issue with:

- the command and arguments you ran,
- what you expected to happen,
- what happened instead, and
- your environment (commit or version, OS, Python version, and the Paradex environment if relevant).

Redact private keys, seed phrases, API tokens, and account addresses before you post. Do not report a security vulnerability in a public issue. Use the Security tab to report it privately.

## Layout

Packages live under src/ with tests under tests/. See README.md for the package table. See AGENTS.md for the layout, module maturity scale, documentation style, and build criteria.
