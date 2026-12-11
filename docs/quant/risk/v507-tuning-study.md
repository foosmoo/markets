# Relative Risk Metric v507 — Empirical Tuning Study (Stages 1–4)

Empirical research and parameter calibration underlying the **v507** release of `quant.risk` and the saved Pine Script (`USER;d75ebf346d9b440f99c09f1d479a8270`), evaluated primarily on `INDEX:BTCUSD` weekly candles (`2009-10-05` .. `2026-11-30`, `889` closed bars) and cross-checked across a multi-asset basket (`KRAKEN:ETHUSD`, `NASDAQ:QQQ`, `SP:SPX`, `TVC:GOLD`).

- **Implementation spec:** [`docs/specs/risk-metric-v507.md`](../../specs/risk-metric-v507.md)
- **Forward execution playbook:** [`docs/quant/risk/v507-forward-allocation.md`](./v507-forward-allocation.md)

## Summary of `v506` → `v507` Changes

| Dial / Component | `v506` | `v507` | Rationale |
| --- | --- | --- | --- |
| **Upper / Lower Bounds** | `SMA * U * sf` / `SMA * L` (`lowerbound_dynamic=False`) | `SMA * U^sf` / `SMA * L^sqrt(sf)` (`Model 2C`) | Matches empirical `~3.7×` upside vs `~1.9× ≈ sqrt(3.7)` downside volatility decay across BTC cycles. |
| **SMA Lookback (`sma_len`)** | `40` weeks | **`52` weeks** | Pareto elbow (`0.806 → 0.842` common-window regime score) and 1-year calendar consistency across 7-day crypto and 5-day TradFi feeds. |
| **Decay / Baseline Control** | `-0.8` / `0.90` | **`-0.5` / `0.30`** (`sens = 0.004`) | Preserves active `[0, 1]` dynamic range into `2026–2034+` instead of freezing above `sf = 0.90`. |
| **Upper / Lower Multiples** | `3.5` / `0.25` | **`4.5` / `0.35`** | Aligns all 5 historical BTC peaks/troughs with balanced early/late trigger symmetry. |
| **Multi-Asset Scaling** | Static / manual `U, L` | **`Auto (Volatility)` (`anchor="auto"`)** | Causal `208`-bar (min `52`-bar) RMS of `ln(close / SMA)` setting `SMA * exp(±2.35 * rms)`, `Baseline = 0.5`. |
| **Visual Smoothing** | `SMA(10)` (off by default) | **`EMA(4)`** (off by default) | Cuts turning-point lag from `+5.4w` to `+1.6w..+2.0w` visually; triggers remain on raw metric (`0.0w` lag). |
| **Entry / Exit Thresholds** | `<= 0.30` / `>= 0.60` | **`<= 0.24` / `>= 0.76`** | Symmetric regime boundaries aligned to the re-expanded `Model 2C` curve. |
| **Entry / Exit Weighting** | `W1`: `min(15 * m^2.5, 35)` | **`W2`:** `min(20 * depth^0.75, 20)` | Eliminates the `7.55%/wk` boundary cliff, preserves dry powder to troughs, and flips VWAP edge positive vs flat DCA. |

---

## Stage 1 — Diagnosing the `v506` Cycle Pinch & Anchor Sensitivity

On `v506` (`40W` SMA, `U = 3.5`, `L = 0.25`, `b0 = 0.90`, static `lowerbound`), BTC's weekly-close extrema steadily compressed toward the middle band over successive cycles:

| BTC Cycle Turn | Weekly Close (`$`) | `v506` Metric | `v506` Baseline | Offset (`m - Base`) |
| --- | ---: | ---: | ---: | ---: |
| `2011-06-06` Top | `18.55` | `0.954` | `0.366` | `+0.588` |
| `2011-11-14` Low | `2.20` | `0.071` | `0.372` | `-0.301` |
| `2013-11-25` Top | `1,004` | `0.899` | `0.395` | `+0.503` |
| `2015-01-12` Low | `211` | `0.183` | `0.408` | `-0.226` |
| `2017-12-11` Top | `19,128` | `0.914` | `0.441` | `+0.473` |
| `2018-12-10` Low | `3,193` | `0.206` | `0.452` | `-0.246` |
| `2021-11-08` Top | `65,502` | **`0.582`** | `0.479` | `+0.103` |
| `2022-11-14` Low | `16,255` | **`0.303`** | `0.487` | `-0.184` |
| `2025-09-29` Top | `123,532` | **`0.574`** | `0.506` | `+0.068` |
| `2026-11-30` Low* | `46,378` | **`0.354`** | `0.512` | `-0.159` |

### Why threshold-only tuning failed on `v506`
1. Raising fixed thresholds on `v506` (`<= 0.37`) restored triggers in `2022–2026`, but broke earlier cycles (`65%` precision vs `87%` at `<= 0.30`).
2. **Baseline drift & decay asymmetry:** Under `v506`, `upper = 3.5 * sf` asymptoted toward `3.5 * 0.90 = 3.15×` (`+1.15` log units above SMA), whereas BTC's realized bull peak `ln(Close / SMA)` fell from `+2.38` (2011) to `+0.65` (2024–25). Meanwhile, the lower bound remained static at `0.25×` (`-1.39` log units), while downside volatility only halved (`-1.12` to `-0.43..-0.54`).
3. **Anchor sensitivity (`2012–2018` vs `2016-04-04`):** Sweeping anchor dates showed `2016-04-04` sits cleanly near the minimum peak/trough dispersion (`pkSD = 0.091`, `loSD = 0.089` vs `static` `pkSD = 0.230`), so the anchor date itself did not need moving.
4. **Multi-asset pinch under `static` bounds:** Using BTC's `3.5 / 0.25` static range on TradFi equities and commodities left `NASDAQ:QQQ` (`p10..p90` span `0.10`), `SP:SPX` (`0.06`), and `TVC:GOLD` (`0.07`) starved of signals (`0` SPX entries, `0` QQQ exits above `0.70`).

---

## Stage 2 — Sqrt-Damped Log-Power (`Model 2C`) & `Auto (Volatility)`

Stage 2 tested four structural curve models head-to-head on `INDEX:BTCUSD` (`45%` `[0, 1]` curve stationarity + `55%` fixed-threshold regime score):

| Model Candidate | Total Score (`Curv / Reg`) | Bull Peaks `11..25` (`SD`) | Bear Lows `11..26*` (`SD`) | `2022–26` Span (`p90 - p10`) | Baseline Drift (`2010→26`) | Best Fixed Ent / Ext (`Cyc`, `L/E`) |
| --- | --- | --- | --- | ---: | ---: | --- |
| **`v506` Current (`r=.0032 b0=.90 U=3.5 L=.25`)** | `0.643 (0.56 / 0.71)` | `0.99 0.94 0.91 0.86 0.73` (`0.09`) | `0.07 0.18 0.21 0.21 0.35` (`0.09`) | `0.28` | `0.15` | `<=0.36 (4/5, 0.76)` / `>=0.60 (5/5, 0.62)` |
| **Model 1B (`U*sf / L` re-tuned)** | `0.740 (0.70 / 0.78)` | `0.90 0.88 0.96 0.99 0.86` (`0.05`) | `-0.04 0.07 0.09 0.09 0.30` (`0.11`) | `0.42` | `0.31` | `<=0.32 (4/5, 0.67)` / `>=0.74 (5/5, 1.05)` |
| **Model 2A (`U^sf / (1/U)^sf` symmetric)** | `0.723 (0.72 / 0.72)` | `0.90 0.91 1.00 1.00 0.84` (`0.06`) | `0.30 0.31 0.22 0.12 0.24` (`0.07`) | `0.40` | `0.00` | `<=0.38 (4/5, 3.18)` / `>=0.84 (4/5, 1.08)` |
| **Model 2B (`U^sf / L^sf` linear skewed)** | `0.784 (0.86 / 0.72)` | `0.91 0.91 0.99 0.98 0.81` (`0.07`) | `0.18 0.20 0.11 0.00 0.12` (`0.07`) | `0.45` | `0.00` | `<=0.26 (4/5, 3.90)` / `>=0.82 (4/5, 0.82)` |
| **`Model 2C` (`U^sf / L^sqrt(sf)` sqrt-damped)** | **`0.786 (0.79 / 0.79)`** | `0.85 0.86 0.99 1.02 0.87` (`0.07`) | `0.08 0.14 0.10 0.03 0.20` (`0.06`) | **`0.46`** | `0.19` | `<=0.22 (4/5, 1.33)` / `>=0.72 (5/5, 0.98)` |

Why **`Model 2C` (`upper^sf` and `lower^sqrt(sf)`)** won:
- **Linear log-power (`Model 2B`) over-compressed bears:** Shrinking downside at the full upside exponent `sf` caused modern cycle bottoms (`2022`) to pierce zero (`-0.02`) and gave an extreme `Late/Early = 3.90` bias (`70%` of historical entries concentrated in `2022–2026`).
- **Sqrt-damping matches BTC's realized log-dev physics:** Downside volatility decayed roughly half as fast as upside in log space (`~1.9× ≈ sqrt(3.7)`), so scaling lower multiples by `sqrt(sf)` cuts bear trough dispersion from `sd = 0.12` (Model 1B) down to **`0.06`** while expanding `2022–2026`'s active span by **`+67%`** (`0.28 → 0.46`).

### Universal `Auto (Volatility)` Mode (`anchor = "auto"`)
To generalise cleanly without per-asset tuning, `v507` introduces `Auto (Volatility)` using a causal sliding `208`-bar (min `52`-bar) RMS of `ln(close / SMA)`:

```text
half_band = max(1e-4, 2.35 * rms(ln(close / SMA)))
high      = SMA * exp(+half_band)
low       = SMA * exp(-half_band)
baseline  = 0.5
```

Cross-asset comparison (`52W SMA`, fixed `0.25 / 0.75` test thresholds vs `v506 static`):

| Asset | `v506` Static `p10..p90` (Span) | `v507 Auto-Vol` `p10..p90` (Span) | Auto-Vol Entry `%` (Fwd Return) | Auto-Vol Exit `%` (Fwd DD) |
| --- | --- | --- | --- | --- |
| `KRAKEN:ETHUSD` | `0.31 .. 0.72` (`0.41`, chart-start) | `0.27 .. 0.71` (`0.43`) | `6.3%` (`EntQ = 0.663`) | `6.7%` (`ExtQ = 0.821`) |
| `NASDAQ:QQQ` | `0.48 .. 0.58` (`0.10`) | `0.32 .. 0.78` (`0.47`) | `6.5%` (`EntQ = 0.696`) | `16.6%` (`ExtQ = 0.620`) |
| `SP:SPX` | `0.50 .. 0.57` (`0.06`) | `0.33 .. 0.80` (`0.47`) | `6.9%` (`EntQ = 0.626`) | `19.0%` (`ExtQ = 0.605`) |
| `TVC:GOLD` | `0.50 .. 0.57` (`0.07`) | `0.31 .. 0.87` (`0.56`) | `6.9%` (`EntQ = 0.649`) | `20.2%` (`ExtQ = 0.580`) |

*(Note: Because secular compounders like `SPX` and `QQQ` spend slightly more time above their 52W SMA, their Auto-Vol median sits at `~0.63–0.64`; raising `--exit-threshold` to `0.82–0.85` avoids trimming ordinary upward drift.)*

![Stage 2 Bounds & Decay Head-to-Head](./assets/v507-bounds-head-to-head.png)

---

## Stage 3 — Lookback (`52W` SMA) & Visual Smoothing (`EMA(4)`)

Re-calibrating `Model 2C` across `sma_len` from `20W` to `104W` on the common `2012–2026` window identifies **`52W` (1 calendar year)** as the sharp Pareto elbow:

| `sma_len` | Best `M2C` Params (`rate, b0, U, L`) | Full `2010–26` Score | Common `2012–26` Score (`Ent / Ext`) | `Nov 21` / `Mar 24` / `Late 25` | `Nov 22` / `Now 26*` |
| --- | --- | ---: | ---: | --- | --- |
| `20W` | `r=.0020 b0=.20 U=3.0 L=.40` | `0.747` | `0.753` (`0.28 / 0.76`) | `0.705 / 0.819 / 0.678` | `0.349 / 0.175` |
| `32W` | `r=.0024 b0=.20 U=4.0 L=.35` | `0.797` | `0.817` (`0.24 / 0.74`) | `0.653 / 0.877 / 0.652` | `0.243 / 0.209` |
| `40W` (v506) | `r=.0020 b0=.20 U=4.5 L=.35` | `0.790` | `0.806` (`0.22 / 0.70`) | `0.590 / 0.825 / 0.622` | `0.174 / 0.214` |
| **`52W` (v507)** | **`r=.0020 b0=.30 U=4.5 L=.35`** | **`0.809`** | **`0.842` (`0.24 / 0.80`)** | `0.617 / 0.796 / 0.629` | `0.118 / 0.209` |
| `65W` | `r=.0024 b0=.40 U=4.5 L=.35` | `0.810` | `0.837` (`0.24 / 0.82`) | `0.672 / 0.818 / 0.644` | `0.067 / 0.166` |
| `78W` | `r=.0024 b0=.35 U=5.5 L=.35` | `0.814` | `0.843` (`0.24 / 0.80`) | `0.696 / 0.822 / 0.644` | `0.052 / 0.112` |
| `104W` | `r=.0028 b0=.40 U=5.5 L=.35` | `n/a` (warm-up) | `0.877` (`0.26 / 0.82`) | `0.782 / 0.833 / 0.725` | `0.033 / 0.097` |

- Moving from `40W` → **`52W`** captures virtually all of the `Common12` jump (`0.806 → 0.842`), lowers warm-up cost (only 1 year vs 1.5–2 years), and represents one exact calendar year on both 7-day crypto and 5-day TradFi weekly feeds.
- **Visual smoothing vs. raw triggers:** Evaluating `None (Raw)` vs `EMA(2..16)` and `SMA(2..16)` confirmed that smoothing adds turning-point lag without improving precision on fast V-bottoms (`2020`). v507 keeps triggers strictly on the **raw** metric (`0.0w` lag) and updates the optional visual smoothing line from `SMA(10)` (`+5.4w` lag, `0.674` combined score) to **`EMA(4)`** (`+1.6w..+2.0w` lag, `0.784` combined score).

![Stage 3 Lookback & Smoothing](./assets/v507-sma-smoothing.png)

---

## Stage 4 — Threshold-Excess (`W2`) Entry/Exit Weighting

`v506` scaled weights off the raw metric (`W1`: `min(15 * (1 - m)^2.5, 35)` for entries, `min(15 * m^2.5, 35)` for exits). On the `0.24` / `0.76` boundaries, `W1` suffered from two structural flaws:
1. It jumped onto an immediate **`7.55%/wk` boundary cliff** on shallow touches, spending cash/coins too early (`edg = 0.968` on entries, `0.897` on exits — worse than flat equal-% sizing inside the trigger window).
2. Changing `entry_threshold` or `exit_threshold` silently broke the weight calibration unless `base` and `exponent` were manually retuned.

**`v507` Threshold-Excess (`W2`)** scales off normalized penetration depth `d` inside the active band:

```text
entry depth d = max(0, (T_ent - m) / T_ent)        for m <= T_ent  (0.24 default)
exit  depth d = max(0, (m - T_ext) / (1 - T_ext))  for m >= T_ext  (0.76 default)
weight %      = min(base * d^exponent, cutoff * 100)
```

With v507 defaults (`base = 20.0`, `exponent = 0.75`, `cutoff = 0.20`):

| Entry `m` | `v506 W1` (`15, 2.5`) | `v507 W2` (`20, 0.75`) | Exit `m` | `v506 W1` (`15, 2.5`) | `v507 W2` (`20, 0.75`) |
| ---: | ---: | ---: | ---: | ---: | ---: |
| `0.24` | `7.55%` | **`0.00%`** | `0.76` | `7.55%` | **`0.00%`** |
| `0.22` | `8.06%` | **`3.10%`** | `0.78` | `8.06%` | **`3.10%`** |
| `0.18` | `9.13%` | **`7.07%`** | `0.82` | `9.13%` | **`7.07%`** |
| `0.14` | `10.29%` | **`10.37%`** | `0.86` | `10.29%` | **`10.37%`** |
| `0.10` | `11.53%` | **`13.35%`** | `0.90` | `11.53%` | **`13.35%`** |
| `0.05` | `13.19%` | **`16.79%`** | `0.95` | `13.19%` | **`16.79%`** |
| `0.00` | `15.00%` | **`20.00%`** | `1.00` | `15.00%` | **`20.00%`** |

Historical `INDEX:BTCUSD` comparison on the locked `52W Model 2C` curve:

| Config | Bear Deployed (`11 15 18 22 26*`) | Min Cash Before Trough | Bear VWAP Edge | Bull Sold (`11 13 17 21 25`) | Bull VWAP Edge | `2016–26` Closed-Loop (`50/50`, `100% BTC` Mult, `MaxDD`) |
| --- | --- | ---: | ---: | --- | ---: | --- |
| **`v506 W1` (`15, 2.5, .35`)** | `56% 92% 84% 96% 15%` | `8.0%` | `0.968` | `67% 63% 77% 87% 34%` | `0.897` | `3.92x` / `3.76x` (`51%` DD vs `77%` HODL) |
| **Stage 4 Floor Check `W2(f=2, 18, 1.0, .15)`** | `39% 74% 76% 94% 7%` | `11.0%` | `1.008` | `59% 52% 64% 84% 15%` | `1.033` | `4.03x` / `3.88x` (`56%` DD) |
| **`v507 W2` Default (`20, 0.75, .20`)** | **`39% 72% 77% 95% 6%`** | **`8.9%`** | **`1.015`** | **`61% 54% 66% 86% 12%`** | **`1.060`** | **`4.42x` / `4.27x` (`58%` DD)** |

![Stage 4 Weighting Comparison](./assets/v507-weighting.png)
