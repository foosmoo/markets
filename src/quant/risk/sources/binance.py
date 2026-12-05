"""Bars from Binance's public REST API (no credentials).

Only ``BINANCE:*`` symbols exist here, and history starts at the listing
(Aug 2017 for ``BTCUSDT``), so this cannot cover the 2011/2013 cycles.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

import requests

from quant.risk.candles import Bar
from quant.risk.errors import RiskMetricError

BASE_URL = "https://api.binance.com/api/v3/klines"
_INTERVALS = {
    "1m": "1m",
    "5m": "5m",
    "15m": "15m",
    "30m": "30m",
    "1h": "1h",
    "4h": "4h",
    "1D": "1d",
    "1W": "1w",
    "1M": "1M",
}
_MAX_LIMIT = 1000
_TIMEOUT = 30


class BinanceSource:
    name = "binance"

    def __init__(
        self,
        base_url: str = BASE_URL,
        fetch: Callable[[str, Mapping[str, Any]], Any] | None = None,
    ) -> None:
        self.base_url = base_url
        self._fetch = fetch or _get_json

    def candles(
        self, symbol: str, *, interval: str = "1W", count: int = 1000
    ) -> list[Bar]:
        binance_interval = _INTERVALS.get(interval)
        if binance_interval is None:
            raise RiskMetricError(f"binance source: unsupported interval {interval!r}")
        payload = self._fetch(
            self.base_url,
            {
                "symbol": symbol,
                "interval": binance_interval,
                "limit": min(max(count, 1), _MAX_LIMIT),
            },
        )
        if not isinstance(payload, list) or not payload:
            raise RiskMetricError(f"binance source: no bars for {symbol}")
        bars = [_bar(row) for row in payload]
        return bars[-count:] if count > 0 else []


def _bar(row: Any) -> Bar:
    return Bar(
        t=int(row[0]) // 1000,
        open=float(row[1]),
        high=float(row[2]),
        low=float(row[3]),
        close=float(row[4]),
        volume=float(row[5]),
    )


def _get_json(url: str, params: Mapping[str, Any]) -> Any:
    try:
        response = requests.get(
            url,
            params=params,
            timeout=_TIMEOUT,
            headers={"User-Agent": "markets-quant/0.1"},
        )
        response.raise_for_status()
        return response.json()
    except (requests.RequestException, ValueError) as exc:
        raise RiskMetricError(f"binance source: {exc}") from exc
