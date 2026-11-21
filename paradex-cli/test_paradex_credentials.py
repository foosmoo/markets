import json
from pathlib import Path

import pytest

import paradex_credentials as creds
from paradex_credentials import Credential, CredentialError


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

    creds.save_credential(path, "prod", credential)

    assert creds.load_credential(path, "prod") == credential
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.parent.stat().st_mode & 0o077 == 0


def test_save_preserves_other_environments(tmp_path):
    path = tmp_path / "credentials.json"
    creds.save_credential(path, "prod", Credential("0x1", "0x2"))
    creds.save_credential(path, "testnet", Credential("0x3", "0x4"))

    assert creds.load_credential(path, "prod") == Credential("0x1", "0x2")
    assert creds.load_credential(path, "testnet") == Credential("0x3", "0x4")


def test_force_overwrites_an_invalid_file(tmp_path):
    path = tmp_path / "credentials.json"
    path.write_text("{not json", encoding="utf-8")

    with pytest.raises(CredentialError, match="not valid JSON"):
        creds.save_credential(path, "prod", Credential("0x1", "0x2"))

    creds.save_credential(path, "prod", Credential("0x1", "0x2"), force=True)
    assert creds.load_credential(path, "prod") == Credential("0x1", "0x2")


def test_clear_removes_entry_then_file(tmp_path):
    path = tmp_path / "credentials.json"
    creds.save_credential(path, "prod", Credential("0x1", "0x2"))
    creds.save_credential(path, "testnet", Credential("0x3", "0x4"))

    assert creds.clear_credential(path, "prod") is False
    assert creds.load_credential(path, "testnet") == Credential("0x3", "0x4")

    assert creds.clear_credential(path, "testnet") is True
    assert not path.exists()


def test_missing_environment_points_at_auth_set(tmp_path):
    path = tmp_path / "credentials.json"
    creds.save_credential(path, "prod", Credential("0x1", "0x2"))

    with pytest.raises(CredentialError, match="auth set"):
        creds.load_credential(path, "testnet")


def test_missing_file_is_a_clear_error(tmp_path):
    with pytest.raises(CredentialError, match="auth set"):
        creds.load_credential(tmp_path / "absent.json", "prod")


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
    creds.save_credential(path, "prod", Credential("0x1", "0x2"))
    assert creds.credential_file_warning(path) is None

    path.chmod(0o644)
    warning = creds.credential_file_warning(path)
    assert warning is not None and "chmod 600" in warning

    path.chmod(0o600)
    assert creds.credential_file_warning(path) is None


def test_written_document_shape(tmp_path):
    path = tmp_path / "credentials.json"
    creds.save_credential(path, "prod", Credential("0x1", "0x2"))

    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["version"] == creds.CREDENTIALS_VERSION
    assert document["environments"]["prod"] == {"l2_address": "0x1", "l2_private_key": "0x2"}


def test_clear_all(tmp_path):
    path = tmp_path / "credentials.json"
    creds.save_credential(path, "prod", Credential("0x1", "0x2"))
    assert creds.clear_all(path) is True
    assert creds.clear_all(path) is False


def test_file_mode(tmp_path):
    path = tmp_path / "credentials.json"
    creds.save_credential(path, "prod", Credential("0x1", "0x2"))
    assert creds.file_mode(path) == "-rw-------"
    assert creds.file_mode(tmp_path / "absent.json") is None
