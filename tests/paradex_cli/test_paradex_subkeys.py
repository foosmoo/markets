"""Tests for Paradex CLI subkey keyring storage, signing, client wiring, and CLI commands."""

from __future__ import annotations

import json

import pytest

from paradex_cli import credentials as creds
from paradex_cli.credentials import Credential, CredentialError
from tests.paradex_cli.fakes import L1_ADDRESS


def test_save_and_activate_subkey_in_keyring_and_scrub_main(tmp_path, fake_keyring):
    """cred-1: subkeys live in OS keyring under {env}:subkey:{pubkey} with v3 metadata."""
    path = tmp_path / "credentials.json"
    creds.save_credential(path, "testnet", Credential("0xAbC", "0x111", L1_ADDRESS))

    with pytest.raises(CredentialError, match="scrub-main"):
        creds.save_subkey_credential(
            path,
            "testnet",
            public_key="0x00DeF",
            private_key="0x222",
            activate=False,
            scrub_main=True,
        )

    canonical_pub = creds.save_subkey_credential(
        path,
        "testnet",
        public_key="0x00DeF",
        private_key="0x222",
        activate=False,
    )
    assert canonical_pub == "0xdef"
    assert (
        fake_keyring.get_password("markets.paradex", "testnet:subkey:0xdef") == "0x222"
    )

    loaded_main = creds.load_credential(path, "testnet")
    assert loaded_main.is_subkey is False
    assert loaded_main.l2_private_key == "0x111"

    raw = path.read_text(encoding="utf-8")
    doc = json.loads(raw)
    assert doc["version"] == 3
    assert path.stat().st_mode & 0o777 == 0o600
    assert doc["environments"]["testnet"]["subkeys"] == ["0xdef"]
    assert "subkey_public_key" not in doc["environments"]["testnet"]
    assert "0x222" not in raw

    creds.save_subkey_credential(
        path,
        "testnet",
        public_key="0xdef",
        private_key="0x222",
        activate=True,
        scrub_main=True,
    )
    loaded_sub = creds.load_credential(path, "testnet")
    assert loaded_sub == Credential(
        l2_address="0xAbC",
        l2_private_key="0x222",
        l1_address=L1_ADDRESS,
        is_subkey=True,
        subkey_public_key="0xdef",
    )
    assert fake_keyring.get_password("markets.paradex", "testnet:0xabc") is None

    # Plaintext subkey/private key on disk must be refused cleanly.
    bad_doc = json.loads(path.read_text(encoding="utf-8"))
    bad_doc["environments"]["testnet"]["subkey_private_key"] = "0x999"
    path.write_text(json.dumps(bad_doc), encoding="utf-8")
    with pytest.raises(CredentialError, match="plaintext"):
        creds.load_credential(path, "testnet")

    bad_doc["environments"]["testnet"].pop("subkey_private_key")
    bad_doc["environments"]["testnet"]["private_key"] = "0x999"
    path.write_text(json.dumps(bad_doc), encoding="utf-8")
    with pytest.raises(CredentialError, match="plaintext"):
        creds.load_credential(path, "testnet")


def test_use_subkey_and_auth_set_subkey_preserve_main_key(tmp_path, fake_keyring):
    """cred-2: use_subkey toggles between main and stored subkeys cleanly."""
    path = tmp_path / "credentials.json"
    creds.save_credential(path, "testnet", Credential("0xAbC", "0x111"))
    creds.save_subkey_credential(
        path, "testnet", public_key="0xdef", private_key="0x222", activate=False
    )

    active = creds.use_subkey(path, "testnet", public_key="0xDeF")
    assert active.is_subkey is True
    assert active.subkey_public_key == "0xdef"
    assert active.l2_private_key == "0x222"
    assert creds.load_credential(path, "testnet") == active

    back_to_main = creds.use_subkey(path, "testnet", use_main=True)
    assert back_to_main.is_subkey is False
    assert back_to_main.subkey_public_key is None
    assert back_to_main.l2_private_key == "0x111"
    assert (
        fake_keyring.get_password("markets.paradex", "testnet:subkey:0xdef") == "0x222"
    )

    with pytest.raises(CredentialError, match="keyring"):
        creds.use_subkey(path, "testnet", public_key="0x9999")


def test_revoke_and_clear_delete_all_subkey_keyring_entries(tmp_path, fake_keyring):
    """cred-3: remove_subkey_credential, clear_credential, and clear_all leave zero orphaned secrets."""
    path = tmp_path / "credentials.json"
    creds.save_credential(path, "testnet", Credential("0xabc", "0x111"))
    creds.save_subkey_credential(
        path, "testnet", public_key="0xaaa", private_key="0x222", activate=False
    )
    creds.save_subkey_credential(
        path, "testnet", public_key="0xbbb", private_key="0x333", activate=True
    )

    removal = creds.remove_subkey_credential(path, "testnet", "0xBBB")
    assert removal == {
        "public_key": "0xbbb",
        "removed_from_keyring": True,
        "was_active": True,
        "main_key_stored": True,
    }
    assert fake_keyring.get_password("markets.paradex", "testnet:subkey:0xbbb") is None
    assert creds.load_credential(path, "testnet").is_subkey is False

    assert creds.clear_credential(path, "testnet") is True
    assert fake_keyring.store == {}

    creds.save_credential(path, "mainnet", Credential("0x1", "0x10"))
    creds.save_subkey_credential(
        path, "mainnet", public_key="0x2", private_key="0x20", activate=True
    )
    creds.save_credential(path, "testnet", Credential("0x3", "0x30"))
    assert creds.clear_all(path) is True
    assert fake_keyring.store == {}


def test_load_main_credential_works_when_present_and_fails_when_scrubbed(tmp_path):
    """cred-4: load_main_credential fetches main signer and fails loudly when scrubbed."""
    path = tmp_path / "credentials.json"
    creds.save_credential(path, "testnet", Credential("0xAbC", "0x111"))
    creds.save_subkey_credential(
        path, "testnet", public_key="0xdef", private_key="0x222", activate=True
    )

    main = creds.load_main_credential(path, "testnet")
    assert main.is_subkey is False
    assert main.l2_private_key == "0x111"

    creds.save_subkey_credential(
        path,
        "testnet",
        public_key="0xdef",
        private_key="0x222",
        activate=True,
        scrub_main=True,
    )
    with pytest.raises(CredentialError, match="main account"):
        creds.load_main_credential(path, "testnet")


def test_validate_cidrs_canonicalises_and_rejects_invalid_or_over_limit():
    """sk-1: valid CIDRs canonicalise and deduplicate; malformed or >50 fail loudly."""
    from paradex_cli import subkeys

    assert subkeys.validate_cidrs(
        ["203.0.113.5/24, 198.51.100.42", "203.0.113.0/24", "2001:db8::1"]
    ) == ["203.0.113.0/24", "198.51.100.42/32", "2001:db8::1/128"]

    with pytest.raises(ValueError, match="CIDR"):
        subkeys.validate_cidrs(["not-a-cidr"])

    with pytest.raises(ValueError, match="CIDR"):
        subkeys.validate_cidrs(["999.0.0.1/32"])

    with pytest.raises(ValueError, match="50"):
        subkeys.validate_cidrs([f"10.0.{i}.0/24" for i in range(51)])


def test_create_subkey_payload_carries_verifiable_pedersen_signature():
    """sk-2: build_create_subkey_payload signs pedersen_array(account, pubkey, ts, exp)."""
    from paradex_py.account.utils import (
        compute_hash_on_elements,
        private_to_stark_key,
        verify_message_signature,
    )

    from paradex_cli import subkeys

    priv, pub = subkeys.generate_subkey_pair()
    assert subkeys.derive_public_key(priv) == pub

    payload = subkeys.build_create_subkey_payload(
        name="bot-1",
        public_key=pub,
        account_address="0x484b",
        main_private_key="0x1234",
        allowed_cidrs=["203.0.113.0/24"],
        timestamp=1_700_000_000,
    )
    assert payload["state"] == "active"
    assert payload["name"] == "bot-1"
    assert payload["public_key"] == pub
    assert payload["allowed_cidrs"] == ["203.0.113.0/24"]
    assert payload["signature_timestamp"] == 1_700_000_000
    assert payload["signature_expiry"] == 1_700_000_300

    expected_hash = compute_hash_on_elements(
        [0x484B, int(pub, 16), 1_700_000_000, 1_700_000_300]
    )
    main_pub = private_to_stark_key(0x1234)
    sig_ints = [int(payload["signature"][0], 16), int(payload["signature"][1], 16)]
    assert verify_message_signature(expected_hash, sig_ints, main_pub) is True

    payload_no_cidr = subkeys.build_create_subkey_payload(
        name="bot-2",
        public_key=pub,
        account_address="0x484b",
        main_private_key="0x1234",
        timestamp=1_700_000_000,
    )
    assert "allowed_cidrs" not in payload_no_cidr

    with pytest.raises(ValueError, match="name"):
        subkeys.build_create_subkey_payload(
            name="   ",
            public_key=pub,
            account_address="0x484b",
            main_private_key="0x1234",
        )

    with pytest.raises(CredentialError, match="private key"):
        subkeys.derive_public_key("0x0")


def test_cli_subkey_list_and_show_over_sdk_transport(sdk, run, capsys):
    """cli-1: auth subkey list [--with-revoked] and show hit the right routes and mark active."""
    sdk.paradex.routes[("GET", "account/keys/subkeys")] = {
        "results": [
            {
                "id": 7,
                "name": "cli-bot",
                "public_key": "0xdef",
                "state": "active",
                "allowed_cidrs": ["203.0.113.0/24"],
                "created_at": 1_700_000_000_000_000_000,
                "revoked_at": 0,
            }
        ]
    }
    creds.save_subkey_credential(
        sdk.credentials,
        "testnet",
        public_key="0xdef",
        private_key="0x222",
        activate=True,
    )

    assert run("auth", "subkey", "list") == 0
    out = capsys.readouterr().out
    assert "cli-bot" in out
    assert "0xdef" in out
    assert "yes" in out
    assert "203.0.113.0/24" in out
    list_req = sdk.paradex.requests_for("GET", "account/keys/subkeys")[-1]
    assert list_req.params == {}

    assert run("--json", "auth", "subkey", "list", "--with-revoked") == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["subkey_public_key"] == "0xdef"
    assert payload["results"][0]["active_local"] is True
    with_revoked_req = sdk.paradex.requests_for("GET", "account/keys/subkeys")[-1]
    assert with_revoked_req.params == {"with_revoked": "true"}

    sdk.paradex.routes[("GET", "account/keys/subkeys/0xdef")] = {
        "id": 7,
        "name": "cli-bot",
        "public_key": "0xdef",
        "state": "active",
        "allowed_cidrs": ["203.0.113.0/24"],
        "created_at": 1_700_000_000_000_000_000,
        "revoked_at": 0,
    }
    assert run("--json", "auth", "subkey", "show", "0xdef") == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["public_key"] == "0xdef"
    assert shown["active_local"] is True


def test_cli_subkey_create_registers_stores_in_keyring_and_hides_secret(
    sdk, run, fake_keyring, capsys
):
    """cli-2: create registers public key, stores secret in keyring, never prints raw key, and supports --scrub-main."""
    assert (
        run(
            "--json",
            "auth",
            "subkey",
            "create",
            "--name",
            "cli-bot",
            "--cidr",
            "203.0.113.0/24",
            "--use",
        )
        == 0
    )
    raw_out = capsys.readouterr()
    assert raw_out.err == ""
    created = json.loads(raw_out.out)
    pub = created["public_key"]
    assert created["name"] == "cli-bot"
    assert created["allowed_cidrs"] == ["203.0.113.0/24"]
    assert created["active"] is True
    assert created["main_key_scrubbed"] is False
    assert created["secret_storage"] == "keyring"

    stored_secret = fake_keyring.get_password(
        "markets.paradex", f"testnet:subkey:{pub}"
    )
    assert stored_secret is not None
    assert stored_secret not in raw_out.out
    assert stored_secret not in sdk.credentials.read_text(encoding="utf-8")

    posts = sdk.paradex.requests_for("POST", "account/keys/subkeys")
    assert len(posts) == 1
    assert posts[0].json["name"] == "cli-bot"
    assert posts[0].json["public_key"] == pub
    assert posts[0].json["state"] == "active"
    assert posts[0].json["allowed_cidrs"] == ["203.0.113.0/24"]
    assert len(posts[0].json["signature"]) == 2

    assert run("--json", "auth", "status") == 0
    status_payload = json.loads(capsys.readouterr().out)
    assert status_payload["key_type"] == "subkey"
    assert status_payload["subkey_public_key"] == pub
    assert status_payload["main_key_stored"] is True

    assert (
        run(
            "--json",
            "auth",
            "subkey",
            "create",
            "--name",
            "scrubbed-bot",
            "--use",
            "--scrub-main",
        )
        == 0
    )
    scrubbed = json.loads(capsys.readouterr().out)
    assert scrubbed["main_key_scrubbed"] is True

    assert run("--json", "auth", "status") == 0
    status_after = json.loads(capsys.readouterr().out)
    assert status_after["main_key_stored"] is False

    assert run("auth", "subkey", "create", "--name", "after-scrub") == 1
    assert "main account" in capsys.readouterr().err


def test_cli_subkey_rename_cidrs_revoke_and_use(sdk, run, fake_keyring, capsys):
    """cli-3: auth set --subkey, use, rename, cidrs (--cidr/--clear), and revoke all work end-to-end."""
    from tests.paradex_cli.fakes import THROWAWAY_L2_ADDRESS, THROWAWAY_L2_KEY

    # Store external subkey without overwriting main key.
    assert (
        run(
            "--json",
            "auth",
            "set",
            "--address",
            THROWAWAY_L2_ADDRESS,
            "--private-key",
            "0x777",
            "--subkey",
        )
        == 0
    )
    set_payload = json.loads(capsys.readouterr().out)
    assert set_payload["key_type"] == "subkey"
    ext_pub = set_payload["subkey_public_key"]
    assert (
        fake_keyring.get_password(
            "markets.paradex", f"testnet:{hex(int(THROWAWAY_L2_ADDRESS, 16))}"
        )
        == THROWAWAY_L2_KEY
    )

    # Toggle back to main and back to external subkey without network calls.
    before_reqs = len(sdk.paradex.requests)
    assert run("--json", "auth", "subkey", "use", "--main") == 0
    assert json.loads(capsys.readouterr().out)["key_type"] == "main"
    assert run("--json", "auth", "subkey", "use", "--public-key", ext_pub) == 0
    assert json.loads(capsys.readouterr().out)["subkey_public_key"] == ext_pub
    assert len(sdk.paradex.requests) == before_reqs

    # Rename.
    assert (
        run("--json", "auth", "subkey", "rename", ext_pub, "--name", "renamed-bot") == 0
    )
    assert json.loads(capsys.readouterr().out)["name"] == "renamed-bot"
    rename_reqs = sdk.paradex.requests_for("PUT", f"account/keys/subkeys/{ext_pub}")
    assert rename_reqs[-1].json == {"name": "renamed-bot"}

    # Cidrs validation and --cidr / --clear.
    assert run("auth", "subkey", "cidrs", ext_pub) == 1
    assert "--cidr" in capsys.readouterr().err

    assert (
        run("--json", "auth", "subkey", "cidrs", ext_pub, "--cidr", "198.51.100.1") == 0
    )
    assert json.loads(capsys.readouterr().out)["allowed_cidrs"] == ["198.51.100.1/32"]
    cidr_reqs = sdk.paradex.requests_for(
        "PUT", f"account/keys/subkeys/{ext_pub}/allowed-cidrs"
    )
    assert cidr_reqs[-1].json == {"allowed_cidrs": ["198.51.100.1/32"]}

    assert run("--json", "auth", "subkey", "cidrs", ext_pub, "--clear") == 0
    assert json.loads(capsys.readouterr().out)["allowed_cidrs"] == []
    cidr_reqs = sdk.paradex.requests_for(
        "PUT", f"account/keys/subkeys/{ext_pub}/allowed-cidrs"
    )
    assert cidr_reqs[-1].json == {"allowed_cidrs": []}

    # Revoke deletes remote key and local keyring/metadata.
    assert run("--json", "auth", "subkey", "revoke", ext_pub) == 0
    revoked = json.loads(capsys.readouterr().out)
    assert revoked["revoked"] is True
    assert revoked["removed_from_keyring"] is True
    assert (
        fake_keyring.get_password("markets.paradex", f"testnet:subkey:{ext_pub}")
        is None
    )
    assert creds.load_credential(sdk.credentials, "testnet").is_subkey is False


def test_active_subkey_suppresses_main_key_warning_on_order_plan(sdk, run, capsys):
    """client-1: active subkey produces key_kind=='subkey' and no MAIN_KEY_WARNING."""
    assert run("auth", "subkey", "create", "--name", "trader", "--use") == 0
    capsys.readouterr()

    assert (
        run(
            "order",
            "plan",
            "--market",
            "BTC-USD-PERP",
            "--side",
            "buy",
            "--size",
            "0.001",
            "--price",
            "50000",
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "key kind       subkey" in out
    assert "main signer" not in out


def test_subkey_write_commands_enforce_mainnet_guard(sdk, run, capsys):
    """guard-1: create, rename, cidrs, and revoke require --allow-mainnet on mainnet."""
    from tests.paradex_cli.fakes import THROWAWAY_L2_ADDRESS, THROWAWAY_L2_KEY

    creds.save_credential(
        sdk.credentials, "mainnet", Credential(THROWAWAY_L2_ADDRESS, THROWAWAY_L2_KEY)
    )
    creds.save_subkey_credential(
        sdk.credentials,
        "mainnet",
        public_key="0xdef",
        private_key="0x222",
        activate=True,
    )

    for args in (
        ("auth", "subkey", "create", "--name", "x"),
        ("auth", "subkey", "rename", "0xdef", "--name", "y"),
        ("auth", "subkey", "cidrs", "0xdef", "--clear"),
        ("auth", "subkey", "revoke", "0xdef"),
    ):
        assert run(*args, env="mainnet") == 1
        assert "allow-mainnet" in capsys.readouterr().err
    assert sdk.paradex.requests == []

    # Read and local-only commands do not require --allow-mainnet.
    assert run("auth", "subkey", "list", env="mainnet") == 0
    assert run("auth", "subkey", "show", "0xdef", env="mainnet") == 0
    assert run("auth", "subkey", "use", "--main", env="mainnet") == 0
    assert run("auth", "subkey", "use", "--public-key", "0xdef", env="mainnet") == 0

    assert (
        run(
            "auth", "subkey", "create", "--name", "ok", "--allow-mainnet", env="mainnet"
        )
        == 0
    )


def test_subkey_create_api_or_keyring_failure_preserves_existing_credentials(
    sdk, run, fake_keyring, monkeypatch, capsys
):
    """deg-1: API 403 or unavailable keyring fails loudly without altering stored credentials."""
    import httpx

    from tests.paradex_cli.fakes import THROWAWAY_L2_ADDRESS, UnavailableKeyring

    before_raw = sdk.credentials.read_text(encoding="utf-8")
    sdk.paradex.overrides[("POST", "account/keys/subkeys")] = httpx.Response(
        403,
        json={
            "error": "FORBIDDEN",
            "message": "IP restrictions not enabled for this account",
            "data": None,
        },
    )
    assert (
        run(
            "auth",
            "subkey",
            "create",
            "--name",
            "fail-bot",
            "--cidr",
            "203.0.113.0/24",
            "--use",
            "--scrub-main",
        )
        == 1
    )
    err = capsys.readouterr().err
    assert "IP restrictions" in err
    assert sdk.credentials.read_text(encoding="utf-8") == before_raw
    assert (
        fake_keyring.get_password(
            "markets.paradex", f"testnet:{hex(int(THROWAWAY_L2_ADDRESS, 16))}"
        )
        is not None
    )

    sdk.paradex.overrides.pop(("POST", "account/keys/subkeys"))
    monkeypatch.setattr(creds, "keyring", UnavailableKeyring(), raising=False)
    assert run("auth", "subkey", "create", "--name", "no-ring") == 1
    assert "keyring" in capsys.readouterr().err.lower()


def test_subkey_docs_and_spec_follow_contract():
    """doc-1: README, runbook, and spec document auth subkey commands in quasi-STE with zero em-dashes."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    readme = (root / "README.md").read_text(encoding="utf-8")
    runbook = (root / "docs" / "runbooks" / "paradex-e2e.md").read_text(
        encoding="utf-8"
    )
    spec = (root / "docs" / "specs" / "paradex-cli-subkeys.md").read_text(
        encoding="utf-8"
    )
    paradex_readme = readme.split("\n## paradex-cli\n", 1)[1].split("\n## ", 1)[0]

    assert "\u2014" not in paradex_readme
    assert "\u2014" not in runbook
    assert "\u2014" not in spec
    for token in (
        "auth subkey create",
        "auth subkey list",
        "auth subkey cidrs",
        "auth subkey revoke",
        "auth subkey use",
        "nine guarded write commands",
    ):
        assert token in paradex_readme
    assert "CLI subkey management commands are planned next" not in paradex_readme
    assert "auth subkey create" in runbook
