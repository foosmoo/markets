# Why the paradex package exists

This note records why this repository maintains its own Paradex driver alongside the official tools in the tradeparadex GitHub organization. It reflects upstream snapshots checked on 2026-12-19: paradex-cli v0.2.1 and mcp-paradex-py v0.4.2.

## Short answer

Neither official tool covers a safe, scripted, key-free-deposit trading workflow under this repository's rules.

- The official paradex-cli handles smart-contract account administration, Layer 2 (L2) fund moves, and subkey API management. It has no market data commands, no order placement commands, and no Ethereum (Layer 1, L1) deposit tooling.
- The official mcp-paradex-py wraps the REST API as a Model Context Protocol (MCP) server for AI assistants. It defaults to production, expects plaintext keys or tokens in environment variables or dotenv files, omits atomic order modification, and caps Python below 3.14.

Our paradex package fills that gap. It provides one testable, Python 3.14 command-line client with OS keyring storage, mainnet write guards, guarded limit-order execution, option-chain filtering, and key-free L1 deposit planning.

## Naming choice

The official CLI owns the distribution name and executable name paradex-cli. This repository renamed its package from paradex_cli to paradex to remove the clash and drop the redundant suffix. The name paradex is free on PyPI and in tradeparadex, and the official SDK imports as paradex_py.

Runtime state stayed unchanged during the rename. Credentials remain under the markets.paradex OS keyring service, the public file at ~/.config/paradex/credentials.json, and PARADEX_* environment variables.

## Capability comparison

| Area | Local paradex | Official paradex-cli | Official mcp-paradex-py |
| --- | --- | --- | --- |
| Primary role | Market data, limit orders, subkeys, L1 deposits | Contract admin, L2 fund moves, subkey CRUD | AI assistant bridge over MCP |
| Python range | 3.14 and later | 3.10 to 3.12 | 3.10 to 3.13 |
| Release status | Functional (in-repo) | Published on PyPI | Alpha (0.4.2) |
| Secret storage | OS keyring, public JSON only | Env vars or dotenv file | Env vars, dotenv, or external signer |
| Default env | mainnet or testnet (Make defaults testnet) | testnet (uses prod name) | prod |
| Write guard | Explicit flag required on mainnet | None | None (tool annotation only) |
| Auth modes | interactive or pro with flag toggle | Standard | Hardcoded interactive |
| Market data | Markets, summary, BBO, orderbook, klines | None | Markets, BBO, book, klines, trades, funding |
| Options | Client-side DTE, strike, expiry, type filter | None | Raw market list with JMESPath |
| Orders | Limit-only, notional floor, modify, cancel | None | Limit, market, stop; no modify |
| Pre-trade checks | Tick, size, BBO spread, free collateral | None | SDK margin delta, fee, slippage |
| Subkeys | Full lifecycle, rename, keyring, scrub main | API CRUD, EVM SIWE support | Local keygen (plaintext JSON) and audit |
| L1 deposits | Plan, check, signing page, status, watch | None | None |
| L2 fund moves | None | Deposit to Paraclear, withdraw, transfer | None |
| Contract admin | None | Guardians, signer, escape, invoke signing | None |
| Extra surfaces | Make wrappers, quickjs page tests | Vault sub-operator signing | Vaults, block trades, HTTP OAuth, OTel |

Terms used above: BBO means best bid and offer. DTE means days to expiry. JMESPath is a JSON query language. SIWE means Sign-In with Ethereum (EIP-191). OTel means OpenTelemetry. Paraclear is Paradex's L2 clearing contract.

## Improvements our driver provides

These capabilities are either missing from both upstream repos or do not meet this repository's standards.

- Key-free L1 deposit toolchain: builds unsigned approve and deposit transactions, probes bridge health, serves a local browser-wallet signing page, checks L1 confirmations and message nonces, and watches L2 credit. Routes deposits through Paraclear depositWithMessage and handles pruned receipts explicitly.
- OS keyring credentials: stores L2 private keys in the OS keyring with zero plaintext keys on disk. Fails loudly when no keyring is available. Includes version migration, local active-key switching, and main-signer scrubbing.
- Mainnet safety guardrails: rejects the legacy prod name in favor of mainnet, defaults Make wrappers to testnet, and blocks all nine write commands on mainnet unless the user passes the explicit allow-mainnet flag.
- Guarded limit-order lifecycle: enforces limit-only orders, floors USD notional budgets to contract increments, snaps mark prices to ticks, warns on POST_ONLY crossings, and warns when signing with a main key.
- Atomic order modify: fetches an open order, inherits omitted fields, previews changes with dry-run, and signs a SNIP-12 ModifyOrder payload.
- Interactive and pro switching: toggles token usage and routes BBO, orderbook, and order preview quotes to interactive or standard endpoints explicitly.
- Purpose-built options CLI: filters 11,000+ option contracts by underlying, type, expiry, DTE, and strike range without writing query expressions.
- Subkey rename: supported in our CLI and absent from the official paradex-cli.
- Verification discipline: runs on Python 3.14, tests signing-page JavaScript under quickjs, verifies real SDK HTTP transport offline, and exercises degraded paths explicitly.

## Gaps and weaknesses in upstream tools

The official tools carry several trade-offs that make them poor replacements for our core driver.

- Plaintext secret handling: paradex-cli reads private keys from environment variables or dotenv files. mcp-paradex-py does the same unless fronted by an external signer proxy, and its subkey generator writes plaintext JSON to ~/.mcp-paradex/keys/.
- Unsafe defaults for scripted execution: mcp-paradex-py defaults to prod and allows market and stop orders without a mainnet confirmation flag.
- Silent margin fallback: in trade previews, mcp-paradex-py falls back from portfolio margin to cross margin with a note, and returns zeroed margins for unsupported asset kinds such as spot.
- Runtime mismatch: both upstream packages cap Python below 3.14, so neither installs into this repository's shared virtual environment. They must run isolated via uvx.
- Protocol overhead: unlike TradingView (which requires an MCP wrapper because it lacks a public REST API), Paradex exposes a direct REST API and SDK. Putting MCP in front of deterministic CLI and Make workflows adds startup cost, schema overhead, and weaker scriptability.
- Incomplete coverage of our workflows: neither tool provides L1 deposit planning, atomic order modification, or pro quote-endpoint switching.

## Our gaps and how we work with upstream

We do not intend to rebuild rarely used contract administration tools. We treat both official repos as complementary uvx utilities.

- Official paradex-cli (via uvx): use for Cairo 0 and Cairo 1 Argent smart-contract admin (guardians, backup guardians, signer changes, escape flows, multisig invoke signing), EVM SIWE subkey flows, and vault sub-operator message signing.
- Official mcp-paradex-py (via uvx): use for interactive AI exploration, vault analytics, block trades, and official SDK margin previews. Avoid passing main keys or plaintext dotenv secrets; prefer read-only mode or short-lived tokens injected from the OS keyring.
- Official paradex-skills: optional agent skill templates layered on top of mcp-paradex-py for research workflows.

Remaining product gaps in our paradex package are tracked in GitHub issues.

## Roadmap

Open backlog items are tracked as GitHub issues against this repository rather than duplicated here. Because issue labeling conventions are still settling, browse the open issues for paradex directly:

- Margin and fee preview in order plan: [issue #75](https://github.com/foosmoo/markets/issues/75)
- Public historical funding rates command: [issue #76](https://github.com/foosmoo/markets/issues/76)
- Public recent trades command: [issue #77](https://github.com/foosmoo/markets/issues/77)
- Read-only API token and JWT audit alongside subkeys: [issue #78](https://github.com/foosmoo/markets/issues/78)
- Evaluation of L2 fund moves (withdraw and transfer): [issue #79](https://github.com/foosmoo/markets/issues/79)

Future updates should re-check upstream versions before assuming any gap remains open.
