"""A failed constituents fetch degrades the scan; it does not invent data."""

from __future__ import annotations

from datetime import date

from quant.rebalance_arb import scanner
from quant.rebalance_arb.ndx_methodology import schedule_for

DEC_2026 = schedule_for(2026, 12)
LAST_REBALANCE = date(2026, 9, 18)


def test_scan_market_is_degraded_when_constituents_fail(monkeypatch):
    """deg-rb-1."""

    def boom(*_args, **_kwargs):
        raise RuntimeError("wikipedia unavailable")

    monkeypatch.setattr(scanner.requests, "get", boom)
    s = scanner.NDXScanner(DEC_2026, LAST_REBALANCE)

    result = s.scan_market()

    assert s.health.degraded
    assert result.constituents_total == 0
    assert not result.candidates
