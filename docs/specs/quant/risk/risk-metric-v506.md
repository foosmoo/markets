# Spec: Backport the Relative Risk Metric v506 changes into `quant.risk`

- **Slug:** risk-metric-v506
- **Project:** quant/risk
- **Date:** 2026-12-06
- **Status:** approved

## Request

The saved Pine script "Relative Risk Metric" has moved on to v506. Backport the
substantive changes into our local reimplementation so the tool stays faithful to
the script: the decay is now anchored to a **time anchor** (with selectable
modes) instead of a bar-index offset; the price-independent **Baseline** series
is (re)introduced; and the **Smoothed** line is a moving average (SMA/EMA) of the
metric, off by default.

## Scope

**In scope**

- `quant.risk.metric`: time-anchored `scaling_factor`; `relative_risk_metric`
  gains `times`; new `baseline_risk_metric` and `smoothed_risk_metric`
  (SMA/EMA). Anchor modes: a date, `chart-start`, or `static` (decay off).
- `quant.risk.report`: the sweep becomes **anchor specs**; the overlay draws the
  raw metric per anchor plus the baseline; smoothing is optional.
- `quant.risk.cli`: `--offsets` → `--anchors`; add `--smoothing {none,sma,ema}`
  and `--smoothing-length`.
- Tests + the opt-in live test, pinned to v506.
- README + this spec.

**Out of scope / non-goals**

- The entry/exit weighting, colourway, legend/marker rendering, and
  `request.security` HTF plumbing (our tool fetches the target timeframe's bars
  directly, which is the script's `chartSMA` path).
- Changing the price **sources**.

## Prior-art / what changed upstream

v503 fixed display/state toggles. v504 replaced the bar-index offset with a
timestamp anchor and made smoothing a true moving average. v505 restored the
price-independent Baseline (on by default), defaulted smoothing off, and added an
MA-type selector. v506 added the Anchor-mode selector (BTC preset, Chart Start,
None/Static, Custom).

Verified live: the raw metric matches the script's `plot_0` to ~1e-16 on closed
bars; the Baseline matches `plot_6` (`ln(4)/ln(14·sf)`) to ~1e-16; SMA/EMA
smoothing matches `plot_2` to ~1e-16 on closed bars.

## Decision register

| ID | Question | Resolution |
| --- | --- | --- |
| D1 | Anchor representation? | A unix-second epoch; `None` means static (decay off, `sf = 1.0`). Sources give bar `t` in seconds. |
| D2 | Anchor modes we support? | A date, `chart-start` (first bar's time), `static`. Matches the script's BTC/Chart Start/None. |
| D3 | Baseline formula? | `riskMetricFrom(1.0, upperbound·sf, lowerbound·(dynamic?sf:1))` = price-independent. |
| D4 | Smoothing default? | `none` (matches v505/v506's default of "show smoothing = false"). SMA default type when enabled. |
| D5 | Sweep semantics? | Over anchor specs (the script's knob); `--offsets` removed. |
| D6 | EMA seed? | Pine's `ta.ema`; both common seeds converge on closed bars, so seed with the first non-`None` value. |

## Acceptance criteria

Prefixes: `metric-*`, `report-*`, `cli-*`, `e2e-*`, `suite-*`.

Source tags: `B1`-`B8` = TDD baseline, `PRJ-*` = project-mandatory (`AGENTS.md`),
`X` = elicited.

| ID | Criterion (Given/When/Then) | Source | Test | Status |
| --- | --- | --- | --- | --- |
| metric-1 | Given the v506 BTC anchor, when the raw metric is computed over weekly bars, then it matches the script's `plot_0` on every closed bar. | B1, PRJ-e2e | `test_risk_metric_e2e.py` | pass |
| metric-2 | Given a time anchor, when the scaling factor is computed, then it is `e^(decay·((t−anchor)/week)·sensitivity)+baseline`, and `1.9` at `t = anchor`. | B1 | `test_metric.py` | pass |
| metric-3 | Given `anchor=None` (static), when the scaling factor is computed, then it is `1.0` for every bar. | B1, X | `test_metric.py` | pass |
| metric-4 | Given times, when the baseline is computed, then it equals `ln(4)/ln(14·sf)` (independent of price) and matches the script's `plot_6`. | B1, PRJ-e2e | `test_metric.py`, `test_risk_metric_e2e.py` | pass |
| metric-5 | Given a metric series, when smoothing is applied, then SMA/EMA of the given length match the script's `plot_2` on closed bars; `None` propagates through the warm-up. | B1 | `test_metric.py` | pass |
| report-1 | Given anchor specs (dates, `chart-start`, `static`), when `analyse` runs, then each is computed with the right anchor and columns are labelled by spec. | B1 | `test_report.py` | pass |
| report-2 | Given bars, when the overlay is rendered, then it draws the raw metric per anchor and the baseline. | B1 | `test_report.py` | pass |
| cli-1 | Given the CLI, when `--anchors`, `--smoothing` or `--smoothing-length` are passed, then they are parsed and used; `--offsets` is gone. | B6 | `test_cli.py` | pass |
| cli-2 | Given a bad anchor date, when the tool runs, then it exits non-zero with a clear message and computes nothing. | B3, PRJ-degraded | `test_degraded_paths.py` | pass |
| e2e-1 | Given `MARKETS_E2E=1`, when the live test runs, then the raw metric, the baseline and the SMA-smoothed line all match v506. | PRJ-e2e | `test_risk_metric_e2e.py` | pass |
| suite-1 | Given the change, when `make test` runs, then the whole suite passes and coverage still runs. | B5 | `make test` | pass |

**Recorded as not applicable**

- *Security/secrets*: no credential surface touched (sources unchanged).
- *Idempotency*: analysis is read-only.

## Test plan

- New: `test_metric.py` time-anchor/static/baseline/smoothing cases.
- Extended: `test_report.py` (anchor specs), `test_cli.py` (`--anchors`,
  `--smoothing`), `test_degraded_paths.py` (bad anchor), `test_risk_metric_e2e.py`
  (pin `plot_0`, `plot_6`, `plot_2`).
- Network-gated: the live test above.

## Risks and deferred work

| ID | Item | Disposition | Status |
| --- | --- | --- | --- |
| R1 | `chart-start` is history-dependent (anchors to the first fetched bar), unlike the date modes. | Documented; opt-in. | accepted |
| R2 | Pine's `ta.ema` seed is unspecified; our seed choice diverges only in early warm-up and converges on closed bars. | Seed with first non-`None`; pinned on closed bars. | mitigated |

## Verification

| ID | Evidence | Result |
| --- | --- | --- |
| metric, report, cli, suite | `make test` → 488 passed / 10 skipped (quant/risk 53). The live test under `MARKETS_E2E=1` pins the raw metric, the baseline and the SMA-smoothed line against v506. | pass |

## Build log

- Phase 1-2: reviewed v503–v506 against our reimplementation; validated the raw
  metric, the Baseline (`ln(4)/ln(14·sf)`) and SMA/EMA smoothing against the live
  script (~1e-16 on closed bars). Spec approved.
- Build: `metric.py` gained the time-anchored `scaling_factor`,
  `baseline_risk_metric` and `smoothed_risk_metric` (SMA/EMA); `report.py`'s sweep
  became anchor specs (dates / `chart-start` / `static`) with the baseline (and
  optional smoothing) on the overlay; the CLI swapped `--offsets` for `--anchors`
  and added `--smoothing`/`--smoothing-length`. Verified live.
