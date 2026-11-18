import pytest
from datetime import date
from scanner import ArbCandidate, NDXScanner

def test_has_collision_logic():
    candidate = ArbCandidate(
        ticker="TEST",
        current_weight=5.03,
        raw_weight=2.80,
        last_rebalance_date=date(2026, 9, 18),
        next_rebalance_date=date(2026, 12, 18)
    )
    
    # Test collision (Dec 16 is within 5 days of Dec 18)
    candidate.next_earnings_date = date(2026, 12, 16)
    assert candidate.has_collision is True
    
    # Test safe window (Dec 30 is safely outside the 5-day window)
    candidate.next_earnings_date = date(2026, 12, 30)
    assert candidate.has_collision is False

def test_ndx_scanner_mock_fallbacks():
    scanner = NDXScanner(date(2026, 9, 18), date(2026, 12, 18))
    tickers = scanner.get_ndx_tickers()
    assert isinstance(tickers, list)
    assert len(tickers) > 0

    weights = scanner.get_current_qqq_weights()
    assert isinstance(weights, dict)
    assert "NVDA" in weights
