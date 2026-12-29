# Key management and security

This guide explains what keys this paradex module (the CLI in src/paradex/) uses, where they live, what the OS keyring protects, and how to limit blast radius with trade-only subkeys. Throughout this document, "this CLI" refers to the local tool in this repository, and "Paradex" refers to the exchange and web app at app.paradex.trade.

## Key types

Three distinct keys matter when using Paradex. This CLI never holds the first one.

| Key | Role | Stored by this CLI |
| --- | --- | --- |
| Ethereum (Layer 1, L1) wallet | Signs L1 deposits via browser wallet; owns wallet-derived account | Never |
| Main Layer 2 (L2) signer | Full control: trades, withdrawals, transfers, and key management | OS keyring (optional after subkey setup) |
| Trade-only subkey | Places, modifies, and cancels orders; cannot withdraw or manage keys | OS keyring |

The Paradex exchange enforces subkey permissions server-side (can_withdraw is false).

If you onboarded with an Ethereum wallet, you can reveal the main L2 signer again from the Wallet menu on app.paradex.trade while connected to that wallet. If you use a standalone StarkNet key created outside a wallet, keep an offline backup before deleting it locally.

## Where data is stored

Public metadata and private keys are stored separately:

- Public metadata: $XDG_CONFIG_HOME/paradex/credentials.json (~/.config/paradex/credentials.json by default), written atomically with file mode 0600. It stores the L2 address, one optional default L1 address per environment, and subkey metadata. It holds zero private keys.
- Private keys: OS keyring under service markets.paradex. On Linux, Python's keyring library uses Secret Service (GNOME Keyring or KWallet). On macOS, it uses Keychain.
- Keyring username format: environment:l2_address for a main signer, and environment:subkey:public_key for a subkey (both addresses canonicalized to lowercase hex).

When no OS keyring backend is available or unlocked, authenticated commands fail loudly instead of falling back to plaintext files.

## What the OS keyring protects

Understanding the real security boundary helps avoid false confidence.

- At rest: protects keys from disk theft, dotfile commits, backups, accidental grep scans, and editor indexing.
- Across OS users: other non-root users on a shared machine cannot access your DBus session socket or decrypt your keyring file.
- Locked state: protects keys before login or after the keyring locks.

What the OS keyring does not protect:

- Same user in an unlocked Linux session: Secret Service does not enforce per-app access lists like macOS Keychain does. Any process running as your user inside that DBus session can read the unlocked keyring over DBus, even if libsecret-tools is not installed.
- Root access: root bypasses OS user isolation.

Because a compromised process running as your user can read an unlocked keyring, limiting what the stored key can do matters most.

## Limiting blast radius

Three layered controls reduce the damage if a key leaks or a local process is compromised.

### 1. Trade-only subkey

Create a subkey so daily trading commands use ParadexSubkey instead of the main signer:

```bash
.venv/bin/paradex --env testnet auth subkey create --name cli
```

A leaked subkey cannot withdraw to L1, transfer to another L2 account, or register and revoke keys. By default, this command activates the new subkey and deletes the main signer from the OS keyring. On mainnet, add `--allow-mainnet`.

### 2. Preserving or scrubbing the main signer

Creating a subkey requires the main signer once to register the new public key with Paradex. By default, `auth subkey create` deletes the main signer from the OS keyring immediately after registration and activation. Pass `--preserve-signer` when you need to keep it (for example, registering multiple subkeys or running the testnet runbook):

```bash
.venv/bin/paradex --env mainnet auth subkey create --name cli --preserve-signer --allow-mainnet
```

To remove the main signer later without creating a new subkey, run `auth clear signer` (it refuses unless an active subkey is in the OS keyring, or pass `--force`):

```bash
.venv/bin/paradex --env mainnet auth clear signer
```

Wallet-derived main signers can be re-imported from the Paradex Wallet menu with `auth set`. Standalone Starknet keys require an offline backup before scrubbing.

When you need to run a guarded L2 fund move (`withdraw`, `transfer`, or `paraclear-deposit`) after scrubbing the main signer, follow this three-step loop:

1. Run `.venv/bin/paradex --env mainnet auth set --address 0x<YOUR_L2_ADDRESS> --check` to re-import and verify the main signer in the OS keyring. Re-importing for the same L2 address preserves an existing valid active subkey for daily trading.
2. Run the fund move (`plan` first, then `submit --allow-mainnet` on mainnet).
3. Run `.venv/bin/paradex --env mainnet auth clear signer` immediately afterward. Because the active subkey stayed preserved, `auth clear signer` succeeds directly without running `auth subkey use`.

Without scrubbing, the withdrawal-capable main signer stays in the same unlocked keyring as the subkey. A compromised local process can simply read the main signer instead.

### 3. IP CIDR allowlist

Pin a subkey to known IP address ranges (for example, a static home IP or server /32):

```bash
.venv/bin/paradex --env mainnet auth subkey cidrs 0x<SUBKEY_PUBLIC_KEY> --cidr 203.0.113.10/32 --allow-mainnet
```

If the subkey leaks to a log file or repository, Paradex rejects signed requests from outside the allowed ranges.

Caveat: Paradex rejects subkey CIDR allowlists with HTTP 403 unless account-level IP restrictions are enabled on the account. Dynamic home IPs also require updating the allowlist using the main signer.

### Summary by failure scenario

| Scenario | Main signer on host | Subkey and scrub | Add IP allowlist |
| --- | --- | --- | --- |
| Secret leaks off-host | Full drain and takeover | Remote trading only | Blocked outside allowed IPs |
| Compromised local process | Full drain and takeover | Local trading only | Trading from this IP only |
| Revoke access | Rotate signer on-chain | Revoke that subkey | Revoke that subkey |

## Residual risk

These controls do not stop a compromised process on an allowed IP from losing money by trading poorly (bad prices, high leverage, spread, or fees). Cap that risk by keeping only the collateral you are willing to risk in the trading account, or by isolating funds in a sub-account.

## Inspecting your keyring safely

Avoid printing raw private keys to terminal scrollback, logs, or shell history.

Check active key type and whether the main signer is stored (prints masked keys only):

```bash
.venv/bin/paradex --env testnet auth status
.venv/bin/paradex --env mainnet auth status
```

Audit all remote credentials registered on your Paradex account (both Starknet subkeys and REST API tokens or long-lived JWTs, printing metadata, expiry, status, and IP allowlists without raw secrets):

```bash
.venv/bin/paradex --env testnet auth keys
.venv/bin/paradex --env mainnet auth keys --with-revoked
```

Inspect entries with OS tools when needed:

- Linux (Secret Service): install libsecret-tools and run `secret-tool search --all service markets.paradex` (warning: older versions print the secret field too). Use `secret-tool clear service markets.paradex username "testnet:0x<YOUR_L2_ADDRESS>"` to delete one entry. The seahorse GUI provides visual inspection.
- macOS (Keychain): run `security find-generic-password -s markets.paradex` for metadata without printing the secret. Add `-w` only when intentionally reading a value.
- Cross-platform: run `.venv/bin/python -c "import keyring; print(keyring.get_keyring())"` to verify which backend is active.

## Related docs and issues

- Package overview: [src/paradex/README.md](../../src/paradex/README.md)
- Testnet runbook: [docs/runbooks/paradex-e2e.md](../runbooks/paradex-e2e.md)
- Scrub-by-default backlog item: [issue #82](https://github.com/foosmoo/markets/issues/82)
- CLI invocation ergonomics review: [issue #81](https://github.com/foosmoo/markets/issues/81)
