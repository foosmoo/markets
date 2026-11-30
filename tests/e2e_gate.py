"""Shared gate for the opt-in live tests.

Live tests reach real services (Paradex testnet, Binance, Yahoo/Wikipedia) and are
skipped unless ``MARKETS_E2E=1``. ``PARADEX_E2E`` stays a working alias for the
Paradex ones. Nothing here runs in the default ``make test``.
"""

from __future__ import annotations

import os

import pytest

GATE = "MARKETS_E2E"
_ALIASES = ("PARADEX_E2E",)


def enabled() -> bool:
    return os.environ.get(GATE) == "1" or any(
        os.environ.get(alias) == "1" for alias in _ALIASES
    )


LIVE = [
    pytest.mark.e2e,
    pytest.mark.skipif(not enabled(), reason=f"live test; set {GATE}=1 to run"),
]
