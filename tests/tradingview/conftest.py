"""Fixtures for the tradingview tests.

The doubles live in :mod:`tests.tradingview.fakes`; this module only wires the
keyring double into pytest and provides an in-process CLI runner.
"""

from __future__ import annotations

import pytest

from tests.tradingview.fakes import FakeKeyring


@pytest.fixture
def keyring(monkeypatch: pytest.MonkeyPatch) -> FakeKeyring:
    """Replace the ``keyring`` module the auth layer uses with a fake."""
    fake = FakeKeyring()
    monkeypatch.setattr("tradingview.auth.keyring", fake)
    return fake


@pytest.fixture
def run(keyring: FakeKeyring):
    """Invoke the CLI in-process; the first argument is the server URL."""
    import tradingview.cli as cli

    def _run(url: str, *args: str) -> int:
        return cli.main(["--url", url, *args])

    return _run
