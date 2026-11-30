"""Human-readable rendering of the wrapped tools' payloads.

Each formatter takes the tool's ``structured_content`` and returns a plain-text
block (a table or key/value lines). ``--json`` bypasses all of this.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from typing import Any


def unwrap(payload: Any) -> Any:
    """TradingView wraps most results as ``{"data": ..., "success": true}``."""
    if isinstance(payload, Mapping) and isinstance(payload.get("data"), Mapping):
        return payload["data"]
    return payload


def envelope_error(payload: Any) -> str | None:
    """The message when a tool reports ``{"success": false, "error": ...}``."""
    if isinstance(payload, Mapping) and payload.get("success") is False:
        return str(payload.get("error") or "the tool reported success=false")
    return None


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


def _row_cells(
    row: Mapping[str, Any] | Sequence[Any], headers: Sequence[str]
) -> list[str]:
    if isinstance(row, Mapping):
        return [_cell(row.get(header)) for header in headers]
    return [_cell(value) for value in row]


def table(
    headers: Sequence[str], rows: Iterable[Mapping[str, Any] | Sequence[Any]]
) -> str:
    materialised = list(rows)
    if not materialised:
        return "(no rows)"
    grid = [_row_cells(row, headers) for row in materialised]
    widths = [len(header) for header in headers]
    for cells in grid:
        for index, cell in enumerate(cells):
            widths[index] = max(widths[index], len(cell))
    lines = [
        "  ".join(
            header.ljust(width) for header, width in zip(headers, widths)
        ).rstrip()
    ]
    lines.append("  ".join("-" * width for width in widths))
    for cells in grid:
        lines.append(
            "  ".join(cell.ljust(width) for cell, width in zip(cells, widths)).rstrip()
        )
    return "\n".join(lines)


def _kv(payload: Mapping[str, Any]) -> str:
    return "\n".join(f"{key}: {_cell(value)}" for key, value in payload.items())


def format_ohlcv(payload: Mapping[str, Any]) -> str:
    return table(("t", "o", "h", "l", "c", "v"), payload.get("bars", []))


def format_search(payload: Mapping[str, Any]) -> str:
    return table(("symbol", "description", "exchange"), payload.get("symbols", []))


def format_technicals(payload: Mapping[str, Any]) -> str:
    scalars = [(k, v) for k, v in payload.items() if not isinstance(v, Mapping)]
    sections = [(k, v) for k, v in payload.items() if isinstance(v, Mapping)]
    lines = [f"{key}: {_cell(value)}" for key, value in scalars]
    for name, section in sections:
        lines.append(f"{name}:")
        lines.extend(f"  {key}: {_cell(value)}" for key, value in section.items())
    return "\n".join(lines)


def format_screener(payload: Mapping[str, Any]) -> str:
    rows = list(payload.get("rows", []))
    headers = tuple(rows[0].keys()) if rows else ()
    body = table(headers, rows) if headers else "(no rows)"
    return f"total: {_cell(payload.get('totalCount'))}\n{body}"


def format_news(payload: Mapping[str, Any]) -> str:
    headlines = payload.get("headlines", [])
    rows = [
        {
            "id": item.get("id"),
            "published": item.get("published"),
            "title": item.get("title"),
        }
        for item in headlines
    ]
    return table(("id", "published", "title"), rows)


def format_symbol(payload: Mapping[str, Any]) -> str:
    return _kv(payload)


def format_tools(payload: Any) -> str:
    return table(
        ("name", "description"),
        [{"name": tool.name, "description": tool.description} for tool in payload],
    )


def format_generic(payload: Any) -> str:
    return json.dumps(payload, indent=2, default=str)


FORMATTERS: dict[str, Any] = {
    "mcp-tv-get-ohlcv": format_ohlcv,
    "mcp-tv-search-symbols": format_search,
    "mcp-tv-get-technicals-rating": format_technicals,
    "mcp-tv-run-screener": format_screener,
    "mcp-tv-get-news": format_news,
    "mcp-tv-get-symbol-data": format_symbol,
}
