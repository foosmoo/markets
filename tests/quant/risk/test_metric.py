"""The pure Relative Risk Metric v507 math (no I/O)."""

from __future__ import annotations

import math

import pytest

from quant.risk import metric
from quant.risk.metric import AUTO_ANCHOR, DEFAULT_ANCHOR

WEEK = 604_800
ANCHOR = 1_459_728_000  # 2016-04-04T00:00:00Z


def _times(count: int, start: int = ANCHOR) -> list[int]:
    return [start + i * WEEK for i in range(count)]


def test_default_constants_match_v507() -> None:
    assert DEFAULT_ANCHOR == 1_459_728_000
    assert AUTO_ANCHOR == "auto"
    assert metric.METRIC_DEFAULTS == {
        "sma_len": 52,
        "decay": -0.5,
        "sensitivity": 0.004,
        "baseline": 0.30,
        "upper": 4.5,
        "lower": 0.35,
    }
    assert metric.SMOOTHING_DEFAULTS == {"smoothing_len": 4, "ma": "EMA"}
    assert metric.WEIGHT_DEFAULTS == {
        "entry_threshold": 0.24,
        "exit_threshold": 0.76,
        "base": 20.0,
        "exponent": 0.75,
        "cutoff": 0.20,
    }


def test_sma_warms_up_then_averages() -> None:
    assert metric.sma([1, 2, 3, 4], 2) == [None, 1.5, 2.5, 3.5]


def test_sma_rejects_nonpositive_length() -> None:
    with pytest.raises(ValueError):
        metric.sma([1, 2, 3], 0)


def test_scaling_factor_is_1_3_at_the_anchor_and_1_0_when_static() -> None:
    assert metric.scaling_factor(ANCHOR, ANCHOR) == pytest.approx(1.3)
    assert metric.scaling_factor(ANCHOR, None) == 1.0


def test_scaling_factor_uses_elapsed_weeks() -> None:
    got = metric.scaling_factor(ANCHOR + 52 * WEEK, ANCHOR)
    assert got == pytest.approx(math.exp(-0.5 * 52 * 0.004) + 0.3)


def test_metric_is_none_before_the_52w_sma_is_ready() -> None:
    out = metric.relative_risk_metric([100.0] * 60, _times(60), anchor=ANCHOR)
    assert out[:51] == [None] * 51
    assert out[51] is not None


def test_sqrt_damped_log_power_bounds_and_price_independent_baseline() -> None:
    times = _times(60)
    base = metric.baseline_risk_metric(times, anchor=ANCHOR)
    for i in (51, 52, 59):
        sf = metric.scaling_factor(times[i], ANCHOR)
        expected_base = (-math.sqrt(sf) * math.log(0.35)) / (
            sf * math.log(4.5) - math.sqrt(sf) * math.log(0.35)
        )
        assert base[i] == pytest.approx(expected_base)

    # Flat price equals the baseline
    raw_flat = metric.relative_risk_metric([100.0] * 60, times, anchor=ANCHOR)
    assert raw_flat[51] == pytest.approx(base[51])

    # Price right at upper^sf * SMA gives 1.0; right at lower^sqrt(sf) * SMA gives 0.0.
    # For sma_len=10 with 9 bars of 100.0 (sum=900), c = 900*M/(10-M) makes c / SMA == M.
    m_hi = 4.5**1.3
    c_hi = 900.0 * m_hi / (10.0 - m_hi)
    hi_ten = metric.relative_risk_metric(
        [100.0] * 9 + [c_hi], [ANCHOR] * 10, anchor=ANCHOR, sma_len=10
    )
    m_lo = 0.35 ** math.sqrt(1.3)
    c_lo = 900.0 * m_lo / (10.0 - m_lo)
    lo_ten = metric.relative_risk_metric(
        [100.0] * 9 + [c_lo], [ANCHOR] * 10, anchor=ANCHOR, sma_len=10
    )
    assert hi_ten[-1] == pytest.approx(1.0)
    assert lo_ten[-1] == pytest.approx(0.0)


def test_static_metric_reduces_to_plain_log_bounds() -> None:
    out = metric.relative_risk_metric([100.0] * 60, _times(60), anchor=None)
    expected = (-math.log(0.35)) / (math.log(4.5) - math.log(0.35))
    assert out[59] == pytest.approx(expected)


def test_metric_guards_nonpositive_close_and_nonpositive_scaling_factor() -> None:
    closes = [100.0] * 60
    closes[59] = 0.0
    assert metric.relative_risk_metric(closes, _times(60), anchor=ANCHOR)[59] is None

    # A negative baseline override driving sf <= 0 yields None rather than math domain error
    neg_sf = metric.relative_risk_metric(
        [100.0] * 60, _times(60), anchor=ANCHOR, baseline=-2.0
    )
    assert neg_sf[59] is None
    neg_base = metric.baseline_risk_metric(_times(60), anchor=ANCHOR, baseline=-2.0)
    assert neg_base[59] is None


def test_metric_validates_bounds_lengths_and_anchor() -> None:
    with pytest.raises(ValueError):
        metric.relative_risk_metric([1.0, 2.0], [0], anchor=ANCHOR)
    with pytest.raises(ValueError, match="upper must be greater than lower"):
        metric.relative_risk_metric([100.0] * 60, _times(60), upper=0.3, lower=0.5)
    with pytest.raises(ValueError, match="lower must be positive"):
        metric.relative_risk_metric([100.0] * 60, _times(60), upper=2.0, lower=0.0)
    with pytest.raises(ValueError, match="unknown anchor"):
        metric.relative_risk_metric([100.0] * 60, _times(60), anchor="bogus")


def test_auto_volatility_mode_warms_up_and_matches_sliding_rms() -> None:
    # With sma_len=52 and AUTO_VOL_MIN_BARS=52, first valid index is 51 + 51 = 102
    flat = metric.relative_risk_metric([100.0] * 120, _times(120), anchor=AUTO_ANCHOR)
    assert flat[:102] == [None] * 102
    assert flat[102] == pytest.approx(0.5)
    assert metric.baseline_risk_metric(_times(10), anchor=AUTO_ANCHOR) == [0.5] * 10

    # Check exact sliding-208 RMS math on a deterministic varying series (sma_len=2 for compact check)
    closes = [100.0 * (1.0 + 0.15 * ((i % 5) - 2)) for i in range(280)]
    times = _times(280)
    got = metric.relative_risk_metric(closes, times, anchor=AUTO_ANCHOR, sma_len=2)
    avgs = metric.sma(closes, 2)
    # First valid SMA is index 1; 52nd valid SMA is index 52
    assert got[:52] == [None] * 52
    assert got[52] is not None

    # At index 279, window holds the latest 208 squared log deviations (indices 72..279)
    sq = [math.log(closes[j] / float(avgs[j])) ** 2 for j in range(72, 280)]  # type: ignore[arg-type]
    assert len(sq) == 208
    rms = math.sqrt(sum(sq) / 208)
    half_band = 2.35 * rms
    hi = float(avgs[279]) * math.exp(half_band)  # type: ignore[arg-type]
    lo = float(avgs[279]) * math.exp(-half_band)  # type: ignore[arg-type]
    expected = (math.log(closes[279]) - math.log(lo)) / (math.log(hi) - math.log(lo))
    assert got[279] == pytest.approx(expected)


def test_smoothing_defaults_to_ema_4_and_supports_sma() -> None:
    series = [None, 1.0, 2.0, 3.0, 4.0]
    default_out = metric.smoothed_risk_metric(series)
    alpha = 2.0 / 5.0  # length 4
    assert default_out[0] is None
    assert default_out[1] == pytest.approx(1.0)
    assert default_out[2] == pytest.approx(alpha * 2.0 + (1 - alpha) * 1.0)

    sma_out = metric.smoothed_risk_metric(
        [None, None, 1.0, 2.0, 3.0, 4.0], smoothing_len=3, ma="SMA"
    )
    assert sma_out == [None, None, None, None, 2.0, 3.0]


def test_smoothing_rejects_unknown_type_and_nonpositive_length() -> None:
    with pytest.raises(ValueError, match="unknown moving average"):
        metric.smoothed_risk_metric([1.0], ma="WMA")
    with pytest.raises(ValueError, match="smoothing_len must be positive"):
        metric.smoothed_risk_metric([1.0], smoothing_len=0)


def test_threshold_excess_weighting_and_series() -> None:
    # Neutral zone -> None signal, 0.0% weight, None plotted
    assert metric.classify_signal(0.50) is None
    assert metric.entry_exit_weight(0.50) == 0.0

    # Exact thresholds under "<=" and ">=" trigger with 0.0% depth; strict "<" and ">" stay neutral
    assert metric.classify_signal(0.24) == "entry"
    assert metric.entry_exit_weight(0.24) == 0.0
    assert metric.classify_signal(0.24, entry_comparator="<") is None
    assert metric.classify_signal(0.76) == "exit"
    assert metric.entry_exit_weight(0.76) == 0.0
    assert metric.classify_signal(0.76, exit_comparator=">") is None

    # Halfway penetration (m=0.12 -> d=0.5 on entry; m=0.88 -> d=0.5 on exit)
    expected_half = 20.0 * (0.5**0.75)
    assert metric.entry_exit_weight(0.12) == pytest.approx(expected_half)
    assert metric.entry_exit_weight(0.88) == pytest.approx(expected_half)

    # Full penetration (m=0.0 / m=1.0 -> d=1.0 -> 20.0%) and overshoot capped by cutoff=0.20 (20.0%)
    assert metric.entry_exit_weight(0.0) == pytest.approx(20.0)
    assert metric.entry_exit_weight(1.0) == pytest.approx(20.0)
    assert metric.entry_exit_weight(-0.25) == pytest.approx(20.0)
    assert metric.entry_exit_weight(1.25) == pytest.approx(20.0)

    # Plotted series returns None on warm-up/neutral and weight/100 on triggered bars
    plotted = metric.entry_exit_series([None, 0.50, 0.24, 0.12, 0.88, 1.20])
    assert plotted[0] is None
    assert plotted[1] is None
    assert plotted[2] == pytest.approx(0.0)
    assert plotted[3] == pytest.approx(expected_half / 100.0)
    assert plotted[4] == pytest.approx(expected_half / 100.0)
    assert plotted[5] == pytest.approx(0.20)


def test_weighting_rejects_invalid_thresholds_and_parameters() -> None:
    with pytest.raises(ValueError, match="thresholds"):
        metric.entry_exit_weight(0.2, entry_threshold=0.8, exit_threshold=0.7)
    with pytest.raises(ValueError, match="thresholds"):
        metric.entry_exit_weight(0.2, entry_threshold=0.0, exit_threshold=0.7)
    with pytest.raises(ValueError, match="thresholds"):
        metric.entry_exit_weight(0.2, entry_threshold=0.2, exit_threshold=1.0)
    with pytest.raises(ValueError, match="comparator"):
        metric.classify_signal(0.2, entry_comparator="==")
    with pytest.raises(ValueError, match="comparator"):
        metric.classify_signal(0.8, exit_comparator="==")
    with pytest.raises(ValueError, match="base"):
        metric.entry_exit_weight(0.1, base=-1.0)
    with pytest.raises(ValueError, match="exponent"):
        metric.entry_exit_weight(0.1, exponent=0.0)
    with pytest.raises(ValueError, match="cutoff"):
        metric.entry_exit_weight(0.1, cutoff=1.5)
