"""Environment vocabulary: mainnet | testnet | nightly.

Paradex is an API where "prod" reads naturally, but its L1 is Ethereum, which
says mainnet and testnet. The tool settles on mainnet and translates for the SDK
(see paradex_client.sdk_env). These tests pin the vocabulary and the refusal to
answer to the old name.
"""

import pytest

from paradex_cli import cli
from paradex_cli import credentials as creds
from paradex_cli.credentials import (
    Credential,
    CredentialError,
    DEFAULT_ENV,
    VALID_ENVIRONMENTS,
)


def test_mainnet_is_the_environment_name(monkeypatch):
    """env-1: --env mainnet is accepted and is the value on the context."""
    args = cli.build_parser().parse_args(["--env", "mainnet", "account"])
    assert args.env == "mainnet"


def test_default_environment_is_mainnet(monkeypatch):
    """env-2: with nothing configured, the default is mainnet."""
    monkeypatch.delenv("PARADEX_ENV", raising=False)

    assert DEFAULT_ENV == "mainnet"
    assert cli.resolve_env() == "mainnet"


def test_paradex_env_selects_the_environment(monkeypatch):
    """env-3: PARADEX_ENV drives the default, and --env still wins."""
    monkeypatch.setenv("PARADEX_ENV", "mainnet")
    assert cli.resolve_env() == "mainnet"

    monkeypatch.setenv("PARADEX_ENV", "testnet")
    assert cli.resolve_env() == "testnet"
    assert cli.resolve_env("nightly") == "nightly"


def test_prod_is_rejected_with_a_pointer_to_mainnet(capsys):
    """env-4: the old name fails helpfully rather than silently aliasing."""
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["--env", "prod", "account"])

    err = capsys.readouterr().err
    assert "prod" in err and "mainnet" in err


def test_invalid_paradex_env_is_an_error_not_a_default(monkeypatch):
    """env-5: an unusable PARADEX_ENV must not be replaced by the default."""
    monkeypatch.setenv("PARADEX_ENV", "prod")
    with pytest.raises(CredentialError, match="mainnet"):
        cli.resolve_env()

    monkeypatch.setenv("PARADEX_ENV", "staging")
    with pytest.raises(CredentialError, match="unknown environment"):
        cli.resolve_env()


def test_testnet_and_nightly_are_unchanged():
    """env-6: only the live environment is renamed."""
    assert set(VALID_ENVIRONMENTS) == {"mainnet", "testnet", "nightly"}

    for name in ("testnet", "nightly"):
        args = cli.build_parser().parse_args(["--env", name, "account"])
        assert args.env == name


def test_normalise_env_trims_and_lowercases():
    assert creds.normalise_env("  MAINNET ") == "mainnet"
    assert creds.normalise_env("testnet") == "testnet"


def test_main_builds_the_context_from_the_resolved_environment(
    tmp_path, monkeypatch, capsys
):
    """The resolution is wired into main, not just available as a helper."""
    path = tmp_path / "credentials.json"
    creds.save_credential(path, "testnet", Credential("0xabc", "0xdef"))
    monkeypatch.setenv("PARADEX_ENV", "testnet")

    rc = cli.main(["--credentials", str(path), "auth", "status"])

    assert rc == 0
    assert "environment:    testnet" in capsys.readouterr().out
