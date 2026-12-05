import argparse
import io
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import wraps
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import requests
import yfinance as yf

from quant.rebalance_arb.ndx_methodology import (
    RebalanceSchedule,
    WeightProjection,
    aggregate_by_company,
    cap_and_redistribute,
    next_rebalance,
    previous_rebalance,
    project_weights,
    special_rebalance_breaches,
)

WIKIPEDIA_NDX_URL = "https://en.wikipedia.org/wiki/List_of_NASDAQ-100_companies"
COLLISION_WINDOW_DAYS = 5
LOW_FLOAT_MULTIPLE = 3

MOCK_CATALYSTS = {
    "MU": ["HBM4 48GB Samples (Q4)", "GDDR7 32Gb Mass Production"],
    "AMD": ["MI350 AI Accelerator Launch (Q4)", "Zen 5 EPYC Turin Rollout"],
}


@dataclass
class DataHealth:
    """Tracks where the scan's data came from and which external calls failed."""

    sources: Dict[str, str] = field(default_factory=dict)
    failures: List[str] = field(default_factory=list)

    def record_failure(self, what: str, error: object) -> None:
        self.failures.append(f"{what}: {error}")

    @property
    def degraded(self) -> bool:
        return bool(self.failures)


def handle_api_errors(func):
    """Records external API failures on the scanner's DataHealth and returns None instead of substitute data."""

    @wraps(func)
    def wrapper(self, *args, **kwargs):
        try:
            return func(self, *args, **kwargs)
        except Exception as e:
            label = (
                f"{func.__name__}({', '.join(map(str, args))})"
                if args
                else func.__name__
            )
            print(f"[Warning] {label} failed: {e}")
            self.health.record_failure(label, e)
            return None

    return wrapper


def modified_market_cap(
    price: float, shares_outstanding: float, float_shares: Optional[float]
) -> float:
    """Price x the lesser of TSO and 3x free float. Float values above TSO are treated as unreliable and ignored."""
    shares = shares_outstanding
    if float_shares and 0 < float_shares <= shares_outstanding:
        shares = min(shares_outstanding, LOW_FLOAT_MULTIPLE * float_shares)
    return price * shares


def annualized_volatility(prices: pd.Series) -> Optional[float]:
    returns = prices.dropna().pct_change().dropna()
    if len(returns) < 2:
        return None
    return float(returns.std() * np.sqrt(252))


def estimate_current_weights(
    reported: Dict[str, float],
    uncapped: Dict[str, float],
    company_of: Optional[Dict[str, str]] = None,
) -> Dict[str, Tuple[float, bool]]:
    """
    Current index weights as (weight, is_estimate). Reported QQQ holdings are used where available.
    Unreported share classes of a reported company are scaled from their sibling by market cap.
    The remaining weight is spread across the other constituents pro rata to market cap, capped at
    the smallest reported weight because index weighting preserves rank order.
    """
    company_of = company_of or {}
    known = {t: w for t, w in reported.items() if t in uncapped}
    out = {t: (w, False) for t, w in known.items()}

    sibling_of = {company_of[t]: t for t in known if t in company_of}
    for t in uncapped:
        sibling = sibling_of.get(company_of.get(t))
        if t not in out and sibling is not None:
            out[t] = (known[sibling] * uncapped[t] / uncapped[sibling], True)

    rest = {t: w for t, w in uncapped.items() if t not in out}
    rest_target = max(0.0, 1.0 - sum(w for w, _ in out.values()))
    caps = {t: min(known.values()) for t in rest} if known else {}
    for t, w in cap_and_redistribute(rest, caps, total=rest_target).items():
        out[t] = (w, True)
    return out


@dataclass
class ArbCandidate:
    ticker: str
    company: str
    current_weight: float  # percent
    current_weight_is_estimate: bool
    uncapped_weight: float  # percent
    projected_weight: float  # percent
    last_rebalance_date: date
    next_rebalance_date: date
    next_earnings_date: Optional[date] = None
    volatility_since_rebalance: Optional[float] = None
    eps_estimate: Optional[float] = None
    catalysts: List[str] = field(default_factory=list)

    @property
    def weight_change(self) -> float:
        """Projected minus current weight, in percentage points."""
        return self.projected_weight - self.current_weight

    @property
    def expected_flow(self) -> str:
        return "BUY" if self.weight_change > 0 else "SELL"

    @property
    def has_collision(self) -> bool:
        """Flags high risk if earnings fall within a 5-day window of the rebalance execution."""
        if not self.next_earnings_date:
            return False
        delta = (self.next_earnings_date - self.next_rebalance_date).days
        return abs(delta) <= COLLISION_WINDOW_DAYS


@dataclass
class ScanResult:
    schedule: RebalanceSchedule
    last_rebalance_date: date
    as_of: date
    health: DataHealth
    constituents_total: int = 0
    constituents_priced: int = 0
    pricing_date: Optional[date] = None
    total_market_cap: float = 0.0
    constraints_applied: List[str] = field(default_factory=list)
    special_breaches: List[str] = field(default_factory=list)
    candidates: List[ArbCandidate] = field(default_factory=list)

    @property
    def pricing_is_preliminary(self) -> bool:
        return (
            self.pricing_date is None
            or self.pricing_date < self.schedule.reference_date
        )


class NDXScanner:
    def __init__(
        self,
        schedule: RebalanceSchedule,
        last_rebalance: date,
        as_of: Optional[date] = None,
        min_weight_change: float = 0.10,
        max_candidates: int = 15,
        mock_catalysts: bool = False,
    ):
        self.schedule = schedule
        self.next_rebalance = schedule.trade_date
        self.last_rebalance = last_rebalance
        self.as_of = as_of or date.today()
        self.min_weight_change = min_weight_change
        self.max_candidates = max_candidates
        self.mock_catalysts = mock_catalysts
        self.health = DataHealth()

    @handle_api_errors
    def get_ndx_constituents(self) -> pd.DataFrame:
        """Returns ticker and company name for each constituent, with share-class suffixes stripped from names."""
        # Wikipedia requires a User-Agent to prevent 403 Forbidden errors
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        }
        response = requests.get(WIKIPEDIA_NDX_URL, headers=headers, timeout=20)
        response.raise_for_status()

        for df in pd.read_html(io.StringIO(response.text)):
            cols = [str(c).lower() for c in df.columns]
            ticker_col = next(
                (df.columns[cols.index(c)] for c in ("ticker", "symbol") if c in cols),
                None,
            )
            company_col = (
                df.columns[cols.index("company")] if "company" in cols else ticker_col
            )
            if ticker_col is None:
                continue

            # Strip Wikipedia footnotes (e.g., 'AAPL[a]' -> 'AAPL') and standardize '.' to '-'
            tickers = (
                df[ticker_col]
                .astype(str)
                .str.replace(r"\[.*\]", "", regex=True)
                .str.strip()
                .str.replace(".", "-")
            )
            companies = (
                df[company_col]
                .astype(str)
                .str.replace(r"\[.*\]", "", regex=True)
                .map(lambda name: re.sub(r"\s*\(Class [A-Z]\)\s*$", "", name).strip())
            )
            out = (
                pd.DataFrame({"ticker": tickers, "company": companies})
                .sort_values("ticker")
                .reset_index(drop=True)
            )
            self.health.sources["constituents"] = f"Wikipedia ({len(out)} securities)"
            return out

        raise ValueError(
            "Could not locate a constituent table with a valid Ticker/Symbol column."
        )

    @handle_api_errors
    def get_daily_prices(self, tickers: List[str], start: date) -> pd.DataFrame:
        """Unadjusted 'Close' (for market caps) and 'Adj Close' (for volatility), columns keyed by ticker."""
        print(f"Downloading daily prices for {len(tickers)} securities...")
        df = yf.download(
            tickers,
            start=start,
            end=self.as_of + timedelta(days=1),
            auto_adjust=False,
            progress=False,
            multi_level_index=True,
        )
        if df is None or df.empty:
            raise ValueError("no price data returned")
        self.health.sources["prices"] = "yfinance daily closes"
        return df

    @handle_api_errors
    def get_share_data(self, ticker: str) -> Tuple[float, Optional[float]]:
        info = yf.Ticker(ticker).info
        shares = info.get("sharesOutstanding")
        if not shares:
            raise ValueError("sharesOutstanding missing")
        return float(shares), info.get("floatShares")

    @handle_api_errors
    def get_reported_qqq_weights(self) -> Dict[str, float]:
        """QQQ top holdings as fractions. Yahoo only exposes the top 10."""
        print("Fetching reported QQQ ETF weights...")
        top_holdings = yf.Ticker("QQQ").funds_data.top_holdings
        if top_holdings is None or top_holdings.empty:
            raise ValueError("no top holdings returned")

        # Check for both capitalization styles depending on the yfinance version
        col = next(
            (
                c
                for c in ("Holding Percent", "holdingPercent")
                if c in top_holdings.columns
            ),
            None,
        )
        if col is None:
            raise ValueError(f"unexpected columns {list(top_holdings.columns)}")

        weights = {str(t): float(w) for t, w in top_holdings[col].items()}
        self.health.sources["current weights"] = (
            f"QQQ top {len(weights)} holdings (yfinance); rest estimated"
        )
        return weights

    @handle_api_errors
    def get_earnings_date(self, ticker: str) -> Optional[date]:
        cal = yf.Ticker(ticker).calendar
        if cal and "Earnings Date" in cal:
            dates = cal["Earnings Date"]
            if isinstance(dates, list) and len(dates) > 0:
                d = dates[0]
                if isinstance(d, date):
                    return d
                return pd.to_datetime(d).date()
        return None

    @handle_api_errors
    def get_market_expectations(self, ticker: str) -> Optional[float]:
        info = yf.Ticker(ticker).info
        return info.get("forwardEps")

    def fetch_roadmap_catalysts(self, ticker: str) -> List[str]:
        """
        Qualitative roadmap extraction requires parsing recent transcripts or news.
        In a full system, you would wire this to a Tavily MCP server or LLM search.
        Until then this returns nothing unless mock catalysts are explicitly requested.
        """
        if not self.mock_catalysts:
            return []
        return [f"[MOCK] {c}" for c in MOCK_CATALYSTS.get(ticker, [])]

    def scan_market(self) -> ScanResult:
        result = ScanResult(
            schedule=self.schedule,
            last_rebalance_date=self.last_rebalance,
            as_of=self.as_of,
            health=self.health,
        )

        constituents = self.get_ndx_constituents()
        if constituents is None or constituents.empty:
            return result
        tickers = constituents["ticker"].tolist()
        company_of = dict(zip(constituents["ticker"], constituents["company"]))
        result.constituents_total = len(tickers)

        prices = self.get_daily_prices(
            tickers, self.last_rebalance - timedelta(days=10)
        )
        if prices is None:
            return result

        # Weights are set from the reference date close; before then, use the latest close as a preview
        closes = prices["Close"]
        pricing_cutoff = min(self.as_of, self.schedule.reference_date)
        closes = closes[closes.index.date <= pricing_cutoff]
        if closes.empty:
            self.health.record_failure(
                "pricing", f"no closes on or before {pricing_cutoff}"
            )
            return result
        result.pricing_date = closes.index[-1].date()
        last_close = closes.ffill().iloc[-1]

        print(f"Fetching share counts for {len(tickers)} securities...")
        security_mmc: Dict[str, float] = {}
        for ticker in tickers:
            price = last_close.get(ticker)
            if price is None or pd.isna(price):
                self.health.record_failure(f"price({ticker})", "no close available")
                continue
            share_data = self.get_share_data(ticker)
            if share_data is None:
                continue
            security_mmc[ticker] = modified_market_cap(float(price), *share_data)

        result.constituents_priced = len(security_mmc)
        result.total_market_cap = sum(security_mmc.values())
        if not security_mmc:
            return result

        projection: WeightProjection = project_weights(
            security_mmc, company_of, annual=self.schedule.is_annual
        )
        result.constraints_applied = projection.constraints_applied

        reported = self.get_reported_qqq_weights() or {}
        current = estimate_current_weights(reported, projection.uncapped, company_of)
        current_company = aggregate_by_company(
            {t: w for t, (w, _) in current.items()}, company_of
        )
        result.special_breaches = special_rebalance_breaches(current_company)

        movers = []
        for ticker, final_w in projection.final.items():
            current_w, is_estimate = current[ticker]
            change_pp = (final_w - current_w) * 100
            if abs(change_pp) >= self.min_weight_change:
                movers.append((abs(change_pp), ticker, current_w, is_estimate, final_w))
        movers.sort(reverse=True)

        adj_close = prices["Adj Close"]
        adj_close = adj_close[adj_close.index.date >= self.last_rebalance]
        for _, ticker, current_w, is_estimate, final_w in movers[: self.max_candidates]:
            candidate = ArbCandidate(
                ticker=ticker,
                company=company_of[ticker],
                current_weight=current_w * 100,
                current_weight_is_estimate=is_estimate,
                uncapped_weight=projection.uncapped[ticker] * 100,
                projected_weight=final_w * 100,
                last_rebalance_date=self.last_rebalance,
                next_rebalance_date=self.next_rebalance,
            )
            candidate.next_earnings_date = self.get_earnings_date(ticker)
            if ticker in adj_close:
                candidate.volatility_since_rebalance = annualized_volatility(
                    adj_close[ticker]
                )
            candidate.eps_estimate = self.get_market_expectations(ticker)
            candidate.catalysts = self.fetch_roadmap_catalysts(ticker)
            result.candidates.append(candidate)

        return result


def print_report(result: ScanResult) -> None:
    s = result.schedule
    print("\n" + "=" * 60)
    print("NASDAQ-100 REBALANCE ARBITRAGE SCAN RESULTS")
    print("=" * 60)
    if result.health.degraded:
        print(
            f"*** DEGRADED: {len(result.health.failures)} data failure(s); results are incomplete ***"
        )
        for failure in result.health.failures[:10]:
            print(f"  - {failure}")
        if len(result.health.failures) > 10:
            print(f"  ... and {len(result.health.failures) - 10} more")

    kind = "Annual reconstitution" if s.is_annual else "Quarterly rebalance"
    print(
        f"\n{kind}: reference {s.reference_date} | announced {s.announcement_date} (after close) "
        f"| trade {s.trade_date} (close) | effective {s.effective_date} (open)"
    )
    print(f"Last rebalance trade date: {result.last_rebalance_date}")
    pricing = f"{result.pricing_date}"
    if result.pricing_is_preliminary:
        pricing += " (PRELIMINARY: before reference date)"
    print(f"Priced as of:   {pricing}")
    print(
        f"Coverage:       {result.constituents_priced}/{result.constituents_total} securities priced "
        f"| total modified market cap ${result.total_market_cap / 1e12:,.2f}T"
    )
    for name, source in result.health.sources.items():
        print(f"Source:         {name} <- {source}")
    print(
        "Note:           Weights use Yahoo shares outstanding, not Nasdaq Index Shares, and are estimates."
    )

    print("\nConstraints applied at rebalance:")
    for line in result.constraints_applied or [
        "None; projected weights equal uncapped market-cap weights"
    ]:
        print(f"  - {line}")
    print("Special rebalance breaches (current weights):")
    for line in result.special_breaches or ["None"]:
        print(f"  - {line}")

    for c in result.candidates:
        est = " (est.)" if c.current_weight_is_estimate else ""
        vol = (
            f"{c.volatility_since_rebalance:.2%} (Ann.)"
            if c.volatility_since_rebalance is not None
            else "N/A"
        )
        eps = f"${c.eps_estimate}" if c.eps_estimate is not None else "N/A"
        print(f"\n--- {c.ticker} ({c.company}) ---")
        print(
            f"Weight:         {c.current_weight:.2f}%{est} -> {c.projected_weight:.2f}% projected "
            f"({c.weight_change:+.2f}pp, {c.expected_flow}) | uncapped {c.uncapped_weight:.2f}%"
        )
        stale = (
            " (STALE: already passed)"
            if c.next_earnings_date and c.next_earnings_date < result.as_of
            else ""
        )
        print(f"Next Earnings:  {c.next_earnings_date}{stale}")
        print(
            f"Risk Collision: {'HIGH (Overrides ETF Flow)' if c.has_collision else 'LOW (Clean Arb)'}"
        )
        print(f"Volatility:     {vol}")
        print(f"Expected EPS:   {eps}")
        print(
            f"Catalysts:      {', '.join(c.catalysts) if c.catalysts else 'None sourced'}"
        )

    if not result.candidates:
        print("\nNo candidates met the minimum weight change threshold.")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Scan Nasdaq-100 names for rebalance-driven weight changes."
    )
    parser.add_argument(
        "--as-of",
        type=date.fromisoformat,
        default=date.today(),
        help="Scan the first rebalance trading on or after this date (YYYY-MM-DD). Default: today",
    )
    parser.add_argument(
        "--min-change",
        type=float,
        default=0.10,
        help="Minimum projected weight change, in percentage points. Default: 0.10",
    )
    parser.add_argument(
        "--max-candidates",
        type=int,
        default=15,
        help="Maximum candidates to enrich and report. Default: 15",
    )
    parser.add_argument(
        "--mock-catalysts",
        action="store_true",
        help="Include placeholder catalysts, labelled [MOCK]",
    )
    args = parser.parse_args()

    schedule = next_rebalance(args.as_of)
    scanner = NDXScanner(
        schedule,
        previous_rebalance(schedule).trade_date,
        as_of=args.as_of,
        min_weight_change=args.min_change,
        max_candidates=args.max_candidates,
        mock_catalysts=args.mock_catalysts,
    )
    print_report(scanner.scan_market())


if __name__ == "__main__":
    main()
