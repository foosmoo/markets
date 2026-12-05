"""Bars from Yahoo Finance via yfinance (imported lazily)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from quant.risk.candles import Bar
from quant.risk.errors import RiskMetricError

_INTERVALS = {"1h": "1h", "1D": "1d", "1W": "1wk", "1M": "1mo"}


class YahooSource:
    name = "yahoo"

    def __init__(self, ticker: Callable[[str], Any] | None = None) -> None:
        # ``ticker`` is the test seam: a callable(symbol) -> a yfinance Ticker.
        self._ticker = ticker

    def candles(
        self, symbol: str, *, interval: str = "1W", count: int = 1000
    ) -> list[Bar]:
        yahoo_interval = _INTERVALS.get(interval)
        if yahoo_interval is None:
            raise RiskMetricError(f"yahoo source: unsupported interval {interval!r}")
        history = self._history(symbol, yahoo_interval)
        if history is None or len(history) == 0:
            raise RiskMetricError(f"yahoo source: no bars for {symbol}")
        bars = [_bar(index, row) for index, row in history.iterrows()]
        return bars[-count:] if count > 0 else []

    def _history(self, symbol: str, interval: str) -> Any:
        if self._ticker is not None:
            return self._ticker(symbol).history(period="max", interval=interval)
        import yfinance

        return yfinance.Ticker(symbol).history(period="max", interval=interval)


def _bar(index: Any, row: Any) -> Bar:
    moment = (
        index.tz_localize("UTC").timestamp()
        if index.tzinfo is None
        else index.timestamp()
    )
    return Bar(
        t=int(moment),
        open=float(row["Open"]),
        high=float(row["High"]),
        low=float(row["Low"]),
        close=float(row["Close"]),
        volume=float(row.get("Volume", 0) or 0),
    )
