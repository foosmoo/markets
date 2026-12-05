"""Selectable price-data sources for the risk tool.

:func:`build_source` imports only the chosen source's module, so using
``binance``/``yahoo``/``csv`` never pulls in :mod:`clients.tvc`.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from quant.risk.candles import Source
from quant.risk.errors import RiskMetricError

NAMES: tuple[str, ...] = ("tvc", "binance", "yahoo", "csv")


def build_source(
    name: str = "tvc",
    *,
    csv_path: str | None = None,
    url: str | None = None,
    limit: int | None = None,
    call: Callable[..., Any] | None = None,
) -> Source:
    """Construct one source by name, importing only that source's module."""
    if name == "tvc":
        from quant.risk.sources.tvc import TvcSource

        return TvcSource(url=url, limit=limit, call=call)
    if name == "binance":
        from quant.risk.sources.binance import BinanceSource

        return BinanceSource()
    if name == "yahoo":
        from quant.risk.sources.yahoo import YahooSource

        return YahooSource()
    if name == "csv":
        if not csv_path:
            raise RiskMetricError("the csv source needs --csv PATH")
        from quant.risk.sources.csv import CsvSource

        return CsvSource(csv_path)
    raise RiskMetricError(f"unknown source {name!r}; choose from {', '.join(NAMES)}")
