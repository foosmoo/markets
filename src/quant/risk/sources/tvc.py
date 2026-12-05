"""Bars from the TradingView MCP, through the :mod:`clients.tvc` client.

The ``clients.tvc`` import is deferred into :meth:`TvcSource._mcp_call`, so
selecting another source never imports the MCP client.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from typing import Any

from quant.risk.candles import Bar
from quant.risk.errors import RiskMetricError

# Kept local so this module imports nothing from ``clients``; the value matches
# ``clients.tvc.auth.DEFAULT_SERVER_URL``.
DEFAULT_URL = "https://mcp.tradingview.com/mcp"


class TvcSource:
    name = "tvc"

    def __init__(
        self,
        url: str | None = None,
        limit: int | None = None,
        call: Callable[[str, Mapping[str, Any]], Any] | None = None,
    ) -> None:
        self.url = url or DEFAULT_URL
        self.limit = limit
        self._call = call

    def candles(
        self, symbol: str, *, interval: str = "1W", count: int = 1000
    ) -> list[Bar]:
        call = self._call or self._mcp_call
        payload = call(
            "mcp-tv-get-ohlcv",
            {"symbol": symbol, "interval": interval, "count": count},
        )
        if not isinstance(payload, Mapping):
            raise RiskMetricError(
                f"tvc source: unexpected payload {type(payload).__name__}"
            )
        if payload.get("success") is False:
            raise RiskMetricError(
                str(payload.get("error") or "the server reported success=false")
            )
        raw = payload.get("bars") or []
        if not raw:
            raise RiskMetricError(f"tvc source: no bars for {symbol}")
        bars = [_bar(item) for item in raw]
        return bars[-count:] if count > 0 else []

    def _mcp_call(self, tool: str, arguments: Mapping[str, Any]) -> Any:
        from clients.tvc.client import call_tool, structured_content

        result = asyncio.run(
            call_tool(self.url, tool, dict(arguments), limit=self.limit)
        )
        return structured_content(result)


def _bar(item: Mapping[str, Any]) -> Bar:
    moment = int(item["t"])
    if moment > 10**12:  # the server sometimes returns milliseconds
        moment //= 1000
    return Bar(
        t=moment,
        open=float(item["o"]),
        high=float(item["h"]),
        low=float(item["l"]),
        close=float(item["c"]),
        volume=float(item.get("v") or 0.0),
    )
