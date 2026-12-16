"""The ``risk-metric`` command: fetch from a source, analyse, report."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from typing import Any

from quant.risk import report
from quant.risk.errors import RiskMetricError
from quant.risk.metric import DEFAULT_ANCHORS, SMOOTHING_DEFAULTS, WEIGHT_DEFAULTS
from quant.risk.report import SYMBOL
from quant.risk.sources import NAMES, build_source

SMOOTHING: tuple[str, ...] = ("none", "sma", "ema")
DEFAULT_SMOOTHING_LEN = int(SMOOTHING_DEFAULTS["smoothing_len"])  # type: ignore[arg-type]
DEFAULT_ENTRY_THRESHOLD = float(WEIGHT_DEFAULTS["entry_threshold"])
DEFAULT_EXIT_THRESHOLD = float(WEIGHT_DEFAULTS["exit_threshold"])


def _ma(smoothing: str | None) -> str | None:
    return None if smoothing in (None, "none") else smoothing.upper()


def run(
    *,
    source: str = "tvc",
    symbol: str = SYMBOL,
    interval: str = "1W",
    count: int = 1000,
    anchors: Sequence[str | int | None] = DEFAULT_ANCHORS,
    smoothing: str = "none",
    smoothing_length: int = DEFAULT_SMOOTHING_LEN,
    entry_threshold: float = DEFAULT_ENTRY_THRESHOLD,
    exit_threshold: float = DEFAULT_EXIT_THRESHOLD,
    csv_path: str | None = None,
    plot: str | None = None,
    url: str | None = None,
    limit: int | None = None,
    as_json: bool = False,
    out: Any = None,
) -> int:
    """Fetch from ``source``, analyse and print; returns a process exit code."""
    stream = out or sys.stdout
    try:
        chosen = build_source(source, csv_path=csv_path, url=url, limit=limit)
        bars = chosen.candles(symbol, interval=interval, count=count)
        result = report.analyse(
            symbol,
            bars,
            list(anchors),
            smoothing=_ma(smoothing),
            smoothing_len=smoothing_length,
            entry_threshold=entry_threshold,
            exit_threshold=exit_threshold,
        )
    except RiskMetricError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if as_json:
        print(json.dumps(result["json"], indent=2, default=str), file=stream)
    else:
        print(result["text"], file=stream)
    if plot:
        try:
            report.plot_overlay(
                bars,
                result["series"],
                plot,
                baseline=result["baseline"],
                smoothed=result["smoothed"],
                weights=result["weights"],
                entry_threshold=entry_threshold,
                exit_threshold=exit_threshold,
                symbol=symbol,
            )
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
        prog="risk-metric",
        description="Relative Risk Metric anchor sweep, signals and cycle overlay.",
    )
    parser.add_argument("--source", choices=NAMES, default="tvc")
    parser.add_argument("--symbol", default=SYMBOL)
    parser.add_argument("--interval", default="1W")
    parser.add_argument("--count", type=int, default=1000)
    parser.add_argument(
        "--anchors",
        default=",".join(DEFAULT_ANCHORS),
        help=(
            "comma-separated anchor specs: YYYY-MM-DD, 'chart-start', "
            "'auto' or 'static'"
        ),
    )
    parser.add_argument("--smoothing", choices=SMOOTHING, default="none")
    parser.add_argument(
        "--smoothing-length",
        type=int,
        default=DEFAULT_SMOOTHING_LEN,
        dest="smoothing_length",
    )
    parser.add_argument(
        "--entry-threshold",
        type=float,
        default=DEFAULT_ENTRY_THRESHOLD,
        dest="entry_threshold",
    )
    parser.add_argument(
        "--exit-threshold",
        type=float,
        default=DEFAULT_EXIT_THRESHOLD,
        dest="exit_threshold",
    )
    parser.add_argument("--csv", dest="csv_path", metavar="PATH")
    parser.add_argument("--plot", metavar="PNG", help="write a matplotlib overlay")
    parser.add_argument("--url", default=None, help="MCP server URL (tvc source)")
    parser.add_argument("--json", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    anchors = [part.strip() for part in args.anchors.split(",") if part.strip()]
    url = args.url or os.environ.get("TRADINGVIEW_MCP_URL") or None
    return run(
        source=args.source,
        symbol=args.symbol,
        interval=args.interval,
        count=args.count,
        anchors=anchors,
        smoothing=args.smoothing,
        smoothing_length=args.smoothing_length,
        entry_threshold=args.entry_threshold,
        exit_threshold=args.exit_threshold,
        csv_path=args.csv_path,
        plot=args.plot,
        url=url,
        as_json=args.json,
    )


if __name__ == "__main__":
    raise SystemExit(main())
