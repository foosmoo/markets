"""The Relative Risk Metric math — pure functions, no I/O.

Ported verbatim from the Pine script's ``scalingFactor`` / ``riskMetricFrom``;
see :mod:`quant.risk` for the formula. An opt-in live test pins this against the
script's own output.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

# The script's defaults, taken from its metainfo.
DEFAULTS: dict[str, float] = {
    "sma_len": 40,
    "decay": -0.8,
    "sensitivity": 0.004,
    "baseline": 0.9,
    "upper": 3.5,
    "lower": 0.25,
}
DEFAULT_OFFSET = 242
DEFAULT_OFFSETS: tuple[int, ...] = (0, 100, 242, 400, 600, 800)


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
    index: int,
    offset: int,
    *,
    decay: float = -0.8,
    sensitivity: float = 0.004,
    baseline: float = 0.9,
) -> float:
    """The script's ``scalingFactor`` for a bar index and offset."""
    return math.exp(decay * (index - offset) * sensitivity) + baseline


def relative_risk_metric(
    closes: Sequence[float],
    *,
    offset: int = DEFAULT_OFFSET,
    sma_len: int = 40,
    decay: float = -0.8,
    sensitivity: float = 0.004,
    baseline: float = 0.9,
    upper: float = 3.5,
    lower: float = 0.25,
) -> list[float | None]:
    """The metric per bar; ``None`` until the SMA is ready or a price is <= 0."""
    averages = sma(closes, sma_len)
    out: list[float | None] = [None] * len(closes)
    for i, close in enumerate(closes):
        average = averages[i]
        if average is None or close <= 0 or average <= 0:
            continue
        factor = scaling_factor(
            i,
            offset,
            decay=decay,
            sensitivity=sensitivity,
            baseline=baseline,
        )
        low = math.log(lower * average)
        high = math.log(upper * average * factor)
        out[i] = (math.log(close) - low) / (high - low)
    return out
