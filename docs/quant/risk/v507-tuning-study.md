# Empirical Tuning Study

This study documents the four-stage empirical tuning of version 507 of the Relative Risk Metric. All primary tests use 889 closed weekly Bitcoin candles (`INDEX:BTCUSD`, 2009-10-05 to 2026-11-30), cross-checked against Ethereum (`KRAKEN:ETHUSD`), Nasdaq-100 (`NASDAQ:QQQ`), the S&P 500 (`SP:SPX`), and Gold (`TVC:GOLD`).

- **Implementation specification:** [Relative Risk Metric v507 Spec](../../specs/quant/risk/risk-metric-v507.md)
- **Forward capital allocation analysis:** [Forward Capital Allocation Playbook](./v507-forward-allocation.md)

## Core Concepts

The indicator maps a weekly closing price into a normalized score from 0.0 (channel floor) to 1.0 (channel ceiling):

- **Simple Moving Average (SMA):** The arithmetic mean of the trailing N weekly closing prices (52 weeks in version 507).
- **Channel bounds (Upper and Lower):** Multiples above and below the moving average that define the 1.0 ceiling and 0.0 floor.
- **Scaling factor and anchor date:** A time-decay multiplier that shrinks the channel bounds as elapsed weeks increase after an anchor date (2016-04-04 for Bitcoin). When static mode is selected, the scaling factor equals 1.0 on every bar.
- **Baseline:** The price-independent score where the closing price equals the moving average (`close = SMA`).
- **Penetration depth:** How far an active reading extends past its trigger boundary, scaled from 0.0 at the threshold (0.24 or 0.76) to 1.0 at the channel edge (0.0 or 1.0).

## Parameter Changes in Version 507

| Parameter | Version 506 | Version 507 | Purpose |
| --- | --- | --- | --- |
| Upper bound formula | $\text{SMA} \cdot \text{Upper} \cdot sf$ | $\text{SMA} \cdot \text{Upper}^{sf}$ | Matches log-space exponential cycle compression. |
| Lower bound formula | $\text{SMA} \cdot \text{Lower}$ (static) | $\text{SMA} \cdot \text{Lower}^{\sqrt{sf}}$ | Tracks observed slower downside decay without extra dials. |
| SMA length | 40 weeks | 52 weeks | Improves cross-cycle score and matches one calendar year. |
| Decay / Baseline control | -0.8 / 0.90 | -0.5 / 0.30 (sensitivity 0.004) | Prevents the ceiling from freezing too high after 2021. |
| Upper / Lower multiples | 3.5 / 0.25 | 4.5 / 0.35 | Re-centers historical cycle tops and bottoms across $[0, 1]$. |
| Volatility auto-scaling | Not available | Auto (Volatility) (`anchor="auto"`) | Derives channel width from trailing log-deviation volatility. |
| Visual smoothing | SMA(10) (off by default) | EMA(4) (off by default) | Cuts turning-point lag while triggers stay on the raw score. |
| Entry / Exit thresholds | $\le 0.30$ / $\ge 0.60$ | $\le 0.24$ / $\ge 0.76$ | Aligns symmetric buy and sell zones to the re-expanded curve. |
| Entry / Exit weighting | $\min(15 \cdot m^{2.5},\, 35)$ on raw score | $\min(20 \cdot d^{0.75},\, 20)$ on excess depth | Removes the 7.55% boundary cliff and saves cash for cycle lows. |

Here $sf$ is the scaling factor, $m$ is the raw metric, and $d$ is penetration depth.

## Stage 1: Cycle Compression and Anchor Date

Under version 506 defaults (40-week SMA, Upper = 3.5, Lower = 0.25, Baseline control = 0.90, static lower bound), Bitcoin peaks and lows pinched steadily toward the center over successive four-year cycles:

| Cycle Turn | Weekly Close | v506 Score | v506 Baseline | Diff¹ |
| --- | ---: | ---: | ---: | ---: |
| 2011-06-06 High | \$18.55 | 0.954 | 0.366 | +0.588 |
| 2011-11-14 Low | \$2.20 | 0.071 | 0.372 | -0.301 |
| 2013-11-25 High | \$1,004 | 0.899 | 0.395 | +0.503 |
| 2015-01-12 Low | \$211 | 0.183 | 0.408 | -0.226 |
| 2017-12-11 High | \$19,128 | 0.914 | 0.441 | +0.473 |
| 2018-12-10 Low | \$3,193 | 0.206 | 0.452 | -0.246 |
| 2021-11-08 High | \$65,502 | 0.582 | 0.479 | +0.103 |
| 2022-11-14 Low | \$16,255 | 0.303 | 0.487 | -0.184 |
| 2025-09-29 High | \$123,532 | 0.574 | 0.506 | +0.068 |
| 2026-11-30 Low | \$46,378 | 0.354 | 0.512 | -0.159 |

¹ Version 506 score minus baseline.

Four findings came out of Stage 1:

1. **Threshold changes alone broke earlier cycles.** Raising the version 506 entry cutoff to <= 0.37 restored modern entries, but cut historical entry precision from 87% down to 65%.
2. **Ceiling drift caused the pinch.** Version 506 kept the upper bound above 3.15x the moving average ($3.5 \times 0.90$), while Bitcoin's actual bull peaks compressed from +2.38 log units above the SMA in 2011 down to +0.65 in 2024 and 2025.
3. **The 2016-04-04 anchor remained balanced.** Sweeping anchors from 2012 to 2018 showed 2016-04-04 kept low dispersion across both peaks (0.091) and lows (0.089), compared to static mode (0.230 peak dispersion).
4. **Static Bitcoin bounds pinched other assets.** Applied to equities and commodities, version 506 static bounds trapped QQQ (0.10 span), SPX (0.06 span), and GOLD (0.07 span) near 0.50 with almost no triggers.

## Stage 2: Channel Bounds and Volatility Mode

Measuring realized log extremes ($\ln(\text{Close} / \text{SMA})$) across all five Bitcoin cycles exposed a structural asymmetry: upside extremes decayed by roughly 3.7x (+2.38 to +0.65), while downside extremes decayed by roughly 1.9x (-1.12 to -0.43 through -0.54). Because 1.9 is close to $\sqrt{3.7}$, scaling the upper bound by $sf$ and the lower bound by $\sqrt{sf}$ models both sides without adding a separate decay dial.

Stage 2 scored candidate bound formulas using a weighted blend of [0, 1] curve stationarity (45%) and fixed-threshold cycle alignment (55%):

| Channel Formula | Score¹ | Bull Peaks² | Bear Lows³ | Active Span⁴ | Drift⁵ | Best Thresholds⁶ |
| --- | ---: | --- | --- | ---: | ---: | --- |
| v506 Linear Upper | 0.643 | 0.99 0.94 0.91 0.86 0.73 (0.09) | 0.07 0.18 0.21 0.21 0.35 (0.09) | 0.28 | 0.15 | <= 0.36 (4/5, 0.76) / >= 0.60 (5/5, 0.62) |
| Retuned Linear Upperᵃ | 0.740 | 0.90 0.88 0.96 0.99 0.86 (0.05) | -0.04 0.07 0.09 0.09 0.30 (0.11) | 0.42 | 0.31 | <= 0.32 (4/5, 0.67) / >= 0.74 (5/5, 1.05) |
| Symmetric Log-Powerᵇ | 0.723 | 0.90 0.91 1.00 1.00 0.84 (0.06) | 0.30 0.31 0.22 0.12 0.24 (0.07) | 0.40 | 0.00 | <= 0.38 (4/5, 3.18) / >= 0.84 (4/5, 1.08) |
| Equal-Exponent Log-Powerᶜ | 0.784 | 0.91 0.91 0.99 0.98 0.81 (0.07) | 0.18 0.20 0.11 0.00 0.12 (0.07) | 0.45 | 0.00 | <= 0.26 (4/5, 3.90) / >= 0.82 (4/5, 0.82) |
| Sqrt-Damped Log-Powerᵈ | 0.786 | 0.85 0.86 0.99 1.02 0.87 (0.07) | 0.08 0.14 0.10 0.03 0.20 (0.06) | 0.46 | 0.19 | <= 0.22 (4/5, 1.33) / >= 0.72 (5/5, 0.98) |

ᵃ $\text{Upper} = 4.5,\; \text{Lower} = 0.38$.
ᵇ $\text{Lower} = 1 / \text{Upper}$.
ᶜ $\text{Upper}^{sf},\; \text{Lower}^{sf}$.
ᵈ $\text{Upper}^{sf},\; \text{Lower}^{\sqrt{sf}}$.
¹ Combined score (45% curve stationarity, 55% cycle alignment).
² Bull peak scores for 2011, 2013, 2017, 2021, and 2025, with (standard deviation).
³ Bear low scores for 2011, 2015, 2018, 2022, and 2026, with (standard deviation).
⁴ 10th to 90th percentile score range in 2022–2026.
⁵ Total baseline drift across history.
⁶ Best fixed entry/exit thresholds, with (cycles triggered, Late/Early trigger ratio comparing 2018–2026 vs 2010–2017).

The **Sqrt-Damped Log-Power** model ($\text{Upper}^{sf}$ and $\text{Lower}^{\sqrt{sf}}$) won for two reasons:
- **Re-expands active range:** The 2022–2026 span grew by 67% (from 0.28 to 0.46).
- **Avoids late-cycle clustering:** Equal-exponent shrinking ($\text{Lower}^{sf}$) gave a 3.90 Late/Early bias because modern bear bottoms compressed below 0.00. Sqrt-damping brought Late/Early balance close to 1.0 and cut bear-trough dispersion to 0.06.

### Universal Auto (Volatility) Mode

For assets other than Bitcoin, `anchor="auto"` computes a causal trailing 208-week root-mean-square (RMS, minimum 52-week warm-up) of $\ln(\text{close} / \text{SMA})$ and sets symmetric bounds around the moving average:

$$
\begin{aligned}
\text{half-band} &= \max\!\left(0.0001,\; 2.35 \cdot \text{RMS}\!\left(\ln\frac{\text{close}}{\text{SMA}}\right)\right) \\
\text{upper} &= \text{SMA} \cdot \exp(+\text{half-band}) \\
\text{lower} &= \text{SMA} \cdot \exp(-\text{half-band}) \\
\text{baseline} &= 0.5
\end{aligned}
$$

Tested with a 52-week SMA and fixed 0.25 / 0.75 boundary checks across non-BTC markets:

| Asset | v506 Static¹ | v507 Auto-Vol² | Entry Freq³ | Exit Freq⁴ |
| --- | --- | --- | --- | --- |
| `KRAKEN:ETHUSD` | 0.31 to 0.72 (0.41, chart-start) | 0.27 to 0.71 (0.43) | 6.3% (0.663) | 6.7% (0.821) |
| `NASDAQ:QQQ` | 0.48 to 0.58 (0.10) | 0.32 to 0.78 (0.47) | 6.5% (0.696) | 16.6% (0.620) |
| `SP:SPX` | 0.50 to 0.57 (0.06) | 0.33 to 0.80 (0.47) | 6.9% (0.626) | 19.0% (0.605) |
| `TVC:GOLD` | 0.50 to 0.57 (0.07) | 0.31 to 0.87 (0.56) | 6.9% (0.649) | 20.2% (0.580) |

¹ Version 506 static score range across history, with (span).
² Version 507 Auto (Volatility) score range across history, with (span).
³ Share of weeks triggering entry at <= 0.25, with (forward return rank).
⁴ Share of weeks triggering exit at >= 0.75, with (forward drawdown rank).

Secular uptrends such as SPX and QQQ trade slightly above their 52-week moving average most of the time (median score 0.63 to 0.64). When using Auto (Volatility) on those markets, raising `--exit-threshold` to 0.82–0.85 prevents trimming ordinary trend drift.

![Stage 2 Bounds and Decay Head-to-Head](./assets/v507-bounds-head-to-head.png)

*Chart guide: In the top price panel, red dots mark major historical cycle peaks and green dots mark major cycle lows (with faint dotted vertical guides extending through the panels below). In the three lower model panels, **vertical red shaded areas** highlight weeks where that model's Risk Score sits at or above its fixed exit threshold (dashed red line), and **vertical green shaded areas** highlight weeks where the score sits at or below its fixed entry threshold (dashed green line).*

## Stage 3: Moving Average Length and Smoothing

Stage 3 re-calibrated the Sqrt-Damped Log-Power bounds for moving average lengths from 20 to 104 weeks on an identical 2012–2026 evaluation window:

| SMA | Tuned Params¹ | Full Score | 2012–2026² | Recent Highs³ | Recent Lows⁴ |
| --- | --- | ---: | ---: | --- | --- |
| 20 weeks | 0.0020, 0.20, 3.0, 0.40 | 0.747 | 0.753 | 0.705 / 0.819 / 0.678 | 0.349 / 0.175 |
| 32 weeks | 0.0024, 0.20, 4.0, 0.35 | 0.797 | 0.817 | 0.653 / 0.877 / 0.652 | 0.243 / 0.209 |
| 40 weeks (v506) | 0.0020, 0.20, 4.5, 0.35 | 0.790 | 0.806 | 0.590 / 0.825 / 0.622 | 0.174 / 0.214 |
| 52 weeks (v507) | 0.0020, 0.30, 4.5, 0.35 | 0.809 | 0.842 | 0.617 / 0.796 / 0.629 | 0.118 / 0.209 |
| 65 weeks | 0.0024, 0.40, 4.5, 0.35 | 0.810 | 0.837 | 0.672 / 0.818 / 0.644 | 0.067 / 0.166 |
| 78 weeks | 0.0024, 0.35, 5.5, 0.35 | 0.814 | 0.843 | 0.696 / 0.822 / 0.644 | 0.052 / 0.112 |
| 104 weeks | 0.0028, 0.40, 5.5, 0.35 | n/a (warm-up) | 0.877 | 0.782 / 0.833 / 0.725 | 0.033 / 0.097 |

¹ Weekly Rate ($|\text{Decay} \times \text{Sensitivity}|$, $0.5 \times 0.004 = 0.0020$ in v507), Baseline Control, Upper, Lower.
² Common evaluation window score across 2012–2026.
³ Scores at the Nov 2021, Mar 2024, and Sep 2025 peaks.
⁴ Scores at the Nov 2022 and Nov 2026 lows.

- **52 weeks sits at the efficiency elbow.** Moving from 40 to 52 weeks lifts the common-window score from 0.806 to 0.842, while requiring only 1 year of warm-up and matching one calendar year on both 7-day crypto and 5-day traditional feeds.
- **Triggers remain on the raw score.** Smoothing sweeps showed any moving average of the metric adds turning-point lag without improving precision on rapid V-shaped bottoms (2020). Version 507 keeps triggers on the raw metric (0.0 weeks lag) and switches the optional visual overlay line from SMA(10) (+5.4 weeks lag, 0.674 score) to EMA(4) (+1.6 to +2.0 weeks lag, 0.784 score).

![Stage 3 Lookback and Smoothing](./assets/v507-sma-smoothing.png)

## Stage 4: Entry and Exit Weighting

Version 506 computed entry and exit percentages directly from the raw metric ($\min(15 \cdot (1 - m)^{2.5},\, 35)$ on entries). Under 0.24 / 0.76 boundaries, that formula suffered two problems:

1. **Boundary cliff:** The first bar touching 0.24 or 0.76 jumped straight to 7.55% per week, draining reserves too early (0.968 entry VWAP ratio and 0.897 exit VWAP ratio against flat equal-% sizing).
2. **Coupled calibration:** Adjusting an entry or exit threshold broke the weight scale unless Base and Exponent were manually retuned.

Version 507 weights each bar off normalized **penetration depth** inside the active zone:

$$
\begin{aligned}
d_{\text{entry}} &= \max\!\left(0,\; \frac{T_{\text{entry}} - m}{T_{\text{entry}}}\right) \\
d_{\text{exit}} &= \max\!\left(0,\; \frac{m - T_{\text{exit}}}{1 - T_{\text{exit}}}\right) \\
\text{weight (\%)} &= \min\!\left(\text{Base} \cdot d^{\,\text{Exponent}},\; \text{Cutoff} \times 100\right)
\end{aligned}
$$

With version 507 defaults (Base = 20, Exponent = 0.75, Cutoff = 0.20, thresholds 0.24 / 0.76), weekly percentages scale smoothly from 0%:

| Entry Score | v506 Weight | v507 Weight | Exit Score | v506 Weight | v507 Weight |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 0.24 | 7.55% | 0.00% | 0.76 | 7.55% | 0.00% |
| 0.22 | 8.06% | 3.10% | 0.78 | 8.06% | 3.10% |
| 0.18 | 9.13% | 7.07% | 0.82 | 9.13% | 7.07% |
| 0.14 | 10.29% | 10.37% | 0.86 | 10.29% | 10.37% |
| 0.10 | 11.53% | 13.35% | 0.90 | 11.53% | 13.35% |
| 0.05 | 13.19% | 16.79% | 0.95 | 13.19% | 16.79% |
| 0.00 | 15.00% | 20.00% | 1.00 | 15.00% | 20.00% |

Backtested across all five Bitcoin cycles on the locked 52W Sqrt-Damped Log-Power curve:

| Weighting Rule | Bear Cash¹ | Min Cash² | Bear Edge³ | Bull Sold⁴ | Bull Edge³ | Multiplier⁵ |
| --- | --- | ---: | ---: | --- | ---: | --- |
| v506 Raw Powerᵃ | 56% 92% 84% 96% 15% | 8.0% | 0.968 | 67% 63% 77% 87% 34% | 0.897 | 3.92x / 3.76x (51% vs 77% HODL) |
| Threshold-Excess (2% Floor)ᵇ | 39% 74% 76% 94% 7% | 11.0% | 1.008 | 59% 52% 64% 84% 15% | 1.033 | 4.03x / 3.88x (56%) |
| v507 Defaultᶜ | 39% 72% 77% 95% 6% | 8.9% | 1.015 | 61% 54% 66% 86% 12% | 1.060 | 4.42x / 4.27x (58%) |

ᵃ Base = 15, Exponent = 2.5, Cutoff = 35%.
ᵇ Base = 18, Exponent = 1.0, Cutoff = 15%.
ᶜ Base = 20, Exponent = 0.75, Cutoff = 20%.
¹ Share of cash deployed across the 2011, 2015, 2018, 2022, and 2026 bear cycles.
² Minimum cash reserve entering any cycle low.
³ Dynamic VWAP edge relative to flat equal-percentage sizing inside the same trigger window (above 1.00 outperforms).
⁴ Share of coins sold across the 2011, 2013, 2017, 2021, and 2025 bull cycles.
⁵ 2016–2026 portfolio multiplier vs 50/50 and vs HODL, with (max drawdown).

![Stage 4 Weighting Comparison](./assets/v507-weighting.png)
