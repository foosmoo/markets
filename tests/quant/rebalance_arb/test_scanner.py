from datetime import date

import numpy as np
import pandas as pd
import pytest

from quant.rebalance_arb import scanner
from quant.rebalance_arb.ndx_methodology import schedule_for
from quant.rebalance_arb.scanner import (
    ArbCandidate,
    NDXScanner,
    annualized_volatility,
    estimate_current_weights,
    modified_market_cap,
)

DEC_2026 = schedule_for(2026, 12)
LAST_REBALANCE = date(2026, 9, 18)


def make_candidate(**overrides) -> ArbCandidate:
    fields = dict(
        ticker="TEST",
        company="Test Inc.",
        current_weight=5.03,
        current_weight_is_estimate=False,
        uncapped_weight=4.80,
        projected_weight=4.80,
        last_rebalance_date=LAST_REBALANCE,
        next_rebalance_date=date(2026, 12, 18),
    )
    fields.update(overrides)
    return ArbCandidate(**fields)


def test_has_collision_logic():
    candidate = make_candidate()

    # Test collision (Dec 16 is within 5 days of Dec 18)
    candidate.next_earnings_date = date(2026, 12, 16)
    assert candidate.has_collision is True

    # Test safe window (Dec 30 is safely outside the 5-day window)
    candidate.next_earnings_date = date(2026, 12, 30)
    assert candidate.has_collision is False


def test_weight_change_and_flow_direction():
    sell = make_candidate(current_weight=5.0, projected_weight=4.2)
    buy = make_candidate(current_weight=1.0, projected_weight=1.3)
    assert sell.weight_change == pytest.approx(-0.8) and sell.expected_flow == "SELL"
    assert buy.weight_change == pytest.approx(0.3) and buy.expected_flow == "BUY"


def test_modified_market_cap_applies_low_float_cap():
    assert modified_market_cap(10.0, 1_000.0, 900.0) == 10_000.0
    assert modified_market_cap(10.0, 1_000.0, 200.0) == 6_000.0
    # Yahoo sometimes reports float above shares outstanding; ignore it rather than trust it
    assert modified_market_cap(10.0, 1_000.0, 50_000.0) == 10_000.0
    assert modified_market_cap(10.0, 1_000.0, None) == 10_000.0


def test_annualized_volatility():
    prices = pd.Series([100.0, 101.0, 99.0, 102.0, 100.5])
    expected = prices.pct_change().dropna().std() * np.sqrt(252)
    assert annualized_volatility(prices) == pytest.approx(expected)
    assert annualized_volatility(pd.Series([100.0, 101.0])) is None


def test_estimate_current_weights_uses_reported_then_spreads_remainder():
    uncapped = {"A": 0.5, "B": 0.3, "C": 0.2}
    out = estimate_current_weights({"A": 0.6, "ZZZ": 0.1}, uncapped)
    assert out["A"] == (0.6, False)
    assert out["B"][0] == pytest.approx(0.4 * 0.3 / 0.5) and out["B"][1] is True
    assert out["C"][0] == pytest.approx(0.4 * 0.2 / 0.5)
    assert "ZZZ" not in out


def test_estimate_current_weights_scales_share_class_from_reported_sibling():
    uncapped = {
        "GOOGL": 0.05,
        "GOOG": 0.04,
        "BIG": 0.20,
        **{f"S{i}": 0.71 / 71 for i in range(71)},
    }
    company_of = {"GOOGL": "Alphabet Inc.", "GOOG": "Alphabet Inc."}
    out = estimate_current_weights({"GOOGL": 0.03, "BIG": 0.10}, uncapped, company_of)

    assert out["GOOG"] == (pytest.approx(0.03 * 0.04 / 0.05), True)
    assert sum(w for w, _ in out.values()) == pytest.approx(1.0)


def test_estimated_weights_never_exceed_smallest_reported_weight():
    uncapped = {
        "A": 0.30,
        "B": 0.10,
        "C": 0.09,
        **{f"S{i}": 0.51 / 51 for i in range(51)},
    }
    out = estimate_current_weights({"A": 0.25, "B": 0.05}, uncapped)

    assert out["C"] == (pytest.approx(0.05), True)
    assert sum(w for w, _ in out.values()) == pytest.approx(1.0)


def test_api_failure_is_recorded_and_returns_none(monkeypatch):
    def boom(_ticker):
        raise RuntimeError("rate limited")

    monkeypatch.setattr(scanner.yf, "Ticker", boom)
    s = NDXScanner(DEC_2026, LAST_REBALANCE)

    assert s.get_share_data("NVDA") is None
    assert s.get_reported_qqq_weights() is None
    assert s.health.degraded
    assert s.health.failures[0] == "get_share_data(NVDA): rate limited"


def test_constituents_strip_footnotes_and_share_class_suffix(monkeypatch):
    html = """<table>
      <tr><th>Ticker</th><th>Company</th></tr>
      <tr><td>GOOGL</td><td>Alphabet Inc. (Class A)</td></tr>
      <tr><td>GOOG</td><td>Alphabet Inc. (Class C)</td></tr>
      <tr><td>AAPL[a]</td><td>Apple Inc.</td></tr>
    </table>"""

    class FakeResponse:
        text = html

        def raise_for_status(self):
            pass

    monkeypatch.setattr(scanner.requests, "get", lambda *a, **k: FakeResponse())
    df = NDXScanner(DEC_2026, LAST_REBALANCE).get_ndx_constituents()

    assert df["ticker"].tolist() == ["AAPL", "GOOG", "GOOGL"]
    assert set(df.loc[df["ticker"].str.startswith("GOOG"), "company"]) == {
        "Alphabet Inc."
    }


def test_mock_catalysts_only_when_requested():
    assert NDXScanner(DEC_2026, LAST_REBALANCE).fetch_roadmap_catalysts("MU") == []
    mocked = NDXScanner(
        DEC_2026, LAST_REBALANCE, mock_catalysts=True
    ).fetch_roadmap_catalysts("MU")
    assert mocked and all(c.startswith("[MOCK]") for c in mocked)


# Uncapped weights for the end-to-end scan; prices are 100 so shares = weight * 1e10
WEIGHTS = {
    "AAA": 0.08,
    "BBB": 0.07,
    "CCC": 0.06,
    "GOOGL": 0.03,
    "GOOG": 0.03,
    **{f"S{i:02d}": 0.73 / 20 for i in range(20)},
}


class FakeScanner(NDXScanner):
    def get_ndx_constituents(self):
        tickers = list(WEIGHTS) + ["BAD"]
        companies = [
            "Alphabet Inc." if t.startswith("GOOG") else f"{t} Corp" for t in tickers
        ]
        return pd.DataFrame({"ticker": tickers, "company": companies})

    def get_daily_prices(self, tickers, start):
        dates = pd.bdate_range(start, self.as_of)
        rng = np.random.default_rng(0)
        close = pd.DataFrame(100.0, index=dates, columns=tickers)
        adj = close * (1 + rng.normal(0, 0.01, size=close.shape)).cumprod(axis=0)
        return pd.concat({"Close": close, "Adj Close": adj}, axis=1)

    def get_share_data(self, ticker):
        if ticker == "BAD":
            self.health.record_failure(
                f"get_share_data({ticker})", "sharesOutstanding missing"
            )
            return None
        return WEIGHTS[ticker] * 1e10, None

    def get_reported_qqq_weights(self):
        return {"AAA": 0.09, "BBB": 0.07, "CCC": 0.05}

    def get_earnings_date(self, ticker):
        return date(2026, 12, 16) if ticker == "AAA" else date(2027, 1, 28)

    def get_market_expectations(self, ticker):
        return 1.23


def test_scan_market_end_to_end_with_partial_data():
    result = FakeScanner(
        DEC_2026, LAST_REBALANCE, as_of=date(2026, 11, 21)
    ).scan_market()

    assert result.health.degraded
    assert result.constituents_total == 26 and result.constituents_priced == 25
    assert result.pricing_date == date(2026, 11, 20)
    assert result.pricing_is_preliminary
    assert result.constraints_applied == []
    assert result.special_breaches == []

    by_ticker = {c.ticker: c for c in result.candidates}
    assert set(by_ticker) == {"AAA", "CCC"}
    assert result.candidates[0].ticker in {"AAA", "CCC"}

    aaa = by_ticker["AAA"]
    assert aaa.weight_change == pytest.approx(-1.0) and aaa.expected_flow == "SELL"
    assert aaa.has_collision
    assert (
        aaa.volatility_since_rebalance is not None
        and aaa.volatility_since_rebalance > 0
    )
    assert aaa.catalysts == []

    ccc = by_ticker["CCC"]
    assert ccc.weight_change == pytest.approx(1.0) and ccc.expected_flow == "BUY"
    assert not ccc.has_collision
