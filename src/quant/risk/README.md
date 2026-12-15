# risk-metric

![mature](../../../docs/assets/badges/mature.svg)

Complete scope and stable CLI: pluggable price sources, degraded-path coverage, live Pine script parity tests, and durable research and allocation playbooks.

Relative Risk Metric analysis. Reimplements the saved Pine script "Relative Risk Metric" (v507) as a pure function, sweeps its **anchor mode**, and reports era spread, cycle readings, and **threshold-excess entry/exit signals**. It draws the price-independent **baseline**, threshold guides, entry/exit weights, and an optional **smoothed** line. It runs offline once bars are fetched, so anchors and thresholds can be varied freely.

Package: `src/quant/risk/`. Tests: `tests/quant/risk/`.

## Model overview

Bounds around the 52-week SMA use sqrt-damped log-power compression ($\text{upper}^{sf}$ and $\text{lower}^{\sqrt{sf}}$), where $sf$ decays on elapsed weeks from a **time anchor**. Anchors accept:
- ISO dates (2016-04-04 is the BTC preset)
- `chart-start` (first bar)
- `auto` (causal sliding 208-bar RMS of $\ln(\text{close} / \text{SMA})$ for universal non-BTC scaling; on secular low-vol compounders such as SPX, QQQ, and GOLD, raise `--exit-threshold` toward 0.82–0.85 to avoid upward-drift trims)
- `static` ($sf = 1.0$)

| Line | Meaning |
| --- | --- |
| Relative Risk Metric | the raw metric ($\le 0.24$ entry, $\ge 0.76$ exit defaults) |
| Baseline | price-independent metric where $\text{price} = \text{SMA}$ (0.5 in `auto` mode) |
| Smoothed | an EMA or SMA of the metric (`--smoothing`, default EMA(4) when enabled; off by default) |
| Entry/Exit Weight | threshold-excess sizing $\min(\text{base} \cdot \text{depth}^{\text{exponent}}, \text{cutoff} \times 100)$ (20%, 0.75, 0.20) |

## Price sources

Price data is **pluggable** via `--source`:

| Source | Symbol form | Notes |
| --- | --- | --- |
| `tvc` (default) | `INDEX:BTCUSD` | TradingView MCP; deep history (2009+); needs a login |
| `binance` | `BTCUSDT` | public REST, no credentials; history starts Aug 2017 |
| `yahoo` | `BTC-USD` | via yfinance; deep history |
| `csv` | `--csv PATH` | a `date` column and a `close` (optional OHLCV) |

## Usage

```bash
make -C src/quant/risk test
.venv/bin/risk-metric --source binance --symbol BTCUSDT --anchors 2016-04-04,auto,static
.venv/bin/risk-metric --source csv --csv data/btc-weekly.csv --smoothing ema --plot risk.png
```

The metric is defined by the saved script (v507). An opt-in live test (`MARKETS_E2E=1`, `--source tvc`) pins all four series (raw metric, baseline, smoothed line, and entry/exit weights) plus Auto (Volatility) mode against it.

## Related docs

- [Empirical Tuning Study](../../../docs/quant/risk/v507-tuning-study.md) (Stages 1 to 4 parameter calibration and Auto Volatility analysis)
- [Forward Capital Allocation Playbook](../../../docs/quant/risk/v507-forward-allocation.md) (six forward market scenarios and sizing rules)
- Specs: [docs/specs/quant/risk/](../../../docs/specs/quant/risk/)
