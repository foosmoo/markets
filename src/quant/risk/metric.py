"""The Relative Risk Metric math — pure functions, no I/O.

Reimplements the Pine script's ``riskMetricFrom`` and scaling factor. Since v504
the decay is anchored to a *time* (elapsed weeks from an anchor date) rather than
a bar index; since v505 the price-independent *baseline* is a first-class series
and the smoothed line is a moving average of the metric. An opt-in live test pins
all three against the script's own output.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

WEEK = 604_800  # seconds in a week

# The script's BTC preset anchor: 2016-04-04T00:00:00Z.
DEFAULT_ANCHOR = 1_459_728_000

# A spread of anchors for the sweep: the BTC preset, a few earlier dates, and the
# no-decay mode. ``chart-start`` and ``static`` are resolved against the bars.
DEFAULT_ANCHORS: tuple[str, ...] = (
    "2012-01-01",
    "2014-04-01",
    "2016-04-04",
    "2018-01-01",
    "static",
)

MA_TYPES: tuple[str, ...] = ("SMA", "EMA")

# The script's defaults, split so the sweep can pass metric params to
# ``relative_risk_metric`` without the smoothing ones.
METRIC_DEFAULTS: dict[str, float] = {
    "sma_len": 40,
    "decay": -0.8,
    "sensitivity": 0.004,
    "baseline": 0.9,
    "upper": 3.5,
    "lower": 0.25,
}
SMOOTHING_DEFAULTS: dict[str, object] = {"smoothing_len": 10, "ma": "SMA"}


def sma(values: Sequence[float], length: int) -> list[float | None]:
    """A simple moving average; ``None`` until ``length`` values are available."""
    if length <= 0:
        raise ValueError("length must be positive")
    out: list[float | None] = [None] * len(values)
    running = 0.0
    for i, value in enumerate(values):
        running += value
        if i >= length:
            running -= values[i - length]
        if i >= length - 1:
            out[i] = running / length
    return out


def scaling_factor(
    epoch: int,
    anchor: int | None,
    *,
    decay: float = -0.8,
    sensitivity: float = 0.004,
    baseline: float = 0.9,
) -> float:
    """The script's ``scalingFactor``.

    ``anchor`` is a unix-second epoch; ``None`` disables time decay (the
    ``None (Static)`` mode), giving ``1.0``.
    """
    if anchor is None:
        return 1.0
    weeks = (epoch - anchor) / WEEK
    return math.exp(decay * weeks * sensitivity) + baseline


def relative_risk_metric(
    closes: Sequence[float],
    times: Sequence[int],
    *,
    anchor: int | None = DEFAULT_ANCHOR,
    sma_len: int = 40,
    decay: float = -0.8,
    sensitivity: float = 0.004,
    baseline: float = 0.9,
    upper: float = 3.5,
    lower: float = 0.25,
    lowerbound_dynamic: bool = False,
) -> list[float | None]:
    """The metric per bar; ``None`` until the SMA is ready or a price is <= 0."""
    if len(closes) != len(times):
        raise ValueError("closes and times must be the same length")
    averages = sma(closes, sma_len)
    out: list[float | None] = [None] * len(closes)
    for i, close in enumerate(closes):
        average = averages[i]
        if average is None or close <= 0 or average <= 0:
            continue
        factor = scaling_factor(
            times[i],
            anchor,
            decay=decay,
            sensitivity=sensitivity,
            baseline=baseline,
        )
        low = lower * average * (factor if lowerbound_dynamic else 1.0)
        if low <= 0:
            continue
        high = upper * average * factor
        out[i] = (math.log(close) - math.log(low)) / (math.log(high) - math.log(low))
    return out


def baseline_risk_metric(
    times: Sequence[int],
    *,
    anchor: int | None = DEFAULT_ANCHOR,
    decay: float = -0.8,
    sensitivity: float = 0.004,
    baseline: float = 0.9,
    upper: float = 3.5,
    lower: float = 0.25,
    lowerbound_dynamic: bool = False,
) -> list[float | None]:
    """The price-independent baseline: the metric value where price == its SMA.

    Reduces to ``ln(4)/ln(14·scaling_factor)`` (and to a constant in static mode).
    """
    out: list[float | None] = [None] * len(times)
    for i, epoch in enumerate(times):
        factor = scaling_factor(
            epoch,
            anchor,
            decay=decay,
            sensitivity=sensitivity,
            baseline=baseline,
        )
        low = lower * (factor if lowerbound_dynamic else 1.0)
        out[i] = (math.log(1.0) - math.log(low)) / (
            math.log(upper * factor) - math.log(low)
        )
    return out


def smoothed_risk_metric(
    metric: Sequence[float | None],
    *,
    smoothing_len: int = 10,
    ma: str = "SMA",
) -> list[float | None]:
    """A moving average (``SMA`` or ``EMA``) of the metric; ``None`` warms up."""
    if smoothing_len <= 0:
        raise ValueError("smoothing_len must be positive")
    kind = ma.upper()
    if kind not in MA_TYPES:
        raise ValueError(f"unknown moving average {ma!r}; choose from {MA_TYPES}")

    out: list[float | None] = [None] * len(metric)
    if kind == "SMA":
        for i in range(len(metric)):
            if i < smoothing_len - 1:
                continue
            window = metric[i - smoothing_len + 1 : i + 1]
            if any(value is None for value in window):
                continue
            out[i] = sum(window) / smoothing_len  # type: ignore[arg-type]
        return out

    alpha = 2.0 / (smoothing_len + 1.0)
    previous: float | None = None
    for i, value in enumerate(metric):
        if value is None:
            continue
        previous = value if previous is None else alpha * value + (1 - alpha) * previous
        out[i] = previous
    return out
