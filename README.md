# markets

Two standalone Python 3.14 scripts. Each project has its own virtualenv; create it with `make install` inside that directory.

## rebalance-arb

Projects Nasdaq-100 weights at the next quarterly rebalance and flags names with large expected index flows, plus earnings collisions around the trade date.

```bash
cd rebalance-arb
make install
make test
make run
```

`scanner.py` options (pass via `.venv/bin/python scanner.py ...`):

- `--as-of YYYY-MM-DD` scans the first rebalance trading on or after this date (default: today)
- `--min-change 0.10` sets the minimum projected weight change, in percentage points
- `--max-candidates 15` caps how many names are enriched with earnings, volatility and EPS
- `--mock-catalysts` includes placeholder catalysts, labelled `[MOCK]`

How it works:

- Rebalance dates come from the NYSE calendar (`exchange_calendars`): reference date is the last trading day of Feb/May/Aug/Nov, trade date is the close before the third-Friday effective date.
- Projected weights apply the [NDX methodology](https://indexes.nasdaqomx.com/docs/methodology_NDX.pdf) to each security's price x min(shares outstanding, 3x float): company-level 24%/20% and 4.5%/48%/40% constraints every quarter (share classes combined), plus security-level 15%/14% and top-5 40%/38.5% constraints in December.
- Before the reference date, prices are the latest close and the report is marked PRELIMINARY.

Limitations:

- Shares come from Yahoo, not Nasdaq's published Index Shares, so all weights are estimates.
- Current weights are QQQ's reported top 10 holdings; the rest are estimated (`est.`) and capped at the smallest reported weight.
- Any failed data fetch marks the report DEGRADED and lists the failures; no substitute data is used.

## ibit_intraday_btc_proxy

Slices Binance BTCUSDT 5-minute klines into US, APAC, London, and CME fixing sessions. Downloaded klines (monthly gzipped CSVs) and run snapshots land in `data/`, which is gitignored.

```bash
cd ibit_intraday_btc_proxy
make install
make test
make run
```

Only NYSE sessions appear in the daily table: holidays are skipped, 13:00 early closes shorten US_RTH, and each overnight gap runs from the previous NYSE session's close. If that session's klines are incomplete the gap is left blank.
