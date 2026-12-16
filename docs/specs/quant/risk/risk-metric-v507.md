# Spec: Relative Risk Metric v507 Tuning, Auto-Volatility Mode, and Excess Weighting

- **Slug:** risk-metric-v507
- **Project:** quant/risk (and saved Pine Script `USER;d75ebf346d9b440f99c09f1d479a8270`)
- **Date:** 2026-12-11
- **Status:** approved

## Request

Over modern Bitcoin cycles (`2021–2026`), the v506 Relative Risk Metric compressed into a narrowing middle band (`~0.34 .. 0.62` `p10..p90` in `2022–2026`), making fixed entry (`<= 0.30`) and exit (`>= 0.60`) triggers increasingly unlikely over time while leaving non-BTC mature assets (`SPX`, `QQQ`, `GOLD`) trapped inside an even narrower `[0.36, 0.64]` band in `static` mode. In addition, v506's raw-metric power weighting (`base * m^exponent`) jumped onto a `~7.6%/wk` cliff on the first triggered bar, depleting cash/coins too early in extended extremes.

Following a four-stage empirical tuning study across `INDEX:BTCUSD` (`2009–2026`) and a multi-asset generalisation basket (`KRAKEN:ETHUSD`, `NASDAQ:QQQ`, `SP:SPX`, `TVC:GOLD`), apply the tuned v507 model to both the saved TradingView Pine Script (`v507.0`) and `src/quant/risk/`.

## Scope

**In scope**

- **Pine Script (`USER;d75ebf346d9b440f99c09f1d479a8270` → `v507.0`):**
  - Sqrt-damped log-power bounds (`high = assetSMA * upper^sf`, `low = assetSMA * lower^sqrt(sf)`), retiring `lowerboundIsDynamic`.
  - Tuned metric defaults: `smaLen = 52`, `sfDecay = -0.5`, `sfSensitivity = 0.004`, `sfBaselineControl = 0.30`, `upperbound = 4.5`, `lowerbound = 0.35`, keeping `BTC (4 Apr 2016)` preset anchor.
  - New `AnchorMode.AUTO_VOL` (`"Auto (Volatility)"`): causal sliding `208`-bar (min `52`-bar) root-mean-square of `ln(close / assetSMA)` setting symmetric `exp(±2.35 * rms)` bounds around `assetSMA` (`Baseline = 0.5`), compatible with both chart-timeframe and non-repainting HTF `request.security` paths.
  - Optional visual smoothing defaults updated from `SMA(10)` to `EMA(4)` (still off by default; triggers remain on the raw metric).
  - Tuned fixed thresholds (`entry <= 0.24`, `exit >= 0.76`) and **Threshold-Excess (`W2`)** weighting (`min(base * depth^exponent, cutoff * 100)` with `base = 20.0`, `exponent = 0.75`, `cutoff = 0.20`).
- **`quant.risk.metric`:**
  - Updated math and `METRIC_DEFAULTS` / `SMOOTHING_DEFAULTS` / `DEFAULT_ANCHORS`.
  - Support `anchor = "auto"` (`AUTO_ANCHOR`) alongside unix-second `int` epochs and `None` (`static`).
  - First-class `WEIGHT_DEFAULTS`, `classify_signal`, `entry_exit_weight`, and `entry_exit_series` matching Pine v507's `Entry/Exit Percentage` plot.
- **`quant.risk.report` & `quant.risk.cli`:**
  - `resolve_anchor` resolves `"auto"` / `"auto-vol"`.
  - `analyse` computes `weights` and reports an per-anchor `signals` summary (`entry_bars`, `exit_bars`, `latest_signal`, `latest_weight_pct`) in text and JSON.
  - `plot_overlay` draws configurable `entry_threshold` / `exit_threshold` guide lines (`0.24` / `0.76` defaults).
  - CLI adds `--entry-threshold` and `--exit-threshold`, updates `--smoothing-length` default to `4`, and surfaces invalid threshold/length configurations cleanly as `RiskMetricError` (exit code `1`).
- **Tests & Docs:**
  - Unit, report, CLI, and degraded-path tests in `tests/quant/risk/`.
  - Live parity test (`tests/quant/risk/test_risk_metric_e2e.py`) pinning all four v507 series (`raw`, `baseline`, `smoothed`, `entry_exit`) on `INDEX:BTCUSD` plus `Auto (Volatility)` parity.
  - Updated `README.md` and `src/quant/risk/__init__.py`.

**Out of scope / non-goals**

- Changing the price **sources** (`tvc`, `binance`, `yahoo`, `csv`).
- Replicating Pine colorway gradients, tables, or chart markers in `quant.risk` beyond the matplotlib overlay.
- Automated order execution from risk-metric readings (analysis remains strictly read-only).

## Prior-art / Empirical findings from Stages 1–4

See the distilled tuning report ([`docs/quant/risk/v507-tuning-study.md`](../../../quant/risk/v507-tuning-study.md)) and forward capital allocation playbook ([`docs/quant/risk/v507-forward-allocation.md`](../../../quant/risk/v507-forward-allocation.md)) for full tables and charts.

1. **Why v506 pinched:** BTC's bull upside `ln(Close / SMA)` decayed `~3.7×` from 2011 (`+2.38`) to 2024–25 (`+0.65`), falling well below v506's `ln(3.5 * 0.9) = +1.15` asymptotic ceiling, while bear downside `-ln(Close / SMA)` decayed `~1.9× ≈ sqrt(3.7)` (`-1.12` to `-0.43..0.54`).
2. **Sqrt-damped log-power (`Model 2C`):** `upper^sf` and `lower^sqrt(sf)` re-expand `2022–2026`'s `p10..p90` active span by `+67%` (`0.28 → 0.46`) and align all 5 bull tops and 5 bear bottoms under simple fixed thresholds (`<= 0.24`, `>= 0.76`) with `Late/Early` trigger ratio `~1.0`.
3. **Lookback & smoothing:** `52W` (1 calendar year) sits at the Pareto elbow (`0.806 → 0.842` common-window regime score; flat thereafter) and generalises across 7-day crypto and 5-day TradFi calendars. Keeping triggers on raw values catches sharp V-capitulations, while changing visual smoothing from `SMA(10)` to `EMA(4)` cuts turning-point lag from `~5.6w` to `~1.0w`.
4. **Threshold-Excess (`W2`) weighting:** Measuring normalized penetration depth `d in [0, 1]` past the active threshold eliminates v506's `7.55%/wk` boundary cliff, preserves dry powder into exact cycle troughs, flips execution VWAP edge positive vs flat DCA, and auto-anchors whenever thresholds are adjusted.

## Decision register

| ID | Question | Resolution |
| --- | --- | --- |
| D1 | Bounds compression formula? | `high = SMA * (upper ** sf)` and `low = SMA * (lower ** sqrt(sf))`; `lowerbound_dynamic` is removed. `sf <= 0` yields `None` / `na`. |
| D2 | Tuned BTC defaults? | `sma_len = 52`, `decay = -0.5`, `sensitivity = 0.004`, `baseline = 0.30`, `upper = 4.5`, `lower = 0.35`, `anchor = 2016-04-04`. |
| D3 | `Auto (Volatility)` math? | Causal sliding `208`-bar (min `52`-bar) RMS of `ln(close / SMA)`, setting `half_band = max(1e-4, 2.35 * rms)` and bounds `SMA * exp(±half_band)`. Baseline is constant `0.5`. Represented by `anchor = "auto"`. |
| D4 | Smoothing defaults? | Off by default (`none`); when enabled, `EMA` of length `4` (was `SMA` length `10`). Triggers always evaluate the raw metric. |
| D5 | Weighting formula & defaults? | Threshold-Excess (`W2`): `d = (T_ent - m) / T_ent` for entries (`m <= T_ent`), `d = (m - T_ext) / (1 - T_ext)` for exits (`m >= T_ext`); `% = min(base * d^exponent, cutoff * 100)` (`0.0` at `d = 0`); plotted series is `% / 100`. Defaults: `T_ent = 0.24`, `T_ext = 0.76`, `base = 20.0`, `exponent = 0.75`, `cutoff = 0.20`. |
| D6 | Pine v507 rollout safety? | Validate with `mcp-tv-validate-pine-script` and verify parity with `mcp-tv-run-pine-indicator(code=...)` before issuing a single `mcp-tv-update-pine-script` save to `v507.0`. |

## Acceptance criteria

Prefixes: `metric-*`, `weight-*`, `report-*`, `cli-*`, `e2e-*`, `suite-*`.

Source tags: `B1`–`B8` = TDD baseline, `PRJ-*` = project-mandatory (`AGENTS.md`), `X` = elicited.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| metric-1 | Given `anchor = DEFAULT_ANCHOR` and v507 defaults, when `scaling_factor` is computed at `t = anchor`, then it equals `1.30` and decays as `e^(-0.5 * weeks * 0.004) + 0.30`; when `anchor = None`, it equals `1.0`. | B1, X | `test_metric.py` | pass |
| metric-2 | Given time-anchored or static bars, when `relative_risk_metric` and `baseline_risk_metric` run, then bounds follow `upper^sf` and `lower^sqrt(sf)`, flat prices equal the baseline, and `sf <= 0` or non-positive closes yield `None`. | B1, B3, PRJ-degraded | `test_metric.py` | pass |
| metric-3 | Given `anchor = "auto"`, when `relative_risk_metric` and `baseline_risk_metric` run, then the metric warms up for `sma_len + 52 - 1` bars, uses the sliding `208`-bar RMS of `ln(close / SMA)` with `exp(±2.35 * rms)` bounds, handles flat prices (`rms = 0`) without NaN, and returns a `0.5` baseline. | B1, B3, X | `test_metric.py` | pass |
| metric-4 | Given a metric series, when `smoothed_risk_metric` runs with defaults, then it applies `EMA(4)` and propagates `None` through warm-up. | B1 | `test_metric.py` | pass |
| weight-1 | Given metric values across entry, neutral, exit, and overshoot zones, when `entry_exit_weight` and `entry_exit_series` run, then neutral bars return `None` (`0.0%`), threshold boundaries return `0.0`, interior points follow `base * depth^exponent`, and overshoots cap at `cutoff`. | B1, B2, X | `test_metric.py` | pass |
| weight-2 | Given invalid thresholds (`entry <= 0`, `exit >= 1`, `entry >= exit`) or invalid comparators/cutoff, when weighting runs, then a clear error is raised. | B3, PRJ-degraded | `test_metric.py`, `test_degraded_paths.py` | pass |
| report-1 | Given anchor specs including dates, `chart-start`, `auto` (`auto-vol`), and `static`, when `analyse` runs, then each resolves and reports `era_std`, `cycle_readings`, `signals`, `baseline`, and `weights`. | B1, X | `test_report.py` | pass |
| report-2 | Given bars, when `plot_overlay` renders, then it draws the metric series, baseline, optional smoothed line, and the configured entry/exit threshold lines without error. | B1, PRJ-exec | `test_report.py` | pass |
| cli-1 | Given `--anchors` (including `auto`), `--entry-threshold`, `--exit-threshold`, `--smoothing`, and `--smoothing-length`, when `risk-metric` runs, then flags are parsed, defaults match v507 (`EMA` length `4`, `0.24` / `0.76`), and text/JSON outputs succeed. | B6 | `test_cli.py` | pass |
| cli-2 | Given a bad anchor spec, bad threshold range (`--entry-threshold 0.8 --exit-threshold 0.7`), or non-positive `--smoothing-length`, when `risk-metric` runs, then it exits non-zero (`1`) with a clear `error:` message and no substitute output. | B3, PRJ-degraded | `test_degraded_paths.py` | pass |
| e2e-1 | Given `MARKETS_E2E=1`, when `test_risk_metric_e2e.py` runs against the saved v507 Pine script (`USER;d75ebf346d9b440f99c09f1d479a8270`), then `raw`, `baseline`, `smoothed` (`EMA(4)`), and `entry_exit` match on `INDEX:BTCUSD` (`BTC` preset), and `Auto (Volatility)` matches the script's `Auto (Volatility)` mode on closed weekly bars. | PRJ-e2e | `test_risk_metric_e2e.py` | pass |
| suite-1 | Given the branch, when `make test`, `make coverage`, and `ruff` run, then all offline suites and lint checks pass cleanly. | B5 | `make test`, `make coverage` | pass |

**Recorded as not applicable**

- *Security / secrets:* no credential store or auth flow is modified (price sources unchanged).
- *Testnet vs mainnet:* analysis and Pine indicator runs are read-only; no trading venue is contacted.

## Test plan

- `tests/quant/risk/test_metric.py`: v507 `scaling_factor` (`1.30` at anchor), `upper^sf` / `lower^sqrt(sf)` bounds, `sf <= 0` guard, `anchor="auto"` warm-up / sliding-208 RMS / flat-price guard / `0.5` baseline, `EMA(4)` default smoothing, and `W2` threshold-excess weighting (`entry_exit_weight`, `entry_exit_series`, comparators, cutoff cap, invalid threshold validation).
- `tests/quant/risk/test_report.py`: `resolve_anchor("auto")` / `"auto-vol"`, `signals` table & JSON payload, `weights` series, and `plot_overlay` with custom thresholds and weights.
- `tests/quant/risk/test_cli.py`: v507 parser defaults (`4`, `0.24`, `0.76`, `auto` in default anchors) and custom `--entry-threshold` / `--exit-threshold` plumbing.
- `tests/quant/risk/test_degraded_paths.py`: bad anchor message mentioning `auto`, inverted/out-of-range `--entry-threshold` / `--exit-threshold`, and non-positive `--smoothing-length`.
- `tests/quant/risk/test_risk_metric_e2e.py`: live parity check (`MARKETS_E2E=1`) against v507 for all four plots in BTC mode plus `Auto (Volatility)` mode.

## Risks and deferred work

| ID | Item | Disposition | Status |
| --- | --- | --- | --- |
| R1 | `Auto (Volatility)` depends on up to `52 + 208 = 260` bars of history; fetching fewer than `104` bars (`52 + 52`) leaves it in warm-up (`None`), and bars within the first `260` bars of a truncated fetch use the expanding `52..208` window of the fetched slice. | Documented; default `--count 1000` provides `740+` steady-state `208`-bar windows, matching TradingView bit-for-bit after bar 260 (and from bar 0 whenever full listing history `<= 1000` bars, as on BTC and ETH). | accepted |
| R2 | On low-volatility secular compounders (`SPX`, `QQQ`, `GOLD`) under `Auto (Volatility)`, upward drift places median price slightly above the 52W SMA (`p50 ~ 0.57–0.64`), so full cash rotation at `Exit >= 0.76` exits more often than `<= 0.24` enters. | Documented in README; `--exit-threshold` (`0.82–0.85`) is user-adjustable and `W2` excess weighting re-anchors automatically. | accepted |

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| metric-1..4, weight-1..2, report-1..2, cli-1..2 | `tests/quant/risk/` → `57 passed` (`95%` package coverage; `metric.py` `99%`, `report.py` `98%`, `cli.py` `93%`). | pass |
| e2e-1 | Saved Pine Script `USER;d75ebf346d9b440f99c09f1d479a8270` validated & published as `version: "507.0"`; `make -C src/quant/risk e2e` (`MARKETS_E2E=1`) passed across all 4 plots (`raw`, `baseline`, `smoothed` `EMA(4)`, `entry_exit`) on `INDEX:BTCUSD` (`500+` closed weekly bars) plus `Auto (Volatility)` parity. | pass |
| suite-1 | `make test` & `make coverage` → `492 passed, 10 skipped`; `pre-commit run --all-files` (`ruff`, `ruff-format`, whitespace/YAML/TOML checks) and `bandit -r src -ll` all passed cleanly. | pass |

## Build log

- Exploratory Phases (Stages 1–4 in `.scratch/`): evaluated threshold drift, anchor sensitivity, bounds/decay compression (`Model 2C` `upper^sf / lower^sqrt(sf)`), `52W` lookback & `EMA(4)` visual smoothing, `Auto (Volatility)` multi-asset scaling, and `W2` threshold-excess weighting across `INDEX:BTCUSD`, `KRAKEN:ETHUSD`, `NASDAQ:QQQ`, `SP:SPX`, and `TVC:GOLD`.
- Build & Rollout: validated and updated saved Pine Script `USER;d75ebf346d9b440f99c09f1d479a8270` to `v507.0`; updated `metric.py` (`Model 2C`, `AUTO_ANCHOR`, `EMA(4)` default smoothing, `W2` `entry_exit_weight`/`entry_exit_series`), `report.py` (`auto` anchor resolution, per-anchor signal summaries, configurable threshold guide lines), and `cli.py` (`--entry-threshold`, `--exit-threshold`, v507 defaults); verified offline (`492 passed`) and live (`MARKETS_E2E=1` `1 passed`).
