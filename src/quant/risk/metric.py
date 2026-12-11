"""The Relative Risk Metric v507 math — pure functions, no I/O.

Reimplements the saved Pine script's ``riskMetricFrom``, ``scalingFactor``,
``Auto (Volatility)`` bounds, smoothing, and threshold-excess entry/exit
weighting. Since v507:

- Bounds use sqrt-damped log-power compression (``upper ** sf`` and
  ``lower ** sqrt(sf)``) over a ``52``-week SMA by default.
- ``anchor = "auto"`` (``AUTO_ANCHOR``) computes a causal sliding ``208``-bar
  (minimum ``52``-bar) root-mean-square of ``ln(close / SMA)`` for universal
  non-BTC scaling with a ``0.5`` baseline.
- Entry/exit weights scale off normalized penetration depth past the active
  threshold (``<= 0.24`` / ``>= 0.76``) rather than raw metric magnitude.
- When optional smoothing is enabled, it defaults to ``EMA(4)``.
"""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Sequence

WEEK = 604_800  # seconds in a week

# The script's BTC preset anchor: 2016-04-04T00:00:00Z.
DEFAULT_ANCHOR = 1_459_728_000
AUTO_ANCHOR = "auto"

AUTO_VOL_WINDOW = 208
AUTO_VOL_MIN_BARS = 52
AUTO_VOL_MULT = 2.35
AUTO_VOL_FLOOR = 1e-4

# A spread of anchors for the sweep: earlier/BTC/later dates, auto-vol, and static.
DEFAULT_ANCHORS: tuple[str, ...] = (
    "2014-04-01",
    "2016-04-04",
    "2018-01-01",
    AUTO_ANCHOR,
    "static",
)

MA_TYPES: tuple[str, ...] = ("SMA", "EMA")
ENTRY_COMPARATORS: tuple[str, ...] = ("<=", "<")
EXIT_COMPARATORS: tuple[str, ...] = (">=", ">")

METRIC_DEFAULTS: dict[str, float] = {
    "sma_len": 52,
    "decay": -0.5,
    "sensitivity": 0.004,
    "baseline": 0.30,
    "upper": 4.5,
    "lower": 0.35,
}
SMOOTHING_DEFAULTS: dict[str, object] = {"smoothing_len": 4, "ma": "EMA"}
WEIGHT_DEFAULTS: dict[str, float] = {
    "entry_threshold": 0.24,
    "exit_threshold": 0.76,
    "base": 20.0,
    "exponent": 0.75,
    "cutoff": 0.20,
}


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
    decay: float = -0.5,
    sensitivity: float = 0.004,
    baseline: float = 0.30,
) -> float:
    """The script's time-decay ``scalingFactor``.

    ``anchor`` is a unix-second epoch; ``None`` disables time decay (the
    ``None (Static)`` mode), giving ``1.0``.
    """
    if anchor is None:
        return 1.0
    weeks = (epoch - anchor) / WEEK
    return math.exp(decay * weeks * sensitivity) + baseline


def _validate_bounds_and_anchor(
    upper: float, lower: float, anchor: int | str | None
) -> None:
    if lower <= 0:
        raise ValueError("lower must be positive")
    if upper <= lower:
        raise ValueError("upper must be greater than lower")
    if isinstance(anchor, str) and anchor != AUTO_ANCHOR:
        raise ValueError(
            f"unknown anchor {anchor!r}; expected epoch, {AUTO_ANCHOR!r} or None"
        )


def _risk_metric_from(price: float, high: float, low: float) -> float:
    return (math.log(price) - math.log(low)) / (math.log(high) - math.log(low))


def relative_risk_metric(
    closes: Sequence[float],
    times: Sequence[int],
    *,
    anchor: int | str | None = DEFAULT_ANCHOR,
    sma_len: int = 52,
    decay: float = -0.5,
    sensitivity: float = 0.004,
    baseline: float = 0.30,
    upper: float = 4.5,
    lower: float = 0.35,
) -> list[float | None]:
    """The metric per bar; ``None`` during warm-up or when inputs are out of domain."""
    if len(closes) != len(times):
        raise ValueError("closes and times must be the same length")
    _validate_bounds_and_anchor(upper, lower, anchor)
    averages = sma(closes, int(sma_len))
    out: list[float | None] = [None] * len(closes)

    if anchor == AUTO_ANCHOR:
        sq_devs: deque[float] = deque(maxlen=AUTO_VOL_WINDOW)
        for i, close in enumerate(closes):
            average = averages[i]
            if average is None or close <= 0 or average <= 0:
                continue
            dev = math.log(close / average)
            sq_devs.append(dev * dev)
            if len(sq_devs) < AUTO_VOL_MIN_BARS:
                continue
            rms = math.sqrt(sum(sq_devs) / len(sq_devs))
            half_band = max(AUTO_VOL_FLOOR, AUTO_VOL_MULT * rms)
            high = average * math.exp(half_band)
            low = average * math.exp(-half_band)
            out[i] = _risk_metric_from(close, high, low)
        return out

    assert anchor is None or isinstance(anchor, int)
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
        if factor <= 0:
            continue
        low = average * (lower ** math.sqrt(factor))
        high = average * (upper**factor)
        if low <= 0 or high <= low:
            continue
        out[i] = _risk_metric_from(close, high, low)
    return out


def baseline_risk_metric(
    times: Sequence[int],
    *,
    anchor: int | str | None = DEFAULT_ANCHOR,
    decay: float = -0.5,
    sensitivity: float = 0.004,
    baseline: float = 0.30,
    upper: float = 4.5,
    lower: float = 0.35,
) -> list[float | None]:
    """The price-independent baseline: the metric value where price == its SMA.

    In ``Auto (Volatility)`` mode the symmetric ``exp(+-half_band)`` bounds center
    ``price == SMA`` at ``0.5`` on every bar.
    """
    _validate_bounds_and_anchor(upper, lower, anchor)
    if anchor == AUTO_ANCHOR:
        return [0.5] * len(times)

    assert anchor is None or isinstance(anchor, int)
    out: list[float | None] = [None] * len(times)
    for i, epoch in enumerate(times):
        factor = scaling_factor(
            epoch,
            anchor,
            decay=decay,
            sensitivity=sensitivity,
            baseline=baseline,
        )
        if factor <= 0:
            continue
        low = lower ** math.sqrt(factor)
        high = upper**factor
        if low <= 0 or high <= low:
            continue
        out[i] = _risk_metric_from(1.0, high, low)
    return out


def smoothed_risk_metric(
    metric: Sequence[float | None],
    *,
    smoothing_len: int = 4,
    ma: str = "EMA",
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


def _validate_weight_params(
    entry_threshold: float,
    exit_threshold: float,
    entry_comparator: str,
    exit_comparator: str,
    base: float,
    exponent: float,
    cutoff: float,
) -> None:
    if not (0.0 < entry_threshold < exit_threshold < 1.0):
        raise ValueError(
            "thresholds must satisfy 0 < entry_threshold < exit_threshold < 1"
        )
    if entry_comparator not in ENTRY_COMPARATORS:
        raise ValueError(
            f"unknown entry comparator {entry_comparator!r}; choose from {ENTRY_COMPARATORS}"
        )
    if exit_comparator not in EXIT_COMPARATORS:
        raise ValueError(
            f"unknown exit comparator {exit_comparator!r}; choose from {EXIT_COMPARATORS}"
        )
    if base < 0.0:
        raise ValueError("base must be non-negative")
    if exponent <= 0.0:
        raise ValueError("exponent must be positive")
    if not (0.0 <= cutoff <= 1.0):
        raise ValueError("cutoff must be between 0 and 1")


def classify_signal(
    value: float,
    *,
    entry_threshold: float = 0.24,
    exit_threshold: float = 0.76,
    entry_comparator: str = "<=",
    exit_comparator: str = ">=",
) -> str | None:
    """Return ``'entry'``, ``'exit'``, or ``None`` (neutral)."""
    _validate_weight_params(
        entry_threshold,
        exit_threshold,
        entry_comparator,
        exit_comparator,
        20.0,
        0.75,
        0.20,
    )
    is_entry = (
        value <= entry_threshold
        if entry_comparator == "<="
        else value < entry_threshold
    )
    if is_entry:
        return "entry"
    is_exit = (
        value >= exit_threshold if exit_comparator == ">=" else value > exit_threshold
    )
    if is_exit:
        return "exit"
    return None


def entry_exit_weight(
    value: float,
    *,
    entry_threshold: float = 0.24,
    exit_threshold: float = 0.76,
    entry_comparator: str = "<=",
    exit_comparator: str = ">=",
    base: float = 20.0,
    exponent: float = 0.75,
    cutoff: float = 0.20,
) -> float:
    """Threshold-excess entry/exit percentage in ``[0.0, cutoff * 100.0]``."""
    _validate_weight_params(
        entry_threshold,
        exit_threshold,
        entry_comparator,
        exit_comparator,
        base,
        exponent,
        cutoff,
    )
    side = classify_signal(
        value,
        entry_threshold=entry_threshold,
        exit_threshold=exit_threshold,
        entry_comparator=entry_comparator,
        exit_comparator=exit_comparator,
    )
    if side is None:
        return 0.0
    if side == "entry":
        depth = max(0.0, (entry_threshold - value) / entry_threshold)
    else:
        depth = max(0.0, (value - exit_threshold) / (1.0 - exit_threshold))
    if depth == 0.0:
        return 0.0
    return min(base * (depth**exponent), cutoff * 100.0)


def entry_exit_series(
    metric: Sequence[float | None],
    *,
    entry_threshold: float = 0.24,
    exit_threshold: float = 0.76,
    entry_comparator: str = "<=",
    exit_comparator: str = ">=",
    base: float = 20.0,
    exponent: float = 0.75,
    cutoff: float = 0.20,
) -> list[float | None]:
    """Plotted entry/exit fraction (``weight / 100``) per bar; ``None`` when neutral."""
    _validate_weight_params(
        entry_threshold,
        exit_threshold,
        entry_comparator,
        exit_comparator,
        base,
        exponent,
        cutoff,
    )
    out: list[float | None] = [None] * len(metric)
    for i, value in enumerate(metric):
        if value is None:
            continue
        side = classify_signal(
            value,
            entry_threshold=entry_threshold,
            exit_threshold=exit_threshold,
            entry_comparator=entry_comparator,
            exit_comparator=exit_comparator,
        )
        if side is None:
            continue
        pct = entry_exit_weight(
            value,
            entry_threshold=entry_threshold,
            exit_threshold=exit_threshold,
            entry_comparator=entry_comparator,
            exit_comparator=exit_comparator,
            base=base,
            exponent=exponent,
            cutoff=cutoff,
        )
        out[i] = pct / 100.0
    return out
