"""Relative Risk Metric: reimplementation, offset sweep and pluggable sources.

The metric is defined by a saved Pine script (``SCRIPT_ID``, "Relative Risk
Metric" v502). It is a pure function of the weekly close, its ``sma_len``-week
SMA and the bar index, so it is reimplemented here (in :mod:`quant.risk.metric`)
to run the analysis offline and to sweep the ``offset`` freely.

    metric         = ln(4 * close / SMA) / ln(14 * scaling_factor)
    scaling_factor = exp(decay * (bar_index - offset) * sensitivity) + baseline

``offset`` is the bar index where the exponential is centred. Bars *before* it
get a larger ``scaling_factor`` (a wider upper bound), so the metric there is
compressed. Raising the offset therefore damps the early, extreme swings and
flattens the cycle-to-cycle drift; lowering it amplifies them.

Price data comes from a pluggable :class:`quant.risk.candles.Source` — the
TradingView MCP (``tvc``), Binance (``binance``), Yahoo (``yahoo``) or a local
CSV (``csv``). Only the selected source's module is imported, so the MCP
dependency stays out of the way unless ``--source tvc`` is used.
"""

from __future__ import annotations

from quant.risk.errors import RiskMetricError

__all__ = ["RiskMetricError"]
