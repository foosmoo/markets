# risk-metric

![mature](../../../docs/assets/badges/mature.svg)

Complete scope and stable CLI: pluggable price sources, degraded-path coverage, live verification, and durable research and allocation playbooks.

Package: src/quant/risk/. Tests: tests/quant/risk/.

## Purpose

The Relative Risk Metric maps an asset's closing price (typically weekly) into a normalized $[0, 1]$ cycle score inside a dynamic logarithmic channel around its 52-week simple moving average (SMA). Readings near 0 sit near historical cycle lows, and readings near 1 sit near historical cycle highs.

The score serves three practical purposes:

- Identifying long-horizon accumulation zones (default $\le 0.24$) and distribution zones (default $\ge 0.76$).
- Comparing valuation extremes across market cycles as an asset's volatility matures.
- Sizing weekly entry or exit allocations by how deeply price penetrates an active threshold zone.

## Usage

Run the offline suite or invoke the CLI from the repository root:

```bash
make -C src/quant/risk test
.venv/bin/risk-metric --source binance --symbol BTCUSDT --anchors 2016-04-04,auto,static
.venv/bin/risk-metric --source yahoo --symbol QQQ --anchors auto --exit-threshold 0.84
.venv/bin/risk-metric --source csv --csv data/btc-weekly.csv --smoothing ema --plot risk.png
.venv/bin/risk-metric --source binance --symbol BTCUSDT --json
```

Price data is pluggable via `--source`:

| Source | Symbol form | Notes |
| --- | --- | --- |
| `tvc` (default) | INDEX:BTCUSD | TradingView MCP; deep history (2009+); needs a login |
| `binance` | BTCUSDT | public REST, no credentials; history starts August 2017 |
| `yahoo` | BTC-USD | via yfinance; deep history |
| `csv` | `--csv PATH` | requires date and close columns (optional OHLCV) |

Key CLI options:

- `--anchors`: comma-separated anchor modes to sweep. Accepts ISO dates (2016-04-04 is the Bitcoin preset), `chart-start` (first fetched bar), `auto` (trailing log-volatility scaling), and `static` (no time decay).
- `--entry-threshold` / `--exit-threshold`: trigger boundaries, defaulting to 0.24 and 0.76.
- `--smoothing` / `--smoothing-length`: optional overlay smoothing (`none` by default, or `ema` / `sma` with default length 4).
- `--interval` / `--count`: candle interval (default `1W`) and bar limit (default 1000).
- `--plot PNG`: writes a chart image with the metric series, baseline, optional smoothed line, and threshold guides.
- `--json`: prints machine-readable JSON instead of text tables.

To run opt-in live verification against external services, execute `MARKETS_E2E=1 make -C src/quant/risk e2e`.

## Model Mechanics

The metric evaluates four components over the 52-week SMA:

1. **Time-decay scaling factor:** In date-anchored mode, the scaling factor $sf$ decays with elapsed weeks $w$ from the anchor date toward a 0.30 floor:

$$
sf(w) = e^{-0.002w} + 0.30
$$

The exponent rate combines two model parameters: `decay` (-0.5) and `sensitivity` (0.004), giving $-0.5 \cdot 0.004 = -0.002$ per week. The curve starts at 1.30 at the anchor date, reaches its half-decay point of 0.80 after about 347 weeks, and approaches the 0.30 asymptote. Static mode (`static`) fixes $sf = 1.0$ on every bar.

![Exponential decay curve of sf(w) toward the 0.30 floor](../../../docs/quant/risk/assets/sf-decay-curve.png)

2. **Channel bounds, raw score, and baseline:** Date-anchored and static modes apply sqrt-damped log-power compression around the 52-week SMA, with $\text{Upper} = 4.5$ and $\text{Lower} = 0.35$:

$$
\begin{aligned}
\text{high} &= \text{SMA} \cdot \text{Upper}^{sf} \\
\text{low} &= \text{SMA} \cdot \text{Lower}^{\sqrt{sf}} \\
m &= \frac{\ln(\text{close}) - \ln(\text{low})}{\ln(\text{high}) - \ln(\text{low})}
\end{aligned}
$$

The **baseline** is the price-independent score where $\text{close} = \text{SMA}$. Raw scores are unclipped and can move below 0 or above 1 during extreme overshoots.

3. **Auto (Volatility) mode:** Selecting `auto` replaces the date anchor with a causal trailing 208-bar (minimum 52-bar) root-mean-square (RMS) of $\ln(\text{close} / \text{SMA})$. It sets symmetric bounds $\text{SMA} \cdot \exp(\pm \max(0.0001,\quad 2.35 \cdot \text{RMS}))$ and a constant 0.5 baseline for non-Bitcoin assets.

4. **Threshold-excess sizing and visual smoothing:** Signals always trigger on the raw score $m$, while optional visual smoothing defaults to EMA(4) when `--smoothing ema` is passed. Inside an entry zone, $m \le T_{\text{entry}}$, or exit zone, $m \ge T_{\text{exit}}$, normalized penetration depth $d \in [0, 1]$ drives the weekly weight percentage (with Base = 20, Exponent = 0.75, and Cutoff = 0.20):

$$
\begin{aligned}
d_{\text{entry}} &= \max\left(0,\quad \frac{T_{\text{entry}} - m}{T_{\text{entry}}}\right), \qquad
d_{\text{exit}} = \max\left(0,\quad \frac{m - T_{\text{exit}}}{1 - T_{\text{exit}}}\right) \\
\text{weight (\%)} &= \min\left(20 \cdot d^{0.75},\quad 20\right)
\end{aligned}
$$

Reported output series:

| Series | Meaning |
| --- | --- |
| Relative Risk Metric | unclipped raw cycle score $m$ |
| Baseline | price-independent score where $\text{close} = \text{SMA}$ (0.5 in `auto` mode) |
| Smoothed | optional EMA or SMA of $m$ (`--smoothing`, default length 4; off by default) |
| Entry/Exit Weight | threshold-excess allocation percentage, capped at 20% |

## Design Rationale

Four empirical findings from the calibration study shaped these mechanics:

1. **Linear ceiling decay pinched modern cycles:** Linear upper-bound scaling kept the channel ceiling above 3.15x the SMA after 2021, compressing recent Bitcoin tops and bottoms toward 0.50.
2. **Asymmetric decay followed a square-root ratio:** Across five Bitcoin cycles, log upside above the SMA decayed roughly 3.7x while log downside decayed roughly 1.9x (close to $\sqrt{3.7}$). Compressing bounds by $\text{Upper}^{sf}$ and $\text{Lower}^{\sqrt{sf}}$ tracks both sides without adding another decay dial.
3. **52-week lookback and raw triggers balanced accuracy and lag:** Extending the SMA from 40 to 52 weeks improved cross-cycle alignment while matching one calendar year on both 7-day crypto and 5-day traditional feeds. Keeping triggers on the raw score avoided missing rapid V-shaped bottoms, while EMA(4) reduced visual overlay lag compared to SMA(10).
4. **Threshold-excess depth removed the boundary cliff:** Sizing directly off the raw score jumped to 7.55% per week on the first bar touching 0.24 and drained reserves too early. Excess-depth sizing starts at 0% on the boundary and scales smoothly toward cycle extremes.

## Known Gaps and Risks

- **Upward-drift bias on secular compounders:** In `auto` mode, low-volatility assets with steady upward drift (such as SPX, QQQ, and GOLD) trade above their 52-week SMA most weeks (median score around 0.57 to 0.64). With the default 0.76 exit threshold, exits trigger more often than 0.24 entries.
- **Warm-up and history-depth sensitivity:** The 52-week SMA emits no score for the first 51 bars, and `auto` mode needs 104 bars to emit its first value and 260 bars (52 + 208) to reach full 208-bar RMS windows. Shorter feeds (such as Binance spot BTCUSDT, starting August 2017) omit earlier cycles, and `chart-start` shifts whenever `--count` changes the first fetched bar.
- **Falling-SMA cutoff in sideways drawdowns:** After a sharp decline, a falling 52-week SMA can lift the score back above 0.24 within roughly four flat weeks, halting accumulation unless price drops further.
- **Bitcoin decay-curve assumption:** Date-anchored mode assumes Bitcoin volatility continues decaying toward the 0.30 baseline floor. A structural return to higher volatility can push scores outside $[0, 1]$.
- **Stateless sizing only:** Reported weights are per-bar percentages and do not track remaining cash reserves, position sizes, fees, or execution state.

## Mitigations and Future Plans

- **Secular drift asymmetry:** Mitigated today by raising `--exit-threshold` to 0.82–0.85 on low-volatility compounders; threshold-excess weights re-anchor automatically. Drift-adjusted auto-volatility bands remain a candidate for future research rather than an active build item.
- **History depth and warm-up:** Mitigated by defaulting `--count` to 1000 bars and supporting deep-history sources (`tvc` and `yahoo`). Synthetic history backfilling is intentionally not planned, consistent with the repository rule against silent substitute data.
- **Stateful reserve accounting and execution:** Intentionally out of scope so quant/risk stays a pure, read-only analysis package. Reserve-depletion rules (Remaining Reserve vs Initial Pool) are evaluated in the [Forward Capital Allocation Playbook](../../../docs/quant/risk/v507-forward-allocation.md), while live order execution stays isolated in src/paradex_cli/.

## Related Docs

- [Empirical Tuning Study](../../../docs/quant/risk/v507-tuning-study.md) (Stages 1 to 4 parameter calibration and Auto Volatility analysis)
- [Forward Capital Allocation Playbook](../../../docs/quant/risk/v507-forward-allocation.md) (six forward market scenarios and sizing rules)
- [docs/specs/quant/risk/](../../../docs/specs/quant/risk/)
