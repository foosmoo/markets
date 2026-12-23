"""Tests for the read-only `paradex auth keys` subkey and API token/JWT audit command."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from paradex import cli, cmd_subkeys
from paradex import credentials as creds
from paradex.credentials import Credential

ROOT = Path(__file__).resolve().parents[2]
FIXED_NOW_MS = 1_700_000_000_000
NS = 1_000_000


class StubAuthKeysApi:
    def __init__(
        self,
        *,
        subkeys: list[dict[str, Any]] | None = None,
        tokens: list[dict[str, Any]] | None = None,
        subkeys_error: Exception | None = None,
        tokens_error: Exception | None = None,
    ):
        self.subkeys = subkeys if subkeys is not None else []
        self.tokens = tokens if tokens is not None else []
        self.subkeys_error = subkeys_error
        self.tokens_error = tokens_error
        self.subkey_calls: list[dict[str, Any] | None] = []
        self.token_calls: list[dict[str, Any] | None] = []

    def fetch_subkeys(self, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self.subkey_calls.append(dict(params) if params is not None else None)
        if self.subkeys_error is not None:
            raise self.subkeys_error
        return {"results": list(self.subkeys)}

    def fetch_tokens(self, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self.token_calls.append(dict(params) if params is not None else None)
        if self.tokens_error is not None:
            raise self.tokens_error
        return {"results": list(self.tokens)}


def _seed_creds(tmp_path: Path) -> Path:
    path = tmp_path / "credentials.json"
    creds.save_credential(path, "testnet", Credential("0xAbC", "0x111"))
    creds.save_subkey_credential(
        path,
        "testnet",
        public_key="0xdef",
        private_key="0x222",
        activate=True,
        scrub_main=False,
    )
    return path


def test_auth_keys_lists_metadata_only_and_filters_by_kind(
    tmp_path, fake_keyring, monkeypatch, capsys
):
    """ak-1: queries selected sources by --kind and strips raw secret fields."""
    creds_path = _seed_creds(tmp_path)
    monkeypatch.setattr(cmd_subkeys, "_now_ms", lambda: FIXED_NOW_MS, raising=False)

    stub = StubAuthKeysApi(
        subkeys=[
            {
                "name": "cli-bot",
                "public_key": "0x00DeF",
                "state": "active",
                "allowed_cidrs": ["203.0.113.10/32"],
                "created_at": (FIXED_NOW_MS - 60_000) * NS,
                "revoked_at": 0,
                "private_key": "0xdeadbeef-never-leak",
            }
        ],
        tokens=[
            {
                "name": "mcp-reader",
                "kind": "api_key",
                "lookup_id": "lookup-1",
                "token_id": "tok-1",
                "allowed_cidrs": [],
                "created_at": (FIXED_NOW_MS - 120_000) * NS,
                "expiry_at": (FIXED_NOW_MS + 3_600_000) * NS,
                "revoked_at": 0,
                "jwt": "eyJhbGciOi-raw-secret-jwt",
                "secret": "super-secret-api-token",
            }
        ],
    )
    monkeypatch.setattr(
        cli, "make_authenticated_client", lambda env, cred, timeout: stub
    )

    exit_code = cli.main(
        ["--env", "testnet", "--credentials", str(creds_path), "auth", "keys"]
    )
    assert exit_code == 0
    captured = capsys.readouterr()
    assert "cli-bot" in captured.out
    assert "203.0.113.10/32" in captured.out
    assert "mcp-reader" in captured.out
    assert "lookup-1" in captured.out
    assert "eyJhbGciOi-raw-secret-jwt" not in captured.out
    assert "super-secret-api-token" not in captured.out
    assert "0xdeadbeef-never-leak" not in captured.out
    assert stub.subkey_calls == [None]
    assert stub.token_calls == [None]

    exit_code = cli.main(
        ["--env", "testnet", "--credentials", str(creds_path), "--json", "auth", "keys"]
    )
    assert exit_code == 0
    raw_json = capsys.readouterr().out
    assert "eyJhbGciOi-raw-secret-jwt" not in raw_json
    assert "super-secret-api-token" not in raw_json
    assert "0xdeadbeef-never-leak" not in raw_json
    payload = json.loads(raw_json)
    assert payload["errors"] == {}
    assert payload["subkeys"][0]["active_local"] is True
    assert payload["tokens"][0]["status"] == "active"

    # --kind subkey skips fetch_tokens
    stub.subkey_calls.clear()
    stub.token_calls.clear()
    assert (
        cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(creds_path),
                "--json",
                "auth",
                "keys",
                "--kind",
                "subkey",
            ]
        )
        == 0
    )
    only_subkeys = json.loads(capsys.readouterr().out)
    assert stub.subkey_calls == [None]
    assert stub.token_calls == []
    assert only_subkeys["tokens"] is None

    # --kind jwt skips fetch_subkeys and passes kind=jwt to fetch_tokens
    stub.subkey_calls.clear()
    stub.token_calls.clear()
    assert (
        cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(creds_path),
                "--json",
                "auth",
                "keys",
                "--kind",
                "jwt",
            ]
        )
        == 0
    )
    only_jwt = json.loads(capsys.readouterr().out)
    assert stub.subkey_calls == []
    assert stub.token_calls == [{"kind": "jwt"}]
    assert only_jwt["subkeys"] is None


def test_auth_keys_derives_status_and_filters_revoked_and_expired(
    tmp_path, fake_keyring, monkeypatch, capsys
):
    """ak-2: derives active/expired/revoked accurately and gates non-active on --with-revoked."""
    creds_path = _seed_creds(tmp_path)
    monkeypatch.setattr(cmd_subkeys, "_now_ms", lambda: FIXED_NOW_MS, raising=False)

    stub = StubAuthKeysApi(
        subkeys=[
            {
                "name": "active-sub",
                "public_key": "0xdef",
                "state": "active",
                "created_at": (FIXED_NOW_MS - 10_000) * NS,
                "revoked_at": 0,
            },
            {
                "name": "revoked-sub",
                "public_key": "0x999",
                "state": "revoked",
                "created_at": (FIXED_NOW_MS - 50_000) * NS,
                "revoked_at": (FIXED_NOW_MS - 5_000) * NS,
            },
        ],
        tokens=[
            {
                "name": "live-tok",
                "kind": "api_key",
                "lookup_id": "id-live",
                "created_at": (FIXED_NOW_MS - 10_000) * NS,
                "expiry_at": (FIXED_NOW_MS + 60_000) * NS,
                "revoked_at": 0,
            },
            {
                "name": "no-expiry-tok",
                "kind": "api_key",
                "token_id": "id-noexp",
                "created_at": (FIXED_NOW_MS - 10_000) * NS,
                "expiry_at": 0,
                "revoked_at": 0,
            },
            {
                "name": "expired-tok",
                "kind": "jwt",
                "lookup_id": "id-exp",
                "created_at": (FIXED_NOW_MS - 90_000) * NS,
                "expiry_at": FIXED_NOW_MS * NS,
                "revoked_at": 0,
            },
            {
                "name": "revoked-tok",
                "kind": "api_key",
                "lookup_id": "id-rev",
                "created_at": (FIXED_NOW_MS - 90_000) * NS,
                "expiry_at": (FIXED_NOW_MS + 60_000) * NS,
                "revoked_at": (FIXED_NOW_MS - 1_000) * NS,
            },
        ],
    )
    monkeypatch.setattr(
        cli, "make_authenticated_client", lambda env, cred, timeout: stub
    )

    # Default hides revoked and expired entries.
    assert (
        cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(creds_path),
                "--json",
                "auth",
                "keys",
            ]
        )
        == 0
    )
    default_out = json.loads(capsys.readouterr().out)
    assert [s["name"] for s in default_out["subkeys"]] == ["active-sub"]
    assert [t["name"] for t in default_out["tokens"]] == ["live-tok", "no-expiry-tok"]
    assert all(t["status"] == "active" for t in default_out["tokens"])

    # --with-revoked includes active, expired, and revoked entries.
    assert (
        cli.main(
            [
                "--env",
                "testnet",
                "--credentials",
                str(creds_path),
                "--json",
                "auth",
                "keys",
                "--with-revoked",
            ]
        )
        == 0
    )
    all_out = json.loads(capsys.readouterr().out)
    assert stub.subkey_calls[-1] == {"with_revoked": "true"}
    assert [s["name"] for s in all_out["subkeys"]] == ["active-sub", "revoked-sub"]
    statuses = {t["name"]: t["status"] for t in all_out["tokens"]}
    assert statuses == {
        "live-tok": "active",
        "no-expiry-tok": "active",
        "expired-tok": "expired",
        "revoked-tok": "revoked",
    }


@pytest.mark.parametrize("failing_section", ["tokens", "subkeys"])
def test_auth_keys_partial_failure_surfaces_error_and_exits_nonzero(
    tmp_path, fake_keyring, monkeypatch, capsys, failing_section
):
    """ak-3: partial endpoint failure renders healthy section, marks error, and exits 1."""
    creds_path = _seed_creds(tmp_path)
    monkeypatch.setattr(cmd_subkeys, "_now_ms", lambda: FIXED_NOW_MS, raising=False)

    stub = StubAuthKeysApi(
        subkeys=[
            {
                "name": "healthy-subkey",
                "public_key": "0xdef",
                "state": "active",
                "created_at": (FIXED_NOW_MS - 1_000) * NS,
                "revoked_at": 0,
            }
        ],
        tokens=[
            {
                "name": "healthy-token",
                "kind": "api_key",
                "lookup_id": "tok-ok",
                "created_at": (FIXED_NOW_MS - 1_000) * NS,
                "expiry_at": (FIXED_NOW_MS + 60_000) * NS,
                "revoked_at": 0,
            }
        ],
        subkeys_error=(
            httpx.HTTPError("503 subkeys upstream unavailable")
            if failing_section == "subkeys"
            else None
        ),
        tokens_error=(
            httpx.HTTPError("403 account/tokens forbidden for subkey")
            if failing_section == "tokens"
            else None
        ),
    )
    monkeypatch.setattr(
        cli, "make_authenticated_client", lambda env, cred, timeout: stub
    )

    exit_code = cli.main(
        ["--env", "testnet", "--credentials", str(creds_path), "auth", "keys"]
    )
    assert exit_code == 1
    human = capsys.readouterr().out
    assert "ERROR:" in human
    if failing_section == "tokens":
        assert "healthy-subkey" in human
        assert "403 account/tokens forbidden for subkey" in human
    else:
        assert "healthy-token" in human
        assert "503 subkeys upstream unavailable" in human

    exit_code = cli.main(
        ["--env", "testnet", "--credentials", str(creds_path), "--json", "auth", "keys"]
    )
    assert exit_code == 1
    payload = json.loads(capsys.readouterr().out)
    assert failing_section in payload["errors"]
    assert payload[failing_section] is None
    healthy_section = "subkeys" if failing_section == "tokens" else "tokens"
    assert len(payload[healthy_section]) == 1


def test_auth_keys_empty_sections_render_cleanly(
    tmp_path, fake_keyring, monkeypatch, capsys
):
    """ak-1: empty subkeys and tokens render `(none)` cleanly with exit 0."""
    creds_path = _seed_creds(tmp_path)
    stub = StubAuthKeysApi(subkeys=[], tokens=[])
    monkeypatch.setattr(
        cli, "make_authenticated_client", lambda env, cred, timeout: stub
    )

    assert (
        cli.main(["--env", "testnet", "--credentials", str(creds_path), "auth", "keys"])
        == 0
    )
    out = capsys.readouterr().out
    assert "(none)" in out


def test_auth_keys_docs_have_no_em_dashes():
    """suite-1: spec and key-management guide obey quasi-STE with zero em-dashes."""
    for rel in (
        "docs/specs/paradex/auth-keys.md",
        "docs/paradex/key-management.md",
        "docs/runbooks/paradex-e2e.md",
        "src/paradex/README.md",
    ):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "\u2014" not in text, f"em-dash found in {rel}"
