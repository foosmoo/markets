"""The pure Relative Risk Metric math (no I/O)."""

from __future__ import annotations

import math

import pytest

from quant.risk import metric


def test_sma_warms_up_then_averages() -> None:
    assert metric.sma([1, 2, 3, 4], 2) == [None, 1.5, 2.5, 3.5]


def test_sma_rejects_nonpositive_length() -> None:
    with pytest.raises(ValueError):
        metric.sma([1, 2, 3], 0)


def test_scaling_factor_is_baseline_plus_one_at_the_offset() -> None:
    assert metric.scaling_factor(242, 242) == pytest.approx(1.9)


def test_metric_is_none_before_the_sma_is_ready() -> None:
    out = metric.relative_risk_metric([100.0] * 45, offset=242)
    assert out[:39] == [None] * 39
    assert out[39] is not None


def test_constant_series_matches_the_closed_form() -> None:
    # close == SMA, so the metric reduces to ln(4) / ln(14 * scaling_factor).
    out = metric.relative_risk_metric([100.0] * 300, offset=242)
    assert out[44] == pytest.approx(0.37845, abs=1e-4)
    assert out[242] == pytest.approx(0.42254, abs=1e-4)
    assert out[242] == pytest.approx(math.log(4) / math.log(14 * 1.9))


def test_metric_is_none_for_a_nonpositive_close() -> None:
    closes = [100.0] * 45
    closes[44] = 0.0
    assert metric.relative_risk_metric(closes, offset=242)[44] is None


def test_raising_the_offset_lowers_the_early_metric() -> None:
    closes = [100.0 + i for i in range(300)]
    early = metric.relative_risk_metric(closes, offset=100)
    late = metric.relative_risk_metric(closes, offset=800)
    assert late[44] < early[44]
