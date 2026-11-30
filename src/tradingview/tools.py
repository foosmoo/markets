"""Human-readable rendering of the wrapped tools' payloads.

Each formatter takes the tool's ``structured_content`` and returns a plain-text
block (a table or key/value lines). ``--json`` bypasses all of this.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from typing import Any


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
    lines = [f"symbol: {_cell(payload.get('symbol'))}"]
    for key, value in (payload.get("summary") or {}).items():
        lines.append(f"{key}: {_cell(value)}")
    return "\n".join(lines)


def format_screener(payload: Mapping[str, Any]) -> str:
    data = list(payload.get("data", []))
    headers = tuple(data[0].keys()) if data else ()
    body = table(headers, data) if headers else "(no rows)"
    return f"total: {_cell(payload.get('totalCount'))}\n{body}"


def format_news(payload: Mapping[str, Any]) -> str:
    return table(("id", "title", "published"), payload.get("headlines", []))


def format_symbol(payload: Mapping[str, Any]) -> str:
    lines = [f"symbol: {_cell(payload.get('symbol'))}"]
    for key, value in (payload.get("data") or {}).items():
        lines.append(f"{key}: {_cell(value)}")
    return "\n".join(lines)


def format_tools(payload: Any) -> str:
    return table(
        ("name", "description"),
        [{"name": tool.name, "description": tool.description} for tool in payload],
    )


def format_generic(payload: Any) -> str:
    return json.dumps(payload, indent=2, default=str)


FORMATTERS: dict[str, Any] = {
    "get_ohlcv": format_ohlcv,
    "search_symbols": format_search,
    "get_technicals_rating": format_technicals,
    "run_screener": format_screener,
    "get_news": format_news,
    "get_symbol_data": format_symbol,
}
