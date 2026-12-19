"""Transport failures surface as CLI errors, with nothing rendered in their place."""

from __future__ import annotations

import httpx


def test_request_timeout_is_surfaced(sdk, run, capsys):
    """deg-api-1."""
    sdk.paradex.overrides[("GET", "markets")] = httpx.ReadTimeout("timed out")

    assert run("markets") != 0
    captured = capsys.readouterr()
    assert "BTC-USD-PERP" not in captured.out
    assert "timed out" in captured.err.lower()


def test_rate_limit_is_surfaced(sdk, run, capsys):
    """deg-api-2: the SDK turns 429 into a ValueError naming the rate limit."""
    sdk.paradex.overrides[("GET", "markets")] = httpx.Response(
        429, json={"error": "RATE_LIMIT", "message": "slow down", "data": None}
    )

    assert run("markets") != 0
    captured = capsys.readouterr()
    assert "BTC-USD-PERP" not in captured.out
    assert "rate limit" in captured.err.lower()
