# Security policy

## Supported versions

The main branch receives security fixes. The develop branch is the integration branch and may contain unreleased changes.

## Reporting a vulnerability

Do not report a security vulnerability in a public issue, discussion, or pull request.

Use GitHub private vulnerability reporting: open the Security and quality tab and select Report a vulnerability, or go to https://github.com/foosmoo/markets/security/advisories/new.

Include:

- the affected component (paradex_cli, clients/tvc, quant/ibp, quant/rebalance_arb, quant/risk, or the repository tooling),
- the commit on main where you reproduced the issue,
- the steps to reproduce it, and
- the impact you expect.

Do not include real private keys, seed phrases, API tokens, or account addresses in the report.

## What to expect

Reports are handled on a best-effort basis. There is no bug bounty and no response-time guarantee. Maintainers will acknowledge the report, ask for more detail when needed, and coordinate a fix and disclosure with you.

## Scope

In scope: the code and workflows in this repository, including the Python packages under src/ and the CI and documentation under .github/.

Out of scope: vulnerabilities in third-party services or upstream dependencies (report those to the provider), and issues that require credentials you do not own.
