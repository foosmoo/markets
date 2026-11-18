import yfinance as yf
import pandas as pd
import numpy as np
import requests
import io
from datetime import date
from dataclasses import dataclass, field
from typing import List, Optional, Dict
from functools import wraps


def handle_api_errors(default_return=None):
    """Decorator to gracefully handle external API rate limits or missing data."""
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            try:
                return func(*args, **kwargs)
            except Exception as e:
                print(f"[Warning] {func.__name__} failed: {e}")
                return default_return
        return wrapper
    return decorator


@dataclass
class ArbCandidate:
    ticker: str
    current_weight: float
    raw_weight: float
    last_rebalance_date: date
    next_rebalance_date: date
    next_earnings_date: Optional[date] = None
    volatility_since_rebalance: float = 0.0
    eps_estimate: Optional[float] = None
    catalysts: List[str] = field(default_factory=list)

    @property
    def has_collision(self) -> bool:
        """Flags high risk if earnings fall within a 5-day window of the rebalance execution."""
        if not self.next_earnings_date:
            return False
        delta = (self.next_earnings_date - self.next_rebalance_date).days
        return abs(delta) <= 5


class NDXScanner:
    def __init__(self, last_rebalance: date, next_rebalance: date):
        self.last_rebalance = last_rebalance
        self.next_rebalance = next_rebalance

    @handle_api_errors(default_return=["NVDA", "AAPL", "MSFT", "GOOGL", "AMZN", "META", "AVGO", "TSLA", "MU", "AMD"])
    def get_ndx_tickers(self) -> List[str]:
        url = 'https://en.wikipedia.org/wiki/List_of_NASDAQ-100_companies'
        # Wikipedia requires a User-Agent to prevent 403 Forbidden errors
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
        }

        response = requests.get(url, headers=headers)
        response.raise_for_status()

        # Read all tables from the raw HTML
        tables = pd.read_html(io.StringIO(response.text))

        for df in tables:
            # Lowercase columns to catch variations like "Ticker", "TICKER", "Symbol"
            cols = [str(c).lower() for c in df.columns]

            ticker_col = None
            if 'ticker' in cols:
                ticker_col = df.columns[cols.index('ticker')]
            elif 'symbol' in cols:
                ticker_col = df.columns[cols.index('symbol')]

            if ticker_col is not None:
                # Extract tickers and strip Wikipedia footnotes (e.g., 'AAPL[a]' -> 'AAPL')
                tickers = df[ticker_col].astype(str).str.replace(
                    r'\[.*\]', '', regex=True).tolist()

                # Standardize format (some APIs prefer '-' over '.', though NDX usually doesn't have these)
                tickers = [t.replace('.', '-') for t in tickers]
                return sorted(tickers)

        raise ValueError(
            "Could not locate a constituent table with a valid Ticker/Symbol column.")

    @handle_api_errors(default_return={"NVDA": 8.35, "AAPL": 7.36, "MSFT": 5.77, "MU": 5.03, "AMZN": 4.07})
    def get_current_qqq_weights(self) -> Dict[str, float]:
        """Retrieves the active ETF capped weights via yfinance funds_data."""
        print("Fetching current QQQ ETF weights...")
        qqq = yf.Ticker("QQQ")
        top_holdings = qqq.funds_data.top_holdings

        if top_holdings is not None and not top_holdings.empty:
            # Check for both capitalization styles depending on the yfinance version
            if 'Holding Percent' in top_holdings.columns:
                weights = top_holdings['Holding Percent'].to_dict()
            elif 'holdingPercent' in top_holdings.columns:
                weights = top_holdings['holdingPercent'].to_dict()
            else:
                weights = {}

            if weights:
                return {str(ticker): float(weight) * 100 for ticker, weight in weights.items()}

        return {"NVDA": 8.35, "AAPL": 7.36, "MSFT": 5.77, "MU": 5.03, "AMZN": 4.07}

    @handle_api_errors(default_return=None)
    def get_earnings_date(self, ticker: str) -> Optional[date]:
        cal = yf.Ticker(ticker).calendar
        if cal and 'Earnings Date' in cal:
            dates = cal['Earnings Date']
            if isinstance(dates, list) and len(dates) > 0:
                d = dates[0]
                if isinstance(d, date):
                    return d
                return pd.to_datetime(d).date()
        return None

    @handle_api_errors(default_return=0.0)
    def calculate_volatility(self, ticker: str) -> float:
        df = yf.download(ticker, start=self.last_rebalance, progress=False)
        if df.empty:
            return 0.0
        # Calculate annualized volatility of daily returns since the last rebalance
        df['Returns'] = df['Close'].pct_change()
        std_val = df['Returns'].std()
        if pd.isna(std_val):
            return 0.0
        return float(std_val * np.sqrt(252))

    @handle_api_errors(default_return=None)
    def get_market_expectations(self, ticker: str) -> Optional[float]:
        info = yf.Ticker(ticker).info
        return info.get('forwardEps')

    def fetch_roadmap_catalysts(self, ticker: str) -> List[str]:
        """
        Qualitative roadmap extraction requires parsing recent transcripts or news. 
        In a full system, you would wire this to a Tavily MCP server or LLM search.
        """
        mock_db = {
            "MU": ["HBM4 48GB Samples (Q4)", "GDDR7 32Gb Mass Production"],
            "AMD": ["MI350 AI Accelerator Launch (Q4)", "Zen 5 EPYC Turin Rollout"],
        }
        return mock_db.get(ticker, ["No significant short-term hardware catalysts extracted."])

    def scan_market(self):
        tickers = self.get_ndx_tickers()
        current_weights = self.get_current_qqq_weights()

        print("Calculating raw market caps to find weighting anomalies...")
        market_caps = {}

        # To avoid hitting Yahoo Finance rate limits with 100 sequential requests,
        # we filter down to just the companies floating near or above the target cap.
        for ticker in tickers:
            if ticker in current_weights and current_weights[ticker] > 4.0:
                try:
                    mc = yf.Ticker(ticker).info.get('marketCap', 0)
                    if mc and mc > 0:
                        market_caps[ticker] = mc
                except:
                    pass

        # In production, sum the exact market caps of all 100 returned tickers.
        # Hardcoded to current $43.5T baseline for this execution window.
        total_market_cap = 43.5e12

        candidates = []
        for ticker, mc in market_caps.items():
            raw_weight = (mc / total_market_cap) * 100
            capped_weight = current_weights.get(ticker, 0.0)

            # THE CORE ARB LOGIC:
            # If a company is floating >4.5% in the ETF, but its raw market cap is natively smaller,
            # it guarantees a forced algorithmic sell-down at the next rebalance.
            if capped_weight > 4.5 and raw_weight < 4.5:
                print(
                    f"-> Found anomaly: {ticker} (ETF: {capped_weight:.2f}% | Raw: {raw_weight:.2f}%)")

                candidate = ArbCandidate(
                    ticker=ticker,
                    current_weight=capped_weight,
                    raw_weight=raw_weight,
                    last_rebalance_date=self.last_rebalance,
                    next_rebalance_date=self.next_rebalance
                )

                candidate.next_earnings_date = self.get_earnings_date(ticker)
                candidate.volatility_since_rebalance = self.calculate_volatility(
                    ticker)
                candidate.eps_estimate = self.get_market_expectations(ticker)
                candidate.catalysts = self.fetch_roadmap_catalysts(ticker)

                candidates.append(candidate)

        return candidates


if __name__ == "__main__":
    # Initialize the scanner for the current active quarter
    scanner = NDXScanner(date(2026, 9, 18), date(2026, 12, 18))
    results = scanner.scan_market()

    print("\n" + "="*60)
    print("NASDAQ-100 REBALANCE ARBITRAGE SCAN RESULTS")
    print("="*60)
    for c in results:
        print(f"\n--- {c.ticker} Arbitrage Analysis ---")
        print(
            f"Weight Delta:   {c.current_weight:.2f}% (Cap) vs {c.raw_weight:.2f}% (Raw)")
        print(f"Next Earnings:  {c.next_earnings_date}")
        print(
            f"Risk Collision: {'HIGH (Overrides ETF Flow)' if c.has_collision else 'LOW (Clean Arb)'}")
        print(f"Volatility:     {c.volatility_since_rebalance:.2%} (Ann.)")
        print(f"Expected EPS:   ${c.eps_estimate}")
        print(f"Catalysts:      {', '.join(c.catalysts)}")
