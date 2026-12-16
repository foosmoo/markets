"""Relative Risk Metric (v507): pure math, anchor sweep and pluggable sources.

The metric is defined by the saved Pine script (``SCRIPT_ID``, "Relative Risk
Metric" v507). It normalizes log-price within dynamic bounds around a 52-week
SMA, using either a time-anchored exponential decay (``upper ** sf`` and
``lower ** sqrt(sf)``), causal ``Auto (Volatility)`` log-deviation scaling, or
static bounds (``sf = 1.0``), and computes threshold-excess entry/exit weights.

Price data comes from a pluggable :class:`quant.risk.candles.Source` — the
TradingView MCP (``tvc``), Binance (``binance``), Yahoo (``yahoo``) or a local
CSV (``csv``). Only the selected source's module is imported, so the MCP
dependency stays out of the way unless ``--source tvc`` is used.
"""

from __future__ import annotations

from quant.risk.errors import RiskMetricError

__all__ = ["RiskMetricError"]
