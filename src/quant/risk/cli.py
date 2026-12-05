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
from quant.risk.metric import DEFAULT_OFFSETS
from quant.risk.report import SYMBOL
from quant.risk.sources import NAMES, build_source


def run(
    *,
    source: str = "tvc",
    symbol: str = SYMBOL,
    interval: str = "1W",
    count: int = 1000,
    offsets: Sequence[int] = DEFAULT_OFFSETS,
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
    except RiskMetricError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    result = report.analyse(symbol, bars, list(offsets))
    if as_json:
        print(json.dumps(result["json"], indent=2, default=str), file=stream)
    else:
        print(result["text"], file=stream)
    if plot:
        try:
            report.plot_overlay(bars, result["metrics"], plot, symbol=symbol)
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
        description="Relative Risk Metric offset sweep and cycle overlay.",
    )
    parser.add_argument("--source", choices=NAMES, default="tvc")
    parser.add_argument("--symbol", default=SYMBOL)
    parser.add_argument("--interval", default="1W")
    parser.add_argument("--count", type=int, default=1000)
    parser.add_argument(
        "--offsets",
        default=",".join(str(offset) for offset in DEFAULT_OFFSETS),
        help="comma-separated bar-index offsets to compare",
    )
    parser.add_argument("--csv", dest="csv_path", metavar="PATH")
    parser.add_argument("--plot", metavar="PNG", help="write a matplotlib overlay")
    parser.add_argument("--url", default=None, help="MCP server URL (tvc source)")
    parser.add_argument("--json", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    offsets = [int(part) for part in args.offsets.split(",") if part.strip()]
    url = args.url or os.environ.get("TRADINGVIEW_MCP_URL") or None
    return run(
        source=args.source,
        symbol=args.symbol,
        interval=args.interval,
        count=args.count,
        offsets=offsets,
        csv_path=args.csv_path,
        plot=args.plot,
        url=url,
        as_json=args.json,
    )


if __name__ == "__main__":
    raise SystemExit(main())
