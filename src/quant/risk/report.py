"""Reporting for the risk tool: the anchor sweep, cycle readings, signals and overlay.

Pure given bars: :func:`analyse` computes the metric per anchor spec and renders
both a plain-text report and a JSON shape. The overlay also draws the
price-independent baseline, entry/exit threshold guides, and the smoothed line
when asked. No source is touched here.
"""

from __future__ import annotations

import math
import os
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

from quant.risk.candles import Bar
from quant.risk.errors import RiskMetricError
from quant.risk.metric import (
    AUTO_ANCHOR,
    METRIC_DEFAULTS,
    WEIGHT_DEFAULTS,
    baseline_risk_metric,
    classify_signal,
    entry_exit_series,
    entry_exit_weight,
    relative_risk_metric,
    smoothed_risk_metric,
)

SCRIPT_ID = "USER;d75ebf346d9b440f99c09f1d479a8270"
SYMBOL = "INDEX:BTCUSD"

# The analysis windows, as [start, end) ISO dates.
ERAS: tuple[tuple[str, str, str], ...] = (
    ("2009-13", "2009-01-01", "2014-01-01"),
    ("2014-17", "2014-01-01", "2018-01-01"),
    ("2018-21", "2018-01-01", "2022-01-01"),
    ("2022-26", "2022-01-01", "2027-01-01"),
)

# Cycle tops and lows, as (label, ISO date). The date picks the nearest bar.
CYCLE_POINTS: tuple[tuple[str, str], ...] = (
    ("2011 top", "2011-06-06"),
    ("2011 low", "2011-11-14"),
    ("2013 top", "2013-11-25"),
    ("2015 low", "2015-01-12"),
    ("2017 top", "2017-12-11"),
    ("2018 low", "2018-12-10"),
    ("2021 top", "2021-11-08"),
    ("2022 low", "2022-11-14"),
    ("2025 top", "2025-09-29"),
    ("now", "2026-11-30"),
)


def _unix(date: str) -> int:
    return int(
        datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()
    )


def resolve_anchor(spec: str | int | None, bars: Sequence[Bar]) -> int | str | None:
    """Turn an anchor spec into a unix epoch, ``'auto'``, or ``None`` for static.

    Accepts an ISO date (``2016-04-04``), ``chart-start`` (the first bar),
    ``auto``/``auto-vol`` (causal log-volatility scaling), or ``static``/``none``
    (decay off). An unparseable spec is a clear error.
    """
    if spec is None:
        return None
    if isinstance(spec, int):
        return spec
    text = spec.strip()
    lowered = text.lower()
    if lowered in ("static", "none"):
        return None
    if lowered in ("auto", "auto-vol", "auto_vol", "autovol"):
        return AUTO_ANCHOR
    if lowered in ("chart-start", "chart_start", "chartstart"):
        if not bars:
            raise RiskMetricError("the chart-start anchor needs at least one bar")
        return bars[0].t
    try:
        return _unix(text)
    except ValueError as exc:
        raise RiskMetricError(
            f"invalid anchor {spec!r}: use YYYY-MM-DD, 'chart-start', 'auto' or 'static'"
        ) from exc


def _label(spec: str | int | None) -> str:
    if isinstance(spec, int):
        return datetime.fromtimestamp(spec, tz=timezone.utc).strftime("%Y-%m-%d")
    return str(spec)


def nearest(bars: Sequence[Bar], date: str) -> int:
    """The index of the bar closest to ``date``."""
    target = _unix(date)
    return min(range(len(bars)), key=lambda i: abs(bars[i].t - target))


def era_stats(
    bars: Sequence[Bar],
    metric: Sequence[float | None],
    eras: Sequence[tuple[str, str, str]] = ERAS,
) -> list[dict[str, Any]]:
    """Min, max and std dev of the metric within each era window."""
    rows: list[dict[str, Any]] = []
    for name, start, end in eras:
        low, high = _unix(start), _unix(end)
        values = [
            value
            for bar, value in zip(bars, metric)
            if value is not None and low <= bar.t < high
        ]
        if not values:
            rows.append({"era": name, "n": 0, "min": None, "max": None, "std": None})
            continue
        mean = sum(values) / len(values)
        std = math.sqrt(sum((value - mean) ** 2 for value in values) / len(values))
        rows.append(
            {
                "era": name,
                "n": len(values),
                "min": min(values),
                "max": max(values),
                "std": std,
            }
        )
    return rows


def cycle_readings(
    bars: Sequence[Bar],
    metric: Sequence[float | None],
    points: Sequence[tuple[str, str]] = CYCLE_POINTS,
) -> list[dict[str, Any]]:
    """The close and metric at each cycle top/low (nearest bar)."""
    rows: list[dict[str, Any]] = []
    for label, date in points:
        i = nearest(bars, date)
        rows.append(
            {
                "point": label,
                "date": bars[i].date,
                "close": bars[i].close,
                "metric": metric[i],
            }
        )
    return rows


def signal_summary(
    metric: Sequence[float | None],
    *,
    entry_threshold: float = 0.24,
    exit_threshold: float = 0.76,
    base: float = 20.0,
    exponent: float = 0.75,
    cutoff: float = 0.20,
) -> dict[str, Any]:
    """Count entry/exit triggers and summarise the latest non-None bar."""
    entry_bars = 0
    exit_bars = 0
    latest_value: float | None = None
    for value in metric:
        if value is None:
            continue
        latest_value = value
        side = classify_signal(
            value, entry_threshold=entry_threshold, exit_threshold=exit_threshold
        )
        if side == "entry":
            entry_bars += 1
        elif side == "exit":
            exit_bars += 1

    if latest_value is None:
        latest_sig = None
        latest_pct = None
    else:
        latest_sig = (
            classify_signal(
                latest_value,
                entry_threshold=entry_threshold,
                exit_threshold=exit_threshold,
            )
            or "neutral"
        )
        latest_pct = round(
            entry_exit_weight(
                latest_value,
                entry_threshold=entry_threshold,
                exit_threshold=exit_threshold,
                base=base,
                exponent=exponent,
                cutoff=cutoff,
            ),
            3,
        )
    return {
        "entry_bars": entry_bars,
        "exit_bars": exit_bars,
        "latest_signal": latest_sig,
        "latest_weight_pct": latest_pct,
    }


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


def render_table(
    headers: Sequence[str], rows: Sequence[Mapping[str, Any] | Sequence[Any]]
) -> str:
    """A plain-text table, matching the client CLI's renderer."""
    materialised = list(rows)
    if not materialised:
        return "(no rows)"
    grid = [
        [
            _cell(row.get(header) if isinstance(row, Mapping) else row[index])
            for index, header in enumerate(headers)
        ]
        for row in materialised
    ]
    widths = [len(header) for header in headers]
    for cells in grid:
        for index, cell in enumerate(cells):
            widths[index] = max(widths[index], len(cell))
    lines = [
        "  ".join(
            header.ljust(width) for header, width in zip(headers, widths)
        ).rstrip()
    ]
    lines.append("  ".join("-" * width for width in widths))
    for cells in grid:
        lines.append(
            "  ".join(cell.ljust(width) for cell, width in zip(cells, widths)).rstrip()
        )
    return "\n".join(lines)


def analyse(
    symbol: str,
    bars: Sequence[Bar],
    anchors: Sequence[str | int | None],
    *,
    eras: Sequence[tuple[str, str, str]] = ERAS,
    points: Sequence[tuple[str, str]] = CYCLE_POINTS,
    params: Mapping[str, float] | None = None,
    smoothing: str | None = None,
    smoothing_len: int = 4,
    entry_threshold: float = float(WEIGHT_DEFAULTS["entry_threshold"]),
    exit_threshold: float = float(WEIGHT_DEFAULTS["exit_threshold"]),
    weight_params: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    """Compute the anchor sweep and return a text + JSON report, plus the series."""
    settings = {**METRIC_DEFAULTS, **(params or {})}
    w_settings = {
        "base": float(WEIGHT_DEFAULTS["base"]),
        "exponent": float(WEIGHT_DEFAULTS["exponent"]),
        "cutoff": float(WEIGHT_DEFAULTS["cutoff"]),
        **(weight_params or {}),
    }
    closes = [bar.close for bar in bars]
    times = [bar.t for bar in bars]
    specs = [_label(anchor) for anchor in anchors]

    try:
        series: list[tuple[str, list[float | None]]] = []
        for spec, raw_anchor in zip(specs, anchors):
            anchor = resolve_anchor(raw_anchor, bars)
            series.append(
                (spec, relative_risk_metric(closes, times, anchor=anchor, **settings))
            )

        primary_anchor = resolve_anchor(anchors[0], bars) if anchors else None
        baseline_params = {k: v for k, v in settings.items() if k != "sma_len"}
        baseline = baseline_risk_metric(times, anchor=primary_anchor, **baseline_params)
        smoothed = None
        if smoothing and series:
            smoothed = smoothed_risk_metric(
                series[0][1], smoothing_len=smoothing_len, ma=smoothing
            )
        weights = (
            entry_exit_series(
                series[0][1],
                entry_threshold=entry_threshold,
                exit_threshold=exit_threshold,
                **w_settings,
            )
            if series
            else []
        )

        signal_rows: list[dict[str, Any]] = []
        for spec, metric in series:
            summary = signal_summary(
                metric,
                entry_threshold=entry_threshold,
                exit_threshold=exit_threshold,
                **w_settings,
            )
            signal_rows.append({"anchor": spec, **summary})
    except ValueError as exc:
        raise RiskMetricError(str(exc)) from exc

    era_rows: list[dict[str, Any]] = []
    for spec, metric in series:
        row: dict[str, Any] = {"anchor": spec}
        for stat in era_stats(bars, metric, eras):
            row[stat["era"]] = None if stat["std"] is None else round(stat["std"], 3)
        era_rows.append(row)

    point_rows: list[dict[str, Any]] = []
    for label, date in points:
        i = nearest(bars, date)
        row = {"point": label, "date": bars[i].date, "close": round(bars[i].close, 2)}
        for spec, metric in series:
            value = metric[i]
            row[spec] = None if value is None else round(value, 3)
        point_rows.append(row)

    header = f"{symbol}: {len(bars)} weekly bars, {bars[0].date} .. {bars[-1].date}"
    text = "\n\n".join(
        (
            header,
            "Metric std dev per era (lower = less drift and noise):\n"
            + render_table(["anchor", *(name for name, _, _ in eras)], era_rows),
            "Metric at cycle extremes:\n"
            + render_table(["point", "date", "close", *specs], point_rows),
            f"Entry/exit signals (<={entry_threshold:g} / >={exit_threshold:g}):\n"
            + render_table(
                [
                    "anchor",
                    "entry_bars",
                    "exit_bars",
                    "latest_signal",
                    "latest_weight_pct",
                ],
                signal_rows,
            ),
        )
    )
    return {
        "text": text,
        "json": {
            "symbol": symbol,
            "bars": len(bars),
            "first": bars[0].date,
            "last": bars[-1].date,
            "era_std": era_rows,
            "cycle_readings": point_rows,
            "signals": signal_rows,
        },
        "series": series,
        "baseline": baseline,
        "smoothed": smoothed,
        "weights": weights,
    }


def plot_overlay(
    bars: Sequence[Bar],
    series: Sequence[tuple[str, Sequence[float | None]]],
    out_path: os.PathLike[str] | str,
    *,
    baseline: Sequence[float | None] | None = None,
    smoothed: Sequence[float | None] | None = None,
    weights: Sequence[float | None] | None = None,
    entry_threshold: float = float(WEIGHT_DEFAULTS["entry_threshold"]),
    exit_threshold: float = float(WEIGHT_DEFAULTS["exit_threshold"]),
    symbol: str = SYMBOL,
    points: Sequence[tuple[str, str]] = CYCLE_POINTS,
) -> str:
    """Write a price + metric overlay PNG (needs matplotlib)."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    dates = [datetime.fromtimestamp(bar.t, tz=timezone.utc) for bar in bars]
    closes = [bar.close for bar in bars]
    figure, (top, bottom) = plt.subplots(
        2, 1, figsize=(14, 9), sharex=True, height_ratios=[1, 1]
    )
    top.plot(dates, closes, color="black", linewidth=0.8, label="Close")
    top.set_yscale("log")
    top.set_ylabel("Price (log)")
    top.set_title(f"{symbol} — Relative Risk Metric anchor sweep")
    for label, date in points:
        i = nearest(bars, date)
        top.axvline(dates[i], color="grey", linewidth=0.5, alpha=0.4)
        top.annotate(label, (dates[i], closes[i]), fontsize=6, rotation=90, alpha=0.6)
    for label, metric in series:
        bottom.plot(dates, metric, linewidth=0.9, label=f"anchor {label}")
    if baseline is not None:
        bottom.plot(
            dates,
            baseline,
            color="orange",
            linewidth=0.9,
            linestyle=":",
            label="baseline",
        )
    if smoothed is not None:
        bottom.plot(
            dates,
            smoothed,
            color="purple",
            linewidth=0.9,
            linestyle="--",
            label="smoothed",
        )
    if weights is not None and series:
        primary_metric = series[0][1]
        ent_d = [
            dt
            for dt, w, mv in zip(dates, weights, primary_metric)
            if w is not None and mv is not None and mv <= entry_threshold
        ]
        ent_w = [
            w
            for w, mv in zip(weights, primary_metric)
            if w is not None and mv is not None and mv <= entry_threshold
        ]
        ext_d = [
            dt
            for dt, w, mv in zip(dates, weights, primary_metric)
            if w is not None and mv is not None and mv >= exit_threshold
        ]
        ext_w = [
            w
            for w, mv in zip(weights, primary_metric)
            if w is not None and mv is not None and mv >= exit_threshold
        ]
        if ent_d:
            bottom.scatter(
                ent_d, ent_w, s=10, color="green", alpha=0.7, label="entry wt"
            )
        if ext_d:
            bottom.scatter(ext_d, ext_w, s=10, color="red", alpha=0.7, label="exit wt")
    bottom.axhline(entry_threshold, color="green", linewidth=0.6, linestyle="--")
    bottom.axhline(exit_threshold, color="red", linewidth=0.6, linestyle="--")
    bottom.set_ylabel("Risk metric")
    bottom.set_ylim(0.0, 1.1)
    bottom.legend(loc="upper left", fontsize=7, ncol=2)
    figure.tight_layout()
    figure.savefig(out_path, dpi=120)
    plt.close(figure)
    return str(out_path)
