"""Relative Risk Metric analysis: reimplementation, offset sweep, cycle overlay.

The metric is defined by a saved Pine script (``SCRIPT_ID``, "Relative Risk
Metric" v502). It is a pure function of the weekly close, its ``sma_len``-week
SMA and the bar index, so it is reimplemented here to run the analysis offline
(no MCP calls spent) and to sweep the ``offset`` freely. An opt-in live test
pins this reimplementation against the script itself.

    metric         = ln(4 * close / SMA) / ln(14 * scaling_factor)
    scaling_factor = exp(decay * (bar_index - offset) * sensitivity) + baseline

``offset`` is the bar index where the exponential is centred. Bars *before* it
get a larger ``scaling_factor`` (a wider upper bound), so the metric there is
compressed. Raising the offset therefore damps the early, extreme swings and
flattens the cycle-to-cycle drift; lowering it amplifies them.

The only networked step is :func:`fetch_ohlcv`; everything else is pure and
tested with synthetic series.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from tradingview import tools
from tradingview.auth import DEFAULT_SERVER_URL

WEEK = 604_800
SCRIPT_ID = "USER;d75ebf346d9b440f99c09f1d479a8270"
SYMBOL = "INDEX:BTCUSD"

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


class RiskMetricError(RuntimeError):
    """The analysis could not run: the fetch failed or returned nothing usable."""


@dataclass(frozen=True)
class Bar:
    """One OHLCV bar; ``t`` is the open time in unix seconds."""

    t: int
    open: float
    high: float
    low: float
    close: float
    volume: float

    @property
    def date(self) -> str:
        return datetime.fromtimestamp(self.t, tz=timezone.utc).strftime("%Y-%m-%d")


def _unix(date: str) -> int:
    return int(
        datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()
    )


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
            + tools.table(["offset", *(name for name, _, _ in eras)], era_rows),
            "Metric at cycle extremes:\n"
            + tools.table(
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


def fetch_ohlcv(
    symbol: str,
    *,
    interval: str = "1W",
    count: int = 1000,
    url: str = DEFAULT_SERVER_URL,
    limit: int | None = None,
    call: Callable[[str, Mapping[str, Any]], Any] | None = None,
) -> list[Bar]:
    """Fetch OHLCV bars via the TradingView MCP, or an injected ``call``.

    ``call`` is ``(tool, arguments) -> structured payload`` and is what tests
    stub; the default reaches the real MCP through :mod:`tradingview.client`.
    Raises :class:`RiskMetricError` on an error envelope or an empty result, so
    a degraded fetch is never silently substituted.
    """
    if call is None:

        def call(tool: str, arguments: Mapping[str, Any]) -> Any:
            from tradingview.client import call_tool, structured_content

            result = asyncio.run(call_tool(url, tool, dict(arguments), limit=limit))
            return structured_content(result)

    payload = call(
        "mcp-tv-get-ohlcv",
        {"symbol": symbol, "interval": interval, "count": count},
    )
    if not isinstance(payload, Mapping):
        raise RiskMetricError(f"{symbol}: unexpected payload {type(payload).__name__}")
    error = tools.envelope_error(payload)
    if error is not None:
        raise RiskMetricError(error)
    raw = payload.get("bars") or []
    if not raw:
        raise RiskMetricError(f"{symbol}: the server returned no bars")
    bars: list[Bar] = []
    for item in raw:
        moment = int(item["t"])
        if moment > 10**12:  # the server sometimes returns milliseconds
            moment //= 1000
        bars.append(
            Bar(
                t=moment,
                open=float(item["o"]),
                high=float(item["h"]),
                low=float(item["l"]),
                close=float(item["c"]),
                volume=float(item.get("v") or 0.0),
            )
        )
    return bars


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


def run(
    *,
    symbol: str = SYMBOL,
    interval: str = "1W",
    count: int = 1000,
    offsets: Sequence[int] = DEFAULT_OFFSETS,
    plot: str | None = None,
    url: str = DEFAULT_SERVER_URL,
    limit: int | None = None,
    as_json: bool = False,
    out: Any = None,
) -> int:
    """Fetch, analyse and print; returns a process exit code."""
    stream = out or sys.stdout
    try:
        bars = fetch_ohlcv(symbol, interval=interval, count=count, url=url, limit=limit)
    except RiskMetricError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    report = analyse(symbol, bars, list(offsets))
    if as_json:
        print(json.dumps(report["json"], indent=2, default=str), file=stream)
    else:
        print(report["text"], file=stream)
    if plot:
        try:
            plot_overlay(bars, report["metrics"], plot, symbol=symbol)
        except ImportError:
            print(
                "error: --plot needs matplotlib (pip install matplotlib)",
                file=sys.stderr,
            )
            return 1
        print(f"wrote {plot}", file=sys.stderr)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tradingview risk-metric",
        description="Relative Risk Metric offset sweep and cycle overlay.",
    )
    parser.add_argument("--symbol", default=SYMBOL)
    parser.add_argument("--interval", default="1W")
    parser.add_argument("--count", type=int, default=1000)
    parser.add_argument(
        "--offsets",
        default=",".join(str(offset) for offset in DEFAULT_OFFSETS),
        help="comma-separated bar-index offsets to compare",
    )
    parser.add_argument("--plot", metavar="PNG", help="write a matplotlib overlay")
    parser.add_argument("--url", default=None, help="MCP server URL")
    parser.add_argument("--json", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    offsets = [int(part) for part in args.offsets.split(",") if part.strip()]
    url = args.url or os.environ.get("TRADINGVIEW_MCP_URL") or DEFAULT_SERVER_URL
    return run(
        symbol=args.symbol,
        interval=args.interval,
        count=args.count,
        offsets=offsets,
        plot=args.plot,
        url=url,
        as_json=args.json,
    )


if __name__ == "__main__":
    raise SystemExit(main())
