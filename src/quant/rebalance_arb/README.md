# rebalance-arb

![ideation](../../../docs/assets/badges/ideation.svg)

Barebones proof of concept: uses Yahoo share estimates and QQQ top-10 weights rather than official Nasdaq Index Shares; scanner and output format are still tentative.

Projects Nasdaq-100 weights at the next quarterly rebalance. Flags names with large expected index flows and earnings collisions around the trade date.

Package: `src/quant/rebalance_arb/`. Tests: `tests/quant/rebalance_arb/`.

```bash
# from the repository root
make install
make -C src/quant/rebalance_arb test
make -C src/quant/rebalance_arb run
```

## Options

Pass options via `.venv/bin/rebalance-arb ...` or `python -m quant.rebalance_arb ...`:

- `--as-of YYYY-MM-DD`: scan the first rebalance trading on or after this date (default: today).
- `--min-change 0.10`: minimum projected weight change, in percentage points.
- `--max-candidates 15`: cap how many names are enriched with earnings, volatility, and EPS.
- `--mock-catalysts`: include placeholder catalysts, labelled `[MOCK]`.

## How it works

- Rebalance dates come from the NYSE calendar (`exchange_calendars`). The reference date is the last trading day of Feb, May, Aug, or Nov. The trade date is the close before the third-Friday effective date.
- Projected weights apply the [NDX methodology](https://indexes.nasdaqomx.com/docs/methodology_NDX.pdf) to `price * min(shares outstanding, 3 * float)`. Every quarter applies company-level 24%/20% and 4.5%/48%/40% constraints (share classes combined). December also applies security-level 15%/14% and top-5 40%/38.5% constraints.
- Before the reference date, prices are the latest close and the report is marked `PRELIMINARY`.

## Limitations

- Shares come from Yahoo, not Nasdaq's published Index Shares. All weights are estimates.
- Current weights are QQQ's reported top 10 holdings. The rest are estimated (`est.`) and capped at the smallest reported weight.
- Any failed data fetch marks the report `DEGRADED` and lists the failures. No substitute data is used.

## Related docs

- Runbook: [`docs/runbooks/rebalance-arb-e2e.md`](../../../docs/runbooks/rebalance-arb-e2e.md)
