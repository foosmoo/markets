# Spec: Manage Paradex Trading Subkeys from the CLI

- **Slug:** paradex-cli-subkeys
- **Project:** paradex-cli (PR 2b of 2 for Track 2; builds on PR #56 OS keyring store)
- **Date:** 2026-12-13
- **Status:** done

## Request

`paradex-cli` stores Layer 2 (L2) private keys in the **OS keyring** (the operating system's encrypted credential service under `markets.paradex`) at credential format version 3, but users still lack CLI commands to register, inspect, restrict, activate, or revoke **subkeys** (trade-only Starknet L2 keys that can manage orders and read account state without withdrawal or transfer rights). Add `paradex-cli auth subkey` lifecycle commands (`list`, `show`, `create`, `rename`, `cidrs`, `revoke`, and local `use`), support storing external subkeys via `auth set --subkey`, instantiate `ParadexSubkey` (`AuthLevel.TRADING`, `can_withdraw == False`) whenever a subkey is active, and verify the live registration and revocation lifecycle on Paradex testnet under `MARKETS_E2E=1`.

## Scope

**In scope**

- `src/paradex_cli/credentials.py`:
  - Extend `Credential` with optional `is_subkey: bool = False` and `subkey_public_key: str | None = None` (canonical lowercase `0x` hex without leading zeros; setting `subkey_public_key` implies `is_subkey = True`). Default **main signer** (the account's root Starknet Layer 2 key with full permissions) `Credential(l2_address, l2_private_key)` behavior and JSON shape (`{"l2_address": ...}`) remain unchanged.
  - Add `canonical_hex(value, field)` and `keyring_subkey_account(env, public_key)` returning `f"{normalise_env(env)}:subkey:{canonical_pubkey}"`.
  - Keep `credentials.json` at `version: 3` (`0600`) with backward-compatible optional fields `"subkey_public_key"` (active subkey public key) and `"subkeys"` (sorted list of locally stored subkey public keys, omitted when empty). Reject any plaintext `"subkey_private_key"` or `"private_key"` field on disk.
  - Add `save_subkey_credential` (writes secret to OS keyring, verifies readback, updates `"subkeys"` and optional `"subkey_public_key"`, and optionally scrubs the main key from the OS keyring when `scrub_main=True` and `activate=True`), `load_main_credential` (loads `{env}:{l2_address}` for admin subkey mutations and raises `CredentialError` when absent), `use_subkey` (switches active key between a keyring-stored subkey and `--main` after verifying keyring presence), `remove_subkey_credential` (purges a revoked subkey from keyring and metadata), and `credential_store_status`.
  - Update `clear_credential` and `clear_all` to delete all `{env}:subkey:{pubkey}` secrets alongside `{env}:{l2_address}` so no orphaned secrets remain.
- `src/paradex_cli/client.py`:
  - Update `_JsonGuardClient.request` to permit an empty `HTTP 201` response body (`response.status_code == 201 and not response.content`, matching Paradex's live OpenAPI contract for `POST /v1/account/keys/subkeys` on both testnet and prod) alongside `204` and `205`, while still raising `ApiResponseError` on non-JSON `201` bodies and empty `200` bodies.
  - Update `make_authenticated_client` to construct `ParadexSubkey` (`AuthLevel.TRADING`, `can_withdraw == False`) when `credential.is_subkey` is `True`, and `ParadexL2` otherwise.
  - Update `key_kind` to return `"subkey"` immediately when `credential.is_subkey` or `isinstance(client, ParadexSubkey)` is `True`.
- `src/paradex_cli/subkeys.py`:
  - Pure validation and Starknet signing helpers: `MAX_ALLOWED_CIDRS = 50`, `DEFAULT_SIGNATURE_TTL_SECONDS = 300`, `validate_cidrs` (validates IPv4/IPv6 **CIDR** ranges, which are Classless Inter-Domain Routing IP address blocks used for an IP allowlist, via `ipaddress.ip_network(..., strict=False)`), `generate_subkey_pair` (`KeyPair.generate()`), `derive_public_key` (`private_to_stark_key`), `sign_subkey_registration` (Starknet signature `[hex(r), hex(s)]` over `compute_hash_on_elements([account, public_key, timestamp, expiry])`), and `build_create_subkey_payload`.
- `src/paradex_cli/cmd_subkeys.py`, `src/paradex_cli/cmd_auth.py`, and `src/paradex_cli/cli.py`:
  - Put `register_subkey_parsers` and `cmd_auth_subkey_*` handlers in `cmd_subkeys.py` (keeping `cli.py` well under the `800`-line facade limit enforced by `test_cli_split.py`, and re-exporting handlers on `cmd_auth` and `cli`):
    - `auth subkey list [--with-revoked]` (`GET /v1/account/keys/subkeys`, passing `{"with_revoked": "true"}` when requested)
    - `auth subkey show PUBLIC_KEY` (`GET /v1/account/keys/subkeys/{public_key}`)
    - `auth subkey create --name NAME [--cidr CIDR ...] [--use] [--scrub-main] [--allow-mainnet]` (`POST /v1/account/keys/subkeys`)
    - `auth subkey rename PUBLIC_KEY --name NAME [--allow-mainnet]` (`PUT /v1/account/keys/subkeys/{public_key}`)
    - `auth subkey cidrs PUBLIC_KEY (--cidr CIDR ... | --clear) [--allow-mainnet]` (`PUT /v1/account/keys/subkeys/{public_key}/allowed-cidrs`)
    - `auth subkey revoke PUBLIC_KEY [--allow-mainnet]` (`DELETE /v1/account/keys/subkeys/{public_key}` plus local keyring cleanup)
    - `auth subkey use (--public-key PUBLIC_KEY | --main)` (local active-key switch, no network write)
  - Add `--subkey` to `auth set` so an externally created subkey can be stored under `{env}:subkey:{derived_pubkey}` and activated without overwriting a stored main key.
  - Enrich `auth status` with `key_type`, `subkey_public_key`, `main_key_stored`, and `stored_subkeys` in human and `--json` outputs while keeping all existing JSON fields intact.
- Tests and Documentation:
  - Offline unit, CLI, SDK `httpx.MockTransport`, and degraded-path tests in `tests/paradex_cli/test_paradex_subkeys.py`, `tests/paradex_cli/test_paradex_client.py`, `tests/paradex_cli/test_cli_split.py`, and `tests/paradex_cli/fakes.py`.
  - Opt-in live testnet end-to-end (E2E) test (`@LIVE`, `MARKETS_E2E=1`) in `tests/paradex_cli/test_paradex_e2e.py` exercising `create`, `list`, `show`, `ParadexSubkey` handshake, and `revoke` without mutating the user's real `~/.config/paradex/credentials.json`.
  - Quasi-STE updates to `README.md` and `docs/runbooks/paradex-e2e.md`.

**Out of scope / non-goals**

- Two-step `state="pending"` and `activate` encrypted-ephemeral device handoff.
- EVM (`secp256k1` and SIWE `evm_signature`) main-account subkey registration (the CLI holds no Ethereum private keys).
- Block-trade signing delegation (`/block-trade-signing`) and `SessionAccounts` session grants.
- Bumping `credentials.json` to format version 4 (version 3 handles optional subkey metadata natively).

## Open questions

| Question | Resolution |
| --- | --- |
| How should generated subkey private keys and active-key switching be stored locally? | Store subkey private keys in OS keyring (`{env}:subkey:{pubkey}`, never printed), track optional `subkey_public_key` (and `subkeys`) in version 3 `credentials.json` on `--use`, and support `--scrub-main` to wipe the main key from the keyring when desired. |
| Which subcommands should `paradex-cli auth subkey` expose in PR 2b? | `list`, `show`, `create`, `rename`, `cidrs`, `revoke`, and local `use`. |
| How should `client.py` select between `ParadexSubkey` and `ParadexL2`? | Instantiate `ParadexSubkey` (`AuthLevel.TRADING`, `can_withdraw == False`) whenever a subkey is active or stored via `auth set --subkey`, and require the main Starknet key for server-side subkey mutations. |
| How should mainnet write gating and live testnet E2E verification work for subkeys? | Require `--allow-mainnet` on `auth subkey create`, `rename`, `cidrs`, and `revoke` (not on `list`, `show`, or local `use`), and add an opt-in `MARKETS_E2E=1` testnet subkey lifecycle test. |

## Acceptance criteria

Prefixes: `cred-*` keyring subkey storage and switching, `client-*` SDK client selection and HTTP guard, `sk-*` CIDR validation and registration signing, `cli-*` subkey CLI commands, `guard-*` mainnet write guard, `deg-*` degraded paths, `e2e-*` live testnet lifecycle, `doc-*` documentation and facade limits, `suite-*` full suite and security checks.

Source tags: `B1`-`B8` = TDD baseline, `PRJ-*` = project-mandatory (`AGENTS.md`), `X` = elicited from the user.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| cred-1 | Given a stored version 3 environment, when `save_subkey_credential` runs with `activate=True` (and optional `--scrub-main`), then the subkey private key is stored in the OS keyring at `f"{env}:subkey:{canonical_pubkey}"` with readback verified, `credentials.json` stays at `version: 3` (`0600`) with `subkey_public_key` and `subkeys` metadata and no plaintext material written to disk; enabling `--scrub-main` deletes `f"{env}:{canonical_l2_address}"`, and requesting `--scrub-main` without `--use` raises `CredentialError`. | B1, B6, PRJ-secrets, X | `test_save_and_activate_subkey_in_keyring_and_scrub_main` | pass |
| cred-2 | Given a version 3 store with main and subkey entries in the OS keyring, when `use_subkey` switches between `--public-key` and `--main` (or `auth set --subkey` imports an external subkey), then `load_credential` returns `Credential(..., is_subkey=True/False)` accordingly without overwriting an existing main key, and switching to a missing keyring secret raises `CredentialError`. | B3, B4, X | `test_use_subkey_and_auth_set_subkey_preserve_main_key` | pass |
| cred-3 | Given an environment with stored main and subkey secrets, when `remove_subkey_credential`, `clear_credential`, or `clear_all` runs, then all targeted `{env}:subkey:{pubkey}` and `{env}:{l2_address}` secrets are deleted from the OS keyring so no orphaned secrets remain. | B3, B4, PRJ-secrets | `test_revoke_and_clear_delete_all_subkey_keyring_entries` | pass |
| cred-4 | Given an active subkey in `credentials.json`, when `load_main_credential` runs, then it returns the main `Credential` if `{env}:{l2_address}` is still in the OS keyring, and raises `CredentialError` naming the main-key requirement if `{env}:{l2_address}` was scrubbed or never stored. | B3, PRJ-degraded, X | `test_load_main_credential_works_when_present_and_fails_when_scrubbed` | pass |
| client-1 | Given `Credential(..., is_subkey=True)` versus `Credential(..., is_subkey=False)`, when `make_authenticated_client` and `key_kind` run, then `is_subkey=True` builds `ParadexSubkey` (`auth_level == AuthLevel.TRADING`, `can_withdraw is False`) and `key_kind == "subkey"` (suppressing `MAIN_KEY_WARNING` on order previews), while `is_subkey=False` builds `ParadexL2` (`auth_level == AuthLevel.FULL`, `can_withdraw is True`). | B1, B6, X | `test_make_authenticated_client_selects_paradex_subkey`, `test_active_subkey_suppresses_main_key_warning_on_order_plan` | pass |
| client-2 | Given an HTTP `201` response with an empty body (`b""`, as returned by `POST /v1/account/keys/subkeys` on testnet and prod), when `_JsonGuardClient` processes it, then it passes through cleanly alongside `204`/`205`, whereas a non-JSON `201` body (`<html>...`) or an empty `200` body raises `ApiResponseError`. | B3, PRJ-degraded, PRJ-env | `test_http_client_allows_empty_201_but_rejects_non_json_201_and_empty_200` | pass |
| sk-1 | Given CIDR inputs to `validate_cidrs`, when valid IPv4/IPv6 prefixes or host IPs are passed (including comma-separated lists), then they are canonicalised and deduplicated; when a malformed CIDR or more than `50` entries are passed, `ValueError` is raised before any network call. | B1, B3, B6 | `test_validate_cidrs_canonicalises_and_rejects_invalid_or_over_limit` | pass |
| sk-2 | Given an account address, generated subkey public key, main private key, and optional CIDRs, when `build_create_subkey_payload` runs, then it produces `state == "active"`, `signature_timestamp`, `signature_expiry`, optional `allowed_cidrs`, and a `[hex(r), hex(s)]` Starknet signature that verifies against `compute_hash_on_elements([account, public_key, timestamp, expiry])` and the main public key. | B1, B4 | `test_create_subkey_payload_carries_verifiable_pedersen_signature` | pass |
| cli-1 | Given `auth subkey list [--with-revoked]` and `auth subkey show PUBLIC_KEY`, when run through the CLI against `FakeParadex` (`httpx.MockTransport`), then `list` sends `GET /v1/account/keys/subkeys` (with `with_revoked=true` only when requested), `show` sends `GET /v1/account/keys/subkeys/{public_key}`, and both emit human and `--json` output marking any locally active subkey. | B1, B6, B7, X | `test_cli_subkey_list_and_show_over_sdk_transport` | pass |
| cli-2 | Given `auth subkey create --name NAME [--cidr ...] [--use] [--scrub-main]`, when run through the CLI, then it registers the generated public key via `POST /v1/account/keys/subkeys` using the main key, saves the generated private key in the OS keyring, updates `auth status` when `--use` is passed, wipes the main key when `--scrub-main` is passed, and never emits raw private-key hex in stdout, stderr, or `--json`. | B1, B6, B7, PRJ-secrets, X | `test_cli_subkey_create_registers_stores_in_keyring_and_hides_secret` | pass |
| cli-3 | Given `auth subkey rename`, `auth subkey cidrs (--cidr ... | --clear)`, `auth subkey revoke`, and `auth subkey use (--public-key ... | --main)`, when run through the CLI, then `rename` sends `PUT .../subkeys/{pk}`, `cidrs` sends `PUT .../subkeys/{pk}/allowed-cidrs` (refusing when neither `--cidr` nor `--clear` is given), `revoke` sends `DELETE .../subkeys/{pk}` and cleans local keyring/metadata, and `use` switches the local active key without network calls. | B1, B3, B6, B7, X | `test_cli_subkey_rename_cidrs_revoke_and_use` | pass |
| guard-1 | Given `--env mainnet` without `--allow-mainnet`, when `auth subkey create`, `rename`, `cidrs`, or `revoke` runs, then it fails with exit code `1` naming `--allow-mainnet` before reading credentials or touching the network; when `--allow-mainnet` is passed (or on `--env testnet`, or for `list`, `show`, and `use` on `mainnet`), the guard does not block. | B3, PRJ-env, X | `test_subkey_write_commands_enforce_mainnet_guard` | pass |
| deg-1 | Given a failed `POST /v1/account/keys/subkeys` (such as HTTP `403` when IP restrictions are disabled, `401`, or a timeout) or an unavailable OS keyring backend, when `auth subkey` commands run, then they exit `1` with a clear error message and leave existing active credentials and the main keyring entry intact. | B3, PRJ-degraded | `test_subkey_create_api_or_keyring_failure_preserves_existing_credentials` | pass |
| e2e-1 | Given `MARKETS_E2E=1` and a stored testnet main credential, when `test_subkey_lifecycle_on_testnet` runs, then it creates an ephemeral subkey on live Paradex testnet, confirms it via `fetch_subkeys` and `fetch_subkey`, authenticates a real `ParadexSubkey` client (`can_withdraw is False`) to fetch account summary, and revokes the ephemeral subkey in `finally:` without altering `~/.config/paradex/credentials.json`. | PRJ-e2e, PRJ-env, X | `test_subkey_lifecycle_on_testnet` (`tests/paradex_cli/test_paradex_e2e.py`) | pass |
| doc-1 | Given `README.md`, `docs/runbooks/paradex-e2e.md`, `docs/specs/paradex-cli-subkeys.md`, and `src/paradex_cli/cli.py`, when inspected, then they document `auth subkey` commands and updated write-guarded commands in quasi-STE with zero em-dashes (`\u2014`), preserve all `test_readme_*` tokens, and keep `cli.py` under `800` lines. | B6, X | `test_subkey_docs_and_spec_follow_contract`, `test_cli_is_a_thin_facade_over_command_modules` | pass |
| suite-1 | Given all changes, when `make test`, `make -C src/paradex_cli coverage`, `.venv/bin/pre-commit run --all-files`, and `.venv/bin/bandit -c pyproject.toml -r src -ll` run, then all suites pass and `paradex_cli` coverage stays ~94%+. | B5, B8, PRJ-exec | `make test`, `make -C src/paradex_cli coverage`, `pre-commit`, `bandit` | pass |

**Recorded as not applicable**

- *Performance*: Each subkey command performs one REST round-trip and local Stark curve signature per CLI invocation.
- *Data correctness*: Subkey operations manage keys and CIDR allowlists with no financial rounding or market pricing math.

## Test plan

- New tests: `tests/paradex_cli/test_paradex_subkeys.py` covering `cred-1..4`, `sk-1..2`, `cli-1..3`, `guard-1`, `deg-1`, and `doc-1`.
- Extended tests: `tests/paradex_cli/test_paradex_client.py` (`client-1..2`), `tests/paradex_cli/test_cli_split.py` (new extracted `cmd_subkeys` / `subkeys` modules and facade exports), and `tests/paradex_cli/fakes.py` (`FakeParadex` / `FakeServer` subkey routes).
- Manual/network-gated: `tests/paradex_cli/test_paradex_e2e.py::test_subkey_lifecycle_on_testnet` (`@LIVE`, `MARKETS_E2E=1`) plus `.venv/bin/pre-commit run --all-files`, `make test`, `make -C src/paradex_cli coverage`, and `.venv/bin/bandit -c pyproject.toml -r src -ll`.

## Risks and deferred work

- **Account IP restrictions flag:** Paradex returns `HTTP 403` when `--cidr` or `auth subkey cidrs` is called on an account where Paradex has not enabled IP restrictions. Offline degraded tests cover that rejection without mutating local credentials.
- **Scrubbing the main key (`--scrub-main`):** Removing `{env}:{l2_address}` from the OS keyring prevents withdrawing or registering further subkeys from this host until the user re-imports the main key via `auth set` or uses the Paradex web application.
- **Deferred subkey features:** Encrypted pending device handoff (`state="pending"` / `activate`), EVM SIWE subkey registration, block-trade signing delegation, and `SessionAccounts` stay out of scope for PR 2b.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| cred-1..4 | `.venv/bin/pytest tests/paradex_cli/test_paradex_subkeys.py tests/paradex_cli/test_paradex_credentials.py -v` (54 passed) | pass |
| client-1..2 | `.venv/bin/pytest tests/paradex_cli/test_paradex_client.py tests/paradex_cli/test_paradex_subkeys.py -v` (11 client + 13 subkey passed) | pass |
| sk-1..2 | `.venv/bin/pytest tests/paradex_cli/test_paradex_subkeys.py -v` (`test_validate_cidrs_*`, `test_create_subkey_payload_*`) | pass |
| cli-1..3 | `.venv/bin/pytest tests/paradex_cli/test_paradex_subkeys.py tests/paradex_cli/test_cli_split.py -v` (17 passed) | pass |
| guard-1 | `.venv/bin/pytest tests/paradex_cli/test_paradex_subkeys.py -k guard -v` (`test_subkey_write_commands_enforce_mainnet_guard`) | pass |
| deg-1 | `.venv/bin/pytest tests/paradex_cli/test_paradex_subkeys.py -k preserves_existing -v` (403 IP restrictions and unavailable keyring) | pass |
| e2e-1 | `MARKETS_E2E=1 .venv/bin/pytest tests/paradex_cli/test_paradex_e2e.py -v` (2 passed in 6.29s on live Paradex testnet) | pass |
| doc-1 | `.venv/bin/pytest tests/paradex_cli/test_paradex_subkeys.py tests/paradex_cli/test_cli_split.py -v` (`test_subkey_docs_and_spec_follow_contract`, `cli.py` at 789 lines) | pass |
| suite-1 | `make -C src/paradex_cli coverage` (341 passed, 7 skipped, 94% coverage across 2800 stmts), `make test` (all 5 suites exited 0: 341+90+13+29+57 passed, 7+1+1+1+1 opt-in skipped), `.venv/bin/pre-commit run --all-files` (8 hooks passed), `.venv/bin/bandit -c pyproject.toml -r src -ll` (0 medium/high findings) | pass |

## Build log

- Phase 1-2: Verified live testnet and production Paradex Swagger OpenAPI schemas for `/account/keys/subkeys*`, resolved all 4 design questions with the user, cut `feat/paradex-cli-subkeys` from updated `develop`, and wrote this specification awaiting Phase 2 gate approval.
- Phase 3-4: Implemented OS keyring subkey storage and switching in `src/paradex_cli/credentials.py`, `ParadexSubkey` selection and empty-201 HTTP guard in `src/paradex_cli/client.py`, CIDR validation and Starknet Pedersen signature construction in `src/paradex_cli/subkeys.py`, and `auth subkey` commands (`list`, `show`, `create`, `rename`, `cidrs`, `revoke`, `use`) in `src/paradex_cli/cmd_subkeys.py`, `src/paradex_cli/cmd_auth.py`, and `src/paradex_cli/cli.py`. Updated `README.md` and `docs/runbooks/paradex-e2e.md` in quasi-STE.
- Phase 5: Verified `test_subkey_lifecycle_on_testnet` live against Paradex testnet (`MARKETS_E2E=1`, 2 passed in 6.29s), passed `ruff`, `pre-commit`, `bandit`, `make -C src/paradex_cli coverage` (94%), and `make test` across all 5 packages.
