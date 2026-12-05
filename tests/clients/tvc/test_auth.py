"""Token storage: keyring-only, never plaintext on disk, and the no-backend path."""

from __future__ import annotations

import httpx
import pytest

from clients.tvc.auth import (
    KeyringTokenStorage,
    KeyringUnavailable,
    login,
)
from tests.clients.tvc.fakes import (
    ACCESS_TOKEN,
    FakeAuthServer,
    FakeKeyring,
    UnavailableKeyring,
)


def _auto_authorize(url: str) -> None:
    """Stand in for the browser: fetch the authorization URL and follow the redirect."""
    httpx.get(url, follow_redirects=True, timeout=10)


def test_tokens_are_stored_in_the_keyring(keyring: FakeKeyring) -> None:
    with FakeAuthServer() as server:
        login(
            server.resource_url,
            storage=KeyringTokenStorage(server.resource_url),
            open_url=_auto_authorize,
            timeout=10,
        )
    blobs = keyring.token_blobs()
    assert blobs, "no tokens were written to the keyring"
    assert ACCESS_TOKEN in blobs[0]


def test_no_token_material_hits_disk(
    keyring: FakeKeyring, monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    with FakeAuthServer() as server:
        login(
            server.resource_url,
            storage=KeyringTokenStorage(server.resource_url),
            open_url=_auto_authorize,
            timeout=10,
        )
    leaked = [
        path
        for path in tmp_path.rglob("*")
        if path.is_file() and ACCESS_TOKEN in path.read_text(errors="ignore")
    ]
    assert leaked == [], f"token material written to disk: {leaked}"


def test_unavailable_keyring_refuses_and_stores_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    disarmed = UnavailableKeyring()
    monkeypatch.setattr("clients.tvc.auth.keyring", disarmed)
    monkeypatch.setenv("HOME", str(tmp_path))
    with FakeAuthServer() as server:
        with pytest.raises(KeyringUnavailable):
            login(server.resource_url, open_url=_auto_authorize, timeout=5)
    assert list(tmp_path.rglob("*")) == [] or all(
        p.is_dir() for p in tmp_path.rglob("*")
    ), "a fallback store was created"
