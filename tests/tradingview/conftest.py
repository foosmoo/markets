"""Fixtures for the tradingview tests.

The doubles live in :mod:`tests.tradingview.fakes`; this module wires the keyring
double and an isolated call-ledger state directory into pytest, and provides an
in-process CLI runner.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.tradingview.fakes import FakeKeyring


@pytest.fixture
def keyring(monkeypatch: pytest.MonkeyPatch) -> FakeKeyring:
    """Replace the ``keyring`` module the auth layer uses with a fake."""
    fake = FakeKeyring()
    monkeypatch.setattr("tradingview.auth.keyring", fake)
    return fake


@pytest.fixture
def state(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Point the call ledger at a temp directory, so no test writes the real one."""
    path = tmp_path / "state"
    monkeypatch.setenv("TRADINGVIEW_STATE_DIR", str(path))
    return path


@pytest.fixture
def answers(monkeypatch: pytest.MonkeyPatch):
    """Present a TTY and answer the budget prompts from a script."""
    import sys

    class _Tty:
        def isatty(self) -> bool:
            return True

    def _answers(*lines: str):
        queue = iter(lines)
        monkeypatch.setattr(sys, "stdin", _Tty())
        monkeypatch.setattr("builtins.input", lambda prompt="": next(queue))

    return _answers


@pytest.fixture
def run(keyring: FakeKeyring, state: Path):
    """Invoke the CLI in-process; the first argument is the server URL."""
    import tradingview.cli as cli

    def _run(url: str, *args: str) -> int:
        return cli.main(["--url", url, *args])

    return _run
