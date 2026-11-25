# Spec: Test coverage gaps in paradex-cli

- **Slug:** test-coverage-gaps
- **Project:** paradex-cli
- **Date:** 2026-11-25
- **Status:** done

## Request

Raise meaningful test coverage in `paradex-cli` by adding tests for behavior that
is currently uncovered, prioritizing code that guards real risk (calldata
encoding, credential handling, the signing-page server) over raw line counts,
without changing production behavior except where a test exposes a genuine bug.

This is characterization coverage of existing code, not new behavior. Most new
tests assert current behavior and pass immediately; each is written so that it
fails if the covered behavior is removed or wrong. The skill's test-first
baseline is satisfied in spirit: no production code changes here, and any real
bug a test exposes pauses the build.

## Scope

**In scope**

- `paradex_client.py`, `paradex_l1.py`, `paradex_credentials.py`,
  `paradex_page.py`: the uncovered behavior in each.
- New tests in `test_paradex_client.py`; additions to the existing test modules.
- `# pragma: no cover` only for defensive branches that cannot be forced cheaply,
  each with a one-line justification.
- A `~95%` line-coverage guard for the four touched modules, as a proxy only.

**Out of scope / non-goals**

- `paradex_cli.py`'s uncovered error branches (largest count, lowest risk).
- `paradex_bridge.py`, `paradex_deposit.py`, `paradex_options.py` long tails.
- New features, CLI surface or output-format changes, unrelated refactors.
- Live-network tests; everything is reachable with fakes or a localhost server.
- Chasing 100% coverage.

## Open questions

| Question | Resolution |
| --- | --- |
| Which modules? | Risk-first non-CLI: client, l1, credentials, page. |
| Done bar? | Behavioral tests + ~95% guard on touched modules; no 100% chase. |
| Defensive branches? | Force with monkeypatch where cheap; pragma the rest with justification. |
| Bug found by a test? | Pause and surface; user decides fix-now vs file. |
| Spec and commit? | This file, committed with the tests. |

## How to read this spec

**Criterion IDs** are prefixed by the module they cover:

| Prefix | Module |
| --- | --- |
| `client-*` | `paradex_client.py` |
| `l1-*` | `paradex_l1.py` |
| `cred-*` | `paradex_credentials.py` |
| `page-*` | `paradex_page.py` |
| `suite-*` | whole-suite / definition-of-done check |

**Source tags** say where a criterion comes from:

| Tag | Meaning |
| --- | --- |
| `B1`-`B8` | TDD baseline from the skill: B1 test-first, B2 standard location/command, B3 edge/error breadth, B4 behavior not implementation, B5 no collateral damage, B6 public surface pinned, B7 realistic inputs, B8 refactor-safe. |
| `PRJ-degraded`, `PRJ-exec` | Project-mandatory, from `AGENTS.md`: failure/DEGRADED paths tested; real logic executed, not string-asserted. |
| `X` | Elicited from the user. |

## Acceptance criteria

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| client-1 | Given a timeout, when `_http_client` builds a client, then it has that timeout and `follow_redirects=True`. | B1,B6 | `test_http_client_configures_timeout_and_redirects` | pass |
| client-2 | Given an environment, when `make_public_client` is called, then a public client is built for that env. | B6 | `test_make_public_client_builds_for_the_environment` | pass |
| client-3 | Given a credential, when `make_authenticated_client` is called, then it forwards the L2 key and address with `ws_enabled=False` and the timeout. | B6,PRJ-degraded | `test_make_authenticated_client_disables_websockets_and_forwards_the_key` | pass |
| client-4 | Given dataclasses, dicts and sequences, when `jsonable` runs, then it returns plain JSON values and leaves scalars untouched. | B4 | `test_jsonable_converts_dataclasses_dicts_and_sequences` | pass |
| l1-1 | Given an `EthRpc` with an owned client, when used as a context manager, then it returns itself and closes the client; an injected client is left open. | B3 | `test_eth_rpc_context_manager_closes_only_owned_clients` | pass |
| l1-2 | Given an RPC body that is not a dict, when `call` runs, then it raises `RpcError`. | B3,PRJ-degraded | `test_rpc_call_rejects_a_non_dict_payload` | pass |
| l1-3 | Given a non-hex `eth_chainId` result, when `chain_id` runs, then it raises `RpcError`. | B3 | `test_chain_id_reports_a_malformed_result` | pass |
| l1-4 | Given hex results, when `get_balance`/`get_code`/`transaction_count` run, then ints are returned and a falsy code result becomes `0x`. | B3 | `test_balance_code_and_nonce_reads` | pass |
| l1-5 | Given an empty `eth_call`, when `call_uint` runs, then it returns 0; given invalid hex, then it raises `RpcError`; `call_contract` maps falsy to `0x`. | B3,PRJ-degraded | `test_call_contract_and_call_uint_edge_cases` | pass |
| l1-6 | Given a zero value, when `estimate_gas` runs, then `value` is omitted; given non-zero, then it is sent as hex; an invalid result raises `RpcError`. | B3 | `test_estimate_gas_includes_value_only_when_nonzero` | pass |
| l1-7 | Given `eth_maxPriorityFeePerGas` raising `RpcError`, when `fee_data` runs, then priority falls back to `gas_price - base_fee` floored at the minimum. | B3,PRJ-degraded | `test_fee_data_falls_back_when_priority_fee_is_unsupported` | pass |
| l1-8 | Given an empty receipt, when `transaction_detail` runs, then it reports `mined=False` with null block/confirmations/nonce. | B3,PRJ-degraded | `test_transaction_detail_reports_an_unmined_transaction` | pass |
| cred-1 | Given non-string credential fields, when `Credential` is built, then `CredentialError` is raised. | B3 | `test_non_string_credential_fields_are_rejected` | pass |
| cred-2 | Given a blank, non-object, wrong-version, or bad-`environments` file, when read, then blank returns empty and the rest raise `CredentialError`. | B3,PRJ-degraded | `test_read_document_rejects_malformed_files` | pass |
| cred-3 | Given a non-object entry or one missing required fields, when `load_credential` runs, then `CredentialError` is raised. | B3,PRJ-degraded | `test_load_credential_rejects_bad_entries` | pass |
| cred-4 | Given an unknown environment, when `save_credential` runs, then `CredentialError` is raised. | B3 | `test_save_credential_rejects_an_unknown_environment` | pass |
| cred-5 | Given a missing or unreadable file, when `parse_env_file` runs, then `CredentialError` is raised; an `export ` prefix is stripped. | B3,PRJ-degraded | `test_parse_env_file_absent_read_error_and_export_prefix` | pass |
| cred-6 | Given an environment absent from the store, when `clear_credential` runs, then `CredentialError` is raised. | B3 | `test_clear_credential_rejects_an_unknown_environment` | pass |
| cred-7 | Given a directory-creation or write failure, when `_write_document` runs, then `CredentialError` is raised and the temp file is cleaned up. | B3,PRJ-degraded | `test_write_document_wraps_failures_and_cleans_up` | pass |
| page-1 | Given the handler, when `GET /` or `/index.html` is requested, then 200 with the HTML; another path returns 404. | B3,PRJ-exec | `test_handler_serves_index_and_404s_unknown_paths` | pass |
| page-2 | Given the handler, when a POST hits a non-`/result` path, then 404 with no result recorded. | B3,PRJ-exec | `test_handler_rejects_posts_to_other_paths` | pass |
| page-3 | Given an invalid JSON body, when `POST /result` runs, then the payload records an error and still returns 200. | B3,PRJ-exec | `test_handler_treats_an_invalid_json_body_as_an_error_payload` | pass |
| page-4 | Given `KeyboardInterrupt` during serving, when `serve_page` exits, then it returns `None` and closes the server. | B3,PRJ-degraded | `test_serve_page_returns_none_on_keyboard_interrupt` | pass |
| suite-1 | Given the added tests, when `make coverage` runs, then each touched module is ~95%+ and the whole suite passes. | B5,X | `make coverage` | pass |

## Test plan

- New file `test_paradex_client.py`: client-1 to client-4.
- `test_paradex_l1.py`: l1-1 to l1-8, using the existing `FakeHttp`/`FakeResponse` pattern.
- `test_paradex_credentials.py`: cred-1 to cred-7, using `tmp_path`/`monkeypatch`.
- `test_paradex_page.py`: page-1 to page-4, using `serve_page` with an opener
  that issues real localhost requests (mirrors the existing result-post test).
- No network access; no new dependencies.

## Risks and deferred work

- The `_write_document` OSError and finalizer branches were all forced with
  monkeypatch; no `# pragma: no cover` was needed.
- `paradex_cli.py` error branches remain uncovered by decision (88 lines).
- `paradex_bridge.py`, `paradex_deposit.py`, `paradex_options.py` long tails
  remain by decision.
- No test exposed a real bug; the characterization tests passed against current
  behavior.

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| client-1..4, l1-1..8, cred-1..7, page-1..4 | `make test`: 200 passed (was 169) | pass |
| suite-1 | `make coverage`: client 100%, credentials 100%, l1 100%, page 100%; project total 94% (was 90%) | pass |
| characterization | Mutating `ws_enabled=False` and the fee fallback made 3 tests fail; restoring made them pass | pass |

## Build log

- Phase 1-2: framed scope; 22 criteria approved.
- Slice `paradex_client.py`: new `test_paradex_client.py`, 5 tests, module 78% -> 100%.
- Slice `paradex_l1.py`: 9 tests added; every previously-missing line now covered
  (isolated run shows only lines other modules already exercise).
- Slice `paradex_credentials.py`: 13 tests added, module 86% -> 100%; the
  OSError/finalizer branches were forced with monkeypatch, so no pragmas were
  needed.
- Slice `paradex_page.py`: 4 tests added, module 88% -> 100%, using real
  localhost requests against the handler.
- No production code changed; no bug was exposed by the new tests.
