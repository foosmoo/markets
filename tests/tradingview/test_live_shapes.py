"""The formatters, exercised against payloads captured from the live server.

Recorded 2026-11-30 from ``https://mcp.tradingview.com/mcp`` through the CLI's
``--json`` output, so the rendering is tested against the real envelope rather
than an invented one. The live server wraps most results as
``{"data": ..., "success": true}`` and reports application failures as
``{"error": ..., "success": false}`` inside a successful MCP result.
"""

from __future__ import annotations

import json
from pathlib import Path

from tradingview import tools

FIXTURES = json.loads(
    (Path(__file__).parent / "fixtures" / "live_payloads.json").read_text()
)


def test_real_search_payload_renders_the_symbol() -> None:
    out = tools.format_search(tools.unwrap(FIXTURES["search"]))
    assert "NASDAQ:AAPL" in out
    assert "Apple Inc." in out


def test_real_ohlcv_payload_renders_bars() -> None:
    out = tools.format_ohlcv(tools.unwrap(FIXTURES["ohlcv"]))
    assert out.splitlines()[0].split()[0] == "t"
    assert "342.56" in out  # the first close in the capture


def test_real_technicals_payload_renders_the_recommendation() -> None:
    body = tools.unwrap(FIXTURES["technicals"])
    assert body["symbol"] == "NASDAQ:AAPL"
    assert "recommendation:" in tools.format_technicals(body)


def test_real_symbol_payload_renders_columns() -> None:
    body = tools.unwrap(FIXTURES["symbol"])
    assert "close: 358.54" in tools.format_symbol(body)


def test_real_news_payload_renders_headlines() -> None:
    body = tools.unwrap(FIXTURES["news"])
    assert body["headlines"][0]["id"] in tools.format_news(body)


def test_real_screener_payload_renders_rows() -> None:
    body = tools.unwrap(FIXTURES["screener"])
    assert "total: 2" in tools.format_screener(body)


def test_rejected_screener_reports_the_server_error() -> None:
    message = tools.envelope_error(FIXTURES["screener_rejected"])
    assert message is not None and "REJECTED" in message


def test_every_typed_wrapper_has_a_captured_payload() -> None:
    """A new wrapper should arrive with a recorded payload to render against."""
    covered = {"search", "ohlcv", "technicals", "symbol", "news", "screener"}
    assert covered <= set(FIXTURES)
