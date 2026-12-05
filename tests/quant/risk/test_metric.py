"""The pure Relative Risk Metric math (no I/O)."""

from __future__ import annotations

import math

import pytest

from quant.risk import metric
from quant.risk.metric import DEFAULT_ANCHOR

WEEK = 604_800
ANCHOR = 1_459_728_000  # 2016-04-04T00:00:00Z


def _times(count: int, start: int = ANCHOR) -> list[int]:
    return [start + i * WEEK for i in range(count)]


def test_default_anchor_is_the_btc_preset() -> None:
    assert DEFAULT_ANCHOR == 1_459_728_000


def test_sma_warms_up_then_averages() -> None:
    assert metric.sma([1, 2, 3, 4], 2) == [None, 1.5, 2.5, 3.5]


def test_sma_rejects_nonpositive_length() -> None:
    with pytest.raises(ValueError):
        metric.sma([1, 2, 3], 0)


def test_scaling_factor_is_1_9_at_the_anchor_and_1_0_when_static() -> None:
    assert metric.scaling_factor(ANCHOR, ANCHOR) == pytest.approx(1.9)
    assert metric.scaling_factor(ANCHOR, None) == 1.0


def test_scaling_factor_uses_elapsed_weeks() -> None:
    got = metric.scaling_factor(ANCHOR + 52 * WEEK, ANCHOR)
    assert got == pytest.approx(math.exp(-0.8 * 52 * 0.004) + 0.9)


def test_metric_is_none_before_the_sma_is_ready() -> None:
    out = metric.relative_risk_metric([100.0] * 45, _times(45), anchor=ANCHOR)
    assert out[:39] == [None] * 39
    assert out[39] is not None


def test_baseline_is_price_independent() -> None:
    times = _times(60)
    base = metric.baseline_risk_metric(times, anchor=ANCHOR)
    for i in (39, 40, 59):
        factor = metric.scaling_factor(times[i], ANCHOR)
        assert base[i] == pytest.approx(math.log(4) / math.log(14 * factor))
    # a flat price series sits exactly on the baseline
    raw = metric.relative_risk_metric([100.0] * 60, times, anchor=ANCHOR)
    assert raw[39] == pytest.approx(base[39])


def test_static_metric_is_a_plain_log_ratio() -> None:
    out = metric.relative_risk_metric([100.0] * 45, _times(45), anchor=None)
    assert out[44] == pytest.approx(math.log(4) / math.log(14))


def test_metric_is_none_for_a_nonpositive_close() -> None:
    closes = [100.0] * 45
    closes[44] = 0.0
    assert metric.relative_risk_metric(closes, _times(45), anchor=ANCHOR)[44] is None


def test_metric_requires_matching_lengths() -> None:
    with pytest.raises(ValueError):
        metric.relative_risk_metric([1.0, 2.0], [0], anchor=ANCHOR)


def test_smoothing_sma_matches_a_hand_computed_window() -> None:
    series = [None, None, 1.0, 2.0, 3.0, 4.0]
    assert metric.smoothed_risk_metric(series, smoothing_len=3, ma="SMA") == [
        None,
        None,
        None,
        None,
        2.0,
        3.0,
    ]


def test_smoothing_ema_recurses_from_the_first_value() -> None:
    out = metric.smoothed_risk_metric([None, 1.0, 2.0, 3.0], smoothing_len=3, ma="EMA")
    alpha = 2.0 / 4.0
    assert out[1] == pytest.approx(1.0)
    assert out[2] == pytest.approx(alpha * 2 + (1 - alpha) * 1.0)
    assert out[3] == pytest.approx(alpha * 3 + (1 - alpha) * out[2])


def test_smoothing_rejects_an_unknown_type() -> None:
    with pytest.raises(ValueError, match="unknown moving average"):
        metric.smoothed_risk_metric([1.0], ma="WMA")
