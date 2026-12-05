"""Reporting for the risk tool: the offset sweep, cycle readings and overlay.

Pure given bars: :func:`analyse` computes the metric per offset and renders both
a plain-text report and a JSON shape. No source is touched here.
"""

from __future__ import annotations

import math
import os
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

from quant.risk.candles import Bar
from quant.risk.metric import DEFAULTS, relative_risk_metric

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
    ("2011 low", "2011-11-21"),
    ("2013 top", "2013-12-02"),
    ("2015 low", "2015-01-12"),
    ("2017 top", "2017-12-18"),
    ("2018 low", "2018-12-17"),
    ("2021 top", "2021-11-08"),
    ("2022 low", "2022-11-21"),
    ("2025 top", "2025-09-29"),
    ("now", "2026-11-30"),
)


def _unix(date: str) -> int:
    return int(
        datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()
    )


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
    offsets: Sequence[int],
    *,
    eras: Sequence[tuple[str, str, str]] = ERAS,
    points: Sequence[tuple[str, str]] = CYCLE_POINTS,
    params: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    """Compute the offset sweep once and return both a text and a JSON report."""
    settings = {**DEFAULTS, **(params or {})}
    closes = [bar.close for bar in bars]
    metrics = [
        (offset, relative_risk_metric(closes, offset=offset, **settings))
        for offset in offsets
    ]

    era_rows: list[dict[str, Any]] = []
    for offset, metric in metrics:
        row: dict[str, Any] = {"offset": offset}
        for stat in era_stats(bars, metric, eras):
            row[stat["era"]] = None if stat["std"] is None else round(stat["std"], 3)
        era_rows.append(row)

    point_rows: list[dict[str, Any]] = []
    for label, date in points:
        i = nearest(bars, date)
        row = {"point": label, "date": bars[i].date, "close": round(bars[i].close, 2)}
        for offset, metric in metrics:
            value = metric[i]
            row[f"o{offset}"] = None if value is None else round(value, 3)
        point_rows.append(row)

    header = f"{symbol}: {len(bars)} weekly bars, {bars[0].date} .. {bars[-1].date}"
    text = "\n\n".join(
        (
            header,
            "Metric std dev per era (lower = less drift and noise):\n"
            + render_table(["offset", *(name for name, _, _ in eras)], era_rows),
            "Metric at cycle extremes:\n"
            + render_table(
                ["point", "date", "close", *(f"o{o}" for o in offsets)],
                point_rows,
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
        },
        "metrics": metrics,
    }


def plot_overlay(
    bars: Sequence[Bar],
    metrics: Sequence[tuple[int, Sequence[float | None]]],
    out_path: os.PathLike[str] | str,
    *,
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
    top.set_title(f"{symbol} — Relative Risk Metric offset sweep")
    for label, date in points:
        i = nearest(bars, date)
        top.axvline(dates[i], color="grey", linewidth=0.5, alpha=0.4)
        top.annotate(label, (dates[i], closes[i]), fontsize=6, rotation=90, alpha=0.6)
    for offset, metric in metrics:
        bottom.plot(dates, metric, linewidth=0.9, label=f"offset {offset}")
    bottom.axhline(0.3, color="green", linewidth=0.6, linestyle="--")
    bottom.axhline(0.6, color="red", linewidth=0.6, linestyle="--")
    bottom.set_ylabel("Risk metric")
    bottom.set_ylim(0.0, 1.1)
    bottom.legend(loc="upper left", fontsize=7, ncol=2)
    figure.tight_layout()
    figure.savefig(out_path, dpi=120)
    plt.close(figure)
    return str(out_path)
