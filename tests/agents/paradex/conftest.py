"""Fixtures for paradex-agent integration tests."""

from __future__ import annotations

import pytest

from paradex import credentials as creds
from tests.paradex.fakes import FakeKeyring


@pytest.fixture(autouse=True)
def fake_keyring(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> FakeKeyring | None:
    """Isolate offline tests from the host OS keyring."""
    if request.node.get_closest_marker("e2e") is not None:
        return None
    ring = FakeKeyring()
    monkeypatch.setattr(creds, "keyring", ring, raising=False)
    return ring
