import json
from pathlib import Path

import pytest

from paradex_cli import credentials as creds
from paradex_cli.credentials import Credential, CredentialError
from tests.paradex_cli.fakes import FakeKeyring, UnavailableKeyring


def test_default_path_honours_environment_overrides(monkeypatch, tmp_path):
    monkeypatch.delenv("PARADEX_CREDENTIALS", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert creds.default_credentials_path() == tmp_path / "paradex" / "credentials.json"

    custom = tmp_path / "custom.json"
    monkeypatch.setenv("PARADEX_CREDENTIALS", str(custom))
    assert creds.default_credentials_path() == custom


def test_save_and_load_round_trip(tmp_path):
    path = tmp_path / "nested" / "credentials.json"
    credential = Credential(l2_address="0xAbC", l2_private_key="0x123")

    creds.save_credential(path, "mainnet", credential)

    assert creds.load_credential(path, "mainnet") == credential
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.parent.stat().st_mode & 0o077 == 0


def test_save_preserves_other_environments(tmp_path):
    path = tmp_path / "credentials.json"
    creds.save_credential(path, "mainnet", Credential("0x1", "0x2"))
    creds.save_credential(path, "testnet", Credential("0x3", "0x4"))

    assert creds.load_credential(path, "mainnet") == Credential("0x1", "0x2")
    assert creds.load_credential(path, "testnet") == Credential("0x3", "0x4")


def test_force_overwrites_an_invalid_file(tmp_path):
    path = tmp_path / "credentials.json"
    path.write_text("{not json", encoding="utf-8")

    with pytest.raises(CredentialError, match="not valid JSON"):
        creds.save_credential(path, "mainnet", Credential("0x1", "0x2"))

    creds.save_credential(path, "mainnet", Credential("0x1", "0x2"), force=True)
    assert creds.load_credential(path, "mainnet") == Credential("0x1", "0x2")


def test_clear_removes_entry_then_file(tmp_path):
    path = tmp_path / "credentials.json"
    creds.save_credential(path, "mainnet", Credential("0x1", "0x2"))
    creds.save_credential(path, "testnet", Credential("0x3", "0x4"))

    assert creds.clear_credential(path, "mainnet") is False
    assert creds.load_credential(path, "testnet") == Credential("0x3", "0x4")

    assert creds.clear_credential(path, "testnet") is True
    assert not path.exists()


def test_missing_environment_points_at_auth_set(tmp_path):
    path = tmp_path / "credentials.json"
    creds.save_credential(path, "mainnet", Credential("0x1", "0x2"))

    with pytest.raises(CredentialError, match="auth set"):
        creds.load_credential(path, "testnet")


def test_missing_file_is_a_clear_error(tmp_path):
    with pytest.raises(CredentialError, match="auth set"):
        creds.load_credential(tmp_path / "absent.json", "mainnet")


@pytest.mark.parametrize(
    ("address", "private_key"),
    [
        ("not-hex", "0x1"),
        ("0x1", "not-hex"),
        ("", "0x1"),
        ("0x1", ""),
        ("0x" + "a" * 65, "0x1"),
    ],
)
def test_invalid_credentials_are_rejected(address, private_key):
    with pytest.raises(CredentialError):
        Credential(l2_address=address, l2_private_key=private_key)


def test_credentials_are_trimmed():
    credential = Credential(l2_address="  0xabc  ", l2_private_key="  0xdef\n")
    assert credential.l2_address == "0xabc"
    assert credential.l2_private_key == "0xdef"


def test_mask_private_key_does_not_reveal_short_or_long_keys():
    assert creds.mask_private_key("0x123") == "0x…"
    long_key = "0x" + "a" * 62 + "beef"
    masked = creds.mask_private_key(long_key)
    assert masked == "0x…beef"
    assert long_key not in masked


def test_insecure_permissions_warning(tmp_path):
    path = tmp_path / "credentials.json"
    creds.save_credential(path, "mainnet", Credential("0x1", "0x2"))
    assert creds.credential_file_warning(path) is None

    path.chmod(0o644)
    warning = creds.credential_file_warning(path)
    assert warning is not None and "chmod 600" in warning

    path.chmod(0o600)
    assert creds.credential_file_warning(path) is None


def test_written_document_shape(tmp_path, fake_keyring):
    """kr-1: disk holds v3 metadata only; private key lives in the OS keyring."""
    path = tmp_path / "credentials.json"
    creds.save_credential(path, "mainnet", Credential("0x1", "0x2"))

    raw = path.read_text(encoding="utf-8")
    document = json.loads(raw)
    assert creds.CREDENTIALS_VERSION == 3
    assert document["version"] == 3
    assert document["environments"]["mainnet"] == {"l2_address": "0x1"}
    assert "l2_private_key" not in document["environments"]["mainnet"]
    assert "0x2" not in raw
    assert fake_keyring.get_password("markets.paradex", "mainnet:0x1") == "0x2"


def test_clear_all(tmp_path):
    path = tmp_path / "credentials.json"
    creds.save_credential(path, "mainnet", Credential("0x1", "0x2"))
    assert creds.clear_all(path) is True
    assert creds.clear_all(path) is False


def test_file_mode(tmp_path):
    path = tmp_path / "credentials.json"
    creds.save_credential(path, "mainnet", Credential("0x1", "0x2"))
    assert creds.file_mode(path) == "-rw-------"
    assert creds.file_mode(tmp_path / "absent.json") is None


def test_l1_address_is_optional_and_validated(tmp_path):
    path = tmp_path / "credentials.json"
    with_l1 = Credential("0x1", "0x2", "0x0F2598F9Ba9a44A5782cA23B6b15A2535C9Cb218")

    creds.save_credential(path, "testnet", with_l1)
    assert creds.load_credential(path, "testnet") == with_l1

    creds.save_credential(path, "mainnet", Credential("0x3", "0x4"))
    assert creds.load_credential(path, "mainnet").l1_address is None

    for bad in ("0x1234", "not-an-address", "0x" + "g" * 40):
        with pytest.raises(CredentialError, match="20-byte"):
            Credential("0x1", "0x2", bad)


def test_updating_a_key_preserves_the_stored_l1_address(tmp_path):
    path = tmp_path / "credentials.json"
    creds.save_credential(
        path,
        "testnet",
        Credential("0x1", "0x2", "0x0F2598F9Ba9a44A5782cA23B6b15A2535C9Cb218"),
    )

    creds.save_credential(path, "testnet", Credential("0x1", "0x999"))

    loaded = creds.load_credential(path, "testnet")
    assert loaded.l2_private_key == "0x999"
    assert loaded.l1_address == "0x0F2598F9Ba9a44A5782cA23B6b15A2535C9Cb218"


def test_env_file_parser_accepts_both_conventions(tmp_path):
    mainnet = tmp_path / ".env"
    mainnet.write_text(
        "L1_metamask_eth_address=0x0e0D537566d706353Dcb98Ce9E8706f25A7bd24b\n"
    )
    fields = creds.parse_env_file(mainnet)
    assert fields == {"l1_address": "0x0e0D537566d706353Dcb98Ce9E8706f25A7bd24b"}

    testnet = tmp_path / ".env.testnet"
    testnet.write_text(
        "# comment\n"
        'L1_eth_address="0x0F2598F9Ba9a44A5782cA23B6b15A2535C9Cb218"\n'
        "L2_paradex_address=0x484b812c\n"
        "L2_paradex_key='0xabc'\n"
    )
    credential, found = creds.credential_from_env_file(testnet)
    assert credential.l1_address == "0x0F2598F9Ba9a44A5782cA23B6b15A2535C9Cb218"
    assert credential.l2_address == "0x484b812c"
    assert credential.l2_private_key == "0xabc"
    assert sorted(found) == ["l1_address", "l2_address", "l2_private_key"]


def test_env_file_parser_reports_missing_fields(tmp_path):
    only_l1 = tmp_path / ".env"
    only_l1.write_text("L1_eth_address=0x0F2598F9Ba9a44A5782cA23B6b15A2535C9Cb218\n")
    with pytest.raises(CredentialError, match="missing l2_address, l2_private_key"):
        creds.credential_from_env_file(only_l1)

    empty = tmp_path / ".env.empty"
    empty.write_text("# nothing here\n")
    with pytest.raises(CredentialError, match="no recognised credential variables"):
        creds.credential_from_env_file(empty)


def test_non_string_credential_fields_are_rejected():
    with pytest.raises(CredentialError, match="l2_address must be"):
        Credential(l2_address=123, l2_private_key="0x1")
    with pytest.raises(CredentialError, match="l2_private_key must be"):
        Credential(l2_address="0x1", l2_private_key=object())
    with pytest.raises(CredentialError, match="l1_address must be"):
        Credential("0x1", "0x2", l1_address=123)


def test_read_document_rejects_malformed_files(tmp_path):
    blank = tmp_path / "blank.json"
    blank.write_text("   \n", encoding="utf-8")
    assert creds._read_document(blank) == {
        "version": creds.CREDENTIALS_VERSION,
        "environments": {},
    }

    not_object = tmp_path / "array.json"
    not_object.write_text("[1, 2]", encoding="utf-8")
    with pytest.raises(CredentialError, match="must contain a JSON object"):
        creds._read_document(not_object)

    wrong_version = tmp_path / "version.json"
    wrong_version.write_text(
        json.dumps({"version": 99, "environments": {}}), encoding="utf-8"
    )
    with pytest.raises(CredentialError, match="format version"):
        creds._read_document(wrong_version)

    bad_envs = tmp_path / "envs.json"
    bad_envs.write_text(
        json.dumps({"version": creds.CREDENTIALS_VERSION, "environments": []}),
        encoding="utf-8",
    )
    with pytest.raises(CredentialError, match="'environments' must be a JSON object"):
        creds._read_document(bad_envs)


def test_read_document_wraps_read_errors(tmp_path, monkeypatch):
    path = tmp_path / "credentials.json"
    path.write_text("{}", encoding="utf-8")

    def boom(*_args, **_kwargs):
        raise OSError("permission denied")

    monkeypatch.setattr(Path, "read_text", boom)
    with pytest.raises(CredentialError, match="cannot read"):
        creds._read_document(path)


def test_load_credential_rejects_bad_entries(tmp_path):
    path = tmp_path / "credentials.json"

    path.write_text(
        json.dumps(
            {"version": creds.CREDENTIALS_VERSION, "environments": {"mainnet": []}}
        ),
        encoding="utf-8",
    )
    with pytest.raises(CredentialError, match="entry must be a JSON object"):
        creds.load_credential(path, "mainnet")

    path.write_text(
        json.dumps(
            {
                "version": creds.CREDENTIALS_VERSION,
                "environments": {"mainnet": {}},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(CredentialError, match="missing l2_address"):
        creds.load_credential(path, "mainnet")


def test_save_credential_rejects_an_unknown_environment(tmp_path):
    with pytest.raises(CredentialError, match="unknown environment"):
        creds.save_credential(
            tmp_path / "credentials.json", "dev", Credential("0x1", "0x2")
        )


def test_parse_env_file_absent_read_error_and_export_prefix(tmp_path, monkeypatch):
    with pytest.raises(CredentialError, match="does not exist"):
        creds.parse_env_file(tmp_path / "absent.env")

    path = tmp_path / ".env"
    path.write_text("export L2_paradex_address=0x484b\n", encoding="utf-8")
    assert creds.parse_env_file(path) == {"l2_address": "0x484b"}

    def boom(*_args, **_kwargs):
        raise OSError("permission denied")

    monkeypatch.setattr(Path, "read_text", boom)
    with pytest.raises(CredentialError, match="cannot read"):
        creds.parse_env_file(path)


def test_clear_credential_rejects_an_unknown_environment(tmp_path):
    path = tmp_path / "credentials.json"
    creds.save_credential(path, "mainnet", Credential("0x1", "0x2"))

    with pytest.raises(CredentialError, match="no 'testnet' credentials"):
        creds.clear_credential(path, "testnet")


def test_write_document_wraps_directory_creation_failures(tmp_path, monkeypatch):
    path = tmp_path / "nested" / "credentials.json"

    def boom(*_args, **_kwargs):
        raise OSError("read-only filesystem")

    monkeypatch.setattr(Path, "mkdir", boom)
    with pytest.raises(CredentialError, match="cannot create credential directory"):
        creds.save_credential(path, "mainnet", Credential("0x1", "0x2"))


def test_write_document_cleans_up_a_temporary_file_on_write_failure(
    tmp_path, monkeypatch
):
    path = tmp_path / "credentials.json"

    def boom(*_args, **_kwargs):
        raise OSError("fsync failed")

    monkeypatch.setattr(creds.os, "fsync", boom)
    with pytest.raises(CredentialError, match="cannot write"):
        creds.save_credential(path, "mainnet", Credential("0x1", "0x2"))

    assert list(tmp_path.glob(".credentials.*")) == []


def test_write_document_closes_the_fd_when_fchmod_fails(tmp_path, monkeypatch):
    path = tmp_path / "credentials.json"

    def boom(*_args, **_kwargs):
        raise OSError("chmod failed")

    monkeypatch.setattr(creds.os, "fchmod", boom)
    with pytest.raises(CredentialError, match="cannot write"):
        creds.save_credential(path, "mainnet", Credential("0x1", "0x2"))

    assert list(tmp_path.glob(".credentials.*")) == []


def test_clear_credential_tolerates_the_file_already_being_gone(tmp_path, monkeypatch):
    path = tmp_path / "credentials.json"
    creds.save_credential(path, "mainnet", Credential("0x1", "0x2"))

    def boom(*_args, **_kwargs):
        raise FileNotFoundError

    monkeypatch.setattr(Path, "unlink", boom)
    assert creds.clear_credential(path, "mainnet") is True


def test_write_document_tolerates_the_temp_file_already_being_gone(
    tmp_path, monkeypatch
):
    path = tmp_path / "credentials.json"

    def fail_fsync(*_args, **_kwargs):
        raise OSError("fsync failed")

    def fail_unlink(*_args, **_kwargs):
        raise FileNotFoundError

    monkeypatch.setattr(creds.os, "fsync", fail_fsync)
    monkeypatch.setattr(creds.os, "unlink", fail_unlink)
    with pytest.raises(CredentialError, match="cannot write"):
        creds.save_credential(path, "mainnet", Credential("0x1", "0x2"))


def test_warning_is_none_for_an_absent_file(tmp_path):
    assert creds.credential_file_warning(tmp_path / "absent.json") is None


def test_replacing_l2_address_deletes_superseded_keyring_secret(tmp_path, fake_keyring):
    """kr-2: rotating to a new l2_address removes the old keyring entry."""
    path = tmp_path / "credentials.json"
    assert creds.keyring_account("Mainnet", "0x00AbC") == "mainnet:0xabc"

    creds.save_credential(path, "mainnet", Credential("0x1", "0xaaa"))
    creds.save_credential(path, "mainnet", Credential("0x2", "0xbbb"))

    assert fake_keyring.get_password("markets.paradex", "mainnet:0x1") is None
    assert fake_keyring.get_password("markets.paradex", "mainnet:0x2") == "0xbbb"


def test_clear_removes_keyring_secret_and_file(tmp_path, fake_keyring):
    """kr-2: clear_credential and clear_all scrub keyring secrets too."""
    path = tmp_path / "credentials.json"
    creds.save_credential(path, "mainnet", Credential("0x1", "0x2"))
    creds.save_credential(path, "testnet", Credential("0x3", "0x4"))

    assert creds.clear_credential(path, "mainnet") is False
    assert fake_keyring.get_password("markets.paradex", "mainnet:0x1") is None
    assert fake_keyring.get_password("markets.paradex", "testnet:0x3") == "0x4"

    assert creds.clear_all(path) is True
    assert fake_keyring.get_password("markets.paradex", "testnet:0x3") is None
    assert not path.exists()


def test_unavailable_keyring_raises_credential_error_without_plaintext_fallback(
    tmp_path, monkeypatch
):
    """kr-3: missing/locked OS keyring always fails loudly with no plaintext fallback."""
    monkeypatch.setattr(creds, "keyring", UnavailableKeyring())

    path = tmp_path / "credentials.json"
    with pytest.raises(CredentialError, match="keyring"):
        creds.save_credential(path, "mainnet", Credential("0x1", "0x2"))
    assert not path.exists()

    path.write_text(
        json.dumps({"version": 3, "environments": {"mainnet": {"l2_address": "0x1"}}}),
        encoding="utf-8",
    )
    with pytest.raises(CredentialError, match="keyring"):
        creds.load_credential(path, "mainnet")
    with pytest.raises(CredentialError, match="keyring"):
        creds.clear_credential(path, "mainnet")
    with pytest.raises(CredentialError, match="keyring"):
        creds.clear_all(path)

    v2_path = _write_v2(tmp_path / "v2.json")
    with pytest.raises(CredentialError, match="keyring"):
        creds.migrate_store(v2_path)


def test_load_credential_fails_when_keyring_secret_is_missing(tmp_path):
    """kr-4: v3 metadata without a matching keyring secret points to auth set."""
    path = tmp_path / "credentials.json"
    path.write_text(
        json.dumps({"version": 3, "environments": {"mainnet": {"l2_address": "0x1"}}}),
        encoding="utf-8",
    )

    with pytest.raises(CredentialError, match="auth set"):
        creds.load_credential(path, "mainnet")


def test_v3_entry_rejects_plaintext_private_key_on_disk(tmp_path):
    """kr-5: refuse any v3 entry that carries a plaintext key on disk."""
    path = tmp_path / "credentials.json"
    path.write_text(
        json.dumps(
            {
                "version": 3,
                "environments": {
                    "mainnet": {"l2_address": "0x1", "l2_private_key": "0x2"}
                },
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(CredentialError, match="auth migrate"):
        creds.load_credential(path, "mainnet")


def test_load_l1_address_does_not_touch_keyring(tmp_path, monkeypatch):
    """kr-6: public L1 metadata loads even when the OS keyring is unavailable."""
    path = tmp_path / "credentials.json"
    l1 = "0x" + "a" * 40
    creds.save_credential(path, "testnet", Credential("0x1", "0x2", l1))

    monkeypatch.setattr(creds, "keyring", UnavailableKeyring())

    assert creds.load_l1_address(path, "testnet") == l1
    assert creds.load_l1_address(path, "mainnet") is None
    assert creds.load_l1_address(tmp_path / "absent.json", "testnet") is None


# ---------------------------------------------------------------------------
# Store migration: version 1 ('prod') and version 2 (plaintext) -> version 3
# ---------------------------------------------------------------------------


def _write_v1(path, environments=None):
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "environments": environments
                if environments is not None
                else {"prod": {"l2_address": "0x1", "l2_private_key": "0x2"}},
            }
        ),
        encoding="utf-8",
    )
    path.chmod(0o600)
    return path


def _write_v2(path, environments=None):
    path.write_text(
        json.dumps(
            {
                "version": 2,
                "environments": environments
                if environments is not None
                else {"mainnet": {"l2_address": "0x1", "l2_private_key": "0x2"}},
            }
        ),
        encoding="utf-8",
    )
    path.chmod(0o600)
    return path


def test_v1_and_v2_stores_are_reported_not_rewritten(tmp_path):
    """mig-1: v1 and v2 stores fail loudly naming auth migrate, and stay untouched."""
    for writer, env in ((_write_v1, "mainnet"), (_write_v2, "mainnet")):
        path = writer(tmp_path / f"{writer.__name__}.json")
        before = path.read_text(encoding="utf-8")

        with pytest.raises(CredentialError, match="auth migrate"):
            creds.load_credential(path, env)

        assert path.read_text(encoding="utf-8") == before


def test_migrate_dry_run_changes_neither_disk_nor_keyring(tmp_path, fake_keyring):
    """mig-2: --dry-run reports planned renames/moves without writing disk or keyring."""
    v1_path = _write_v1(tmp_path / "v1.json")
    v1_before = v1_path.read_text(encoding="utf-8")
    v1_report = creds.migrate_store(v1_path, dry_run=True)

    assert v1_report["status"] == "would-migrate"
    assert v1_report["changes"] == [{"from": "prod", "to": "mainnet"}]
    assert "mainnet" in v1_report["migrated_keys"]
    assert v1_path.read_text(encoding="utf-8") == v1_before
    assert fake_keyring.store == {}

    v2_path = _write_v2(tmp_path / "v2.json")
    v2_before = v2_path.read_text(encoding="utf-8")
    v2_report = creds.migrate_store(v2_path, dry_run=True)

    assert v2_report["status"] == "would-migrate"
    assert v2_report["changes"] == []
    assert "mainnet" in v2_report["migrated_keys"]
    assert v2_path.read_text(encoding="utf-8") == v2_before
    assert fake_keyring.store == {}


def test_migrate_v1_renames_prod_and_moves_keys_to_keyring(tmp_path, fake_keyring):
    """mig-3: v1 renames prod -> mainnet, moves secrets to keyring, scrubs disk."""
    l1 = "0x" + "a" * 40
    path = _write_v1(
        tmp_path / "credentials.json",
        {
            "prod": {"l2_address": "0x1", "l2_private_key": "0x2", "l1_address": l1},
            "testnet": {"l2_address": "0x3", "l2_private_key": "0x4"},
        },
    )

    report = creds.migrate_store(path)

    assert report["status"] == "migrated"
    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["version"] == 3
    assert set(document["environments"]) == {"mainnet", "testnet"}
    assert document["environments"]["mainnet"] == {
        "l2_address": "0x1",
        "l1_address": l1,
    }
    assert document["environments"]["testnet"] == {"l2_address": "0x3"}
    assert "l2_private_key" not in path.read_text(encoding="utf-8")
    assert path.stat().st_mode & 0o777 == 0o600
    assert fake_keyring.get_password("markets.paradex", "mainnet:0x1") == "0x2"
    assert fake_keyring.get_password("markets.paradex", "testnet:0x3") == "0x4"
    assert creds.load_credential(path, "mainnet") == Credential("0x1", "0x2", l1)
    assert creds.load_credential(path, "testnet") == Credential("0x3", "0x4")


def test_migrate_v2_moves_keys_to_keyring_and_scrubs_disk(tmp_path, fake_keyring):
    """mig-3: v2 moves secrets to keyring, scrubs disk, and preserves metadata."""
    l1 = "0x" + "b" * 40
    path = _write_v2(
        tmp_path / "credentials.json",
        {
            "mainnet": {
                "l2_address": "0x10",
                "l2_private_key": "0xdead",
                "l1_address": l1,
            },
            "testnet": {"l2_address": "0x20", "l2_private_key": "0xbeef"},
        },
    )

    report = creds.migrate_store(path)

    assert report["status"] == "migrated"
    assert report["changes"] == []
    assert report["migrated_keys"] == ["mainnet", "testnet"]
    raw = path.read_text(encoding="utf-8")
    document = json.loads(raw)
    assert document["version"] == 3
    assert "l2_private_key" not in raw
    assert "0xdead" not in raw and "0xbeef" not in raw
    assert path.stat().st_mode & 0o777 == 0o600
    assert creds.load_credential(path, "mainnet") == Credential("0x10", "0xdead", l1)
    assert creds.load_credential(path, "testnet") == Credential("0x20", "0xbeef")


def test_migrate_aborts_without_scrubbing_disk_when_keyring_write_fails(
    tmp_path, monkeypatch
):
    """mig-4: if keyring write or readback fails, disk file stays intact."""
    path = _write_v2(tmp_path / "credentials.json")
    before = path.read_text(encoding="utf-8")

    class ReadbackFailingKeyring(FakeKeyring):
        def get_password(self, service: str, username: str) -> str | None:
            return None

    monkeypatch.setattr(creds, "keyring", ReadbackFailingKeyring())
    with pytest.raises(CredentialError, match="verify"):
        creds.migrate_store(path)
    assert path.read_text(encoding="utf-8") == before

    class WriteFailingKeyring(FakeKeyring):
        def set_password(self, service: str, username: str, password: str) -> None:
            raise RuntimeError("locked")

    monkeypatch.setattr(creds, "keyring", WriteFailingKeyring())
    with pytest.raises(CredentialError, match="locked"):
        creds.migrate_store(path)
    assert path.read_text(encoding="utf-8") == before


def test_migrate_is_a_no_op_on_v3(tmp_path):
    """mig-5: a current v3 store is reported as current and left byte-identical."""
    path = tmp_path / "credentials.json"
    creds.save_credential(path, "mainnet", Credential("0x1", "0x2"))
    before = path.read_text(encoding="utf-8")

    report = creds.migrate_store(path)

    assert report["status"] == "current"
    assert path.read_text(encoding="utf-8") == before


def test_migrate_refuses_an_ambiguous_store(tmp_path):
    """store-5: both keys present is refused, not guessed at."""
    path = _write_v1(
        tmp_path / "credentials.json",
        {
            "prod": {"l2_address": "0x1", "l2_private_key": "0x2"},
            "mainnet": {"l2_address": "0x3", "l2_private_key": "0x4"},
        },
    )
    before = path.read_text(encoding="utf-8")

    with pytest.raises(CredentialError, match="both 'prod' and 'mainnet'"):
        creds.migrate_store(path)

    assert path.read_text(encoding="utf-8") == before


def test_migrate_bumps_a_v1_store_without_a_live_key(tmp_path):
    """A v1 store that only ever held testnet still moves to the current version."""
    path = _write_v1(
        tmp_path / "credentials.json",
        {"testnet": {"l2_address": "0x1", "l2_private_key": "0x2"}},
    )

    report = creds.migrate_store(path)

    assert report["changes"] == []
    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["version"] == creds.CREDENTIALS_VERSION


def test_migrate_reports_an_absent_file(tmp_path):
    report = creds.migrate_store(tmp_path / "absent.json")
    assert report["status"] == "absent"
