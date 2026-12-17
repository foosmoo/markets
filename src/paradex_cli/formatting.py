"""Shared context, output container, formatting, and pagination helpers."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Sequence

from paradex_cli.client import DEFAULT_TIMEOUT, jsonable


@dataclass(frozen=True)
class Context:
    env: str
    credentials_path: Path
    timeout: float = DEFAULT_TIMEOUT
    auth_mode: str = "interactive"


@dataclass
class Output:
    data: Any
    message: str | None = None
    headers: tuple[str, ...] = ()
    rows: tuple[tuple[Any, ...], ...] = ()
    right: tuple[int, ...] = ()
    exit_code: int = 0


def format_table(
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    *,
    right: Sequence[int] = (),
) -> str:
    """Render a plain-text table with per-column alignment."""
    cells = [[("" if value is None else str(value)) for value in row] for row in rows]
    widths = [len(header) for header in headers]
    for row in cells:
        for index, cell in enumerate(row):
            if index < len(widths):
                widths[index] = max(widths[index], len(cell))

    right_set = set(right)

    def render(row: Sequence[str]) -> str:
        parts = []
        for index, cell in enumerate(row):
            if index >= len(widths):
                parts.append(cell)
            elif index in right_set:
                parts.append(cell.rjust(widths[index]))
            else:
                parts.append(cell.ljust(widths[index]))
        return "  ".join(parts).rstrip()

    lines = [render(headers), "  ".join("-" * width for width in widths)]
    lines.extend(render(row) for row in cells)
    return "\n".join(lines)


def format_key_values(items: Sequence[tuple[str, Any]]) -> str:
    width = max((len(key) for key, _ in items), default=0)
    return "\n".join(f"{key.rjust(width)}  {value}" for key, value in items)


def fmt_num(value: Any, digits: int = 4) -> str:
    if value is None or value == "":
        return "-"
    try:
        return f"{float(value):,.{digits}f}"
    except TypeError, ValueError:
        return str(value)


def fmt_exact(value: Any) -> str:
    """Format a numeric string without rounding away significant decimals."""
    if value is None or value == "":
        return "-"
    from decimal import Decimal, InvalidOperation

    try:
        dec = Decimal(str(value).strip())
    except InvalidOperation, ValueError:
        return str(value)
    text = f"{dec:,f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def fmt_pct(value: Any, digits: int = 2) -> str:
    if value is None or value == "":
        return "-"
    try:
        return f"{float(value) * 100:.{digits}f}%"
    except TypeError, ValueError:
        return str(value)


def fmt_ts(milliseconds: Any) -> str:
    if milliseconds is None or milliseconds == "":
        return "-"
    try:
        stamp = int(milliseconds) / 1000
    except TypeError, ValueError:
        return str(milliseconds)
    return datetime.fromtimestamp(stamp, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")


def parse_time(value: str | None, default: int) -> int:
    """Parse an ISO-8601 timestamp or a unix-millisecond value."""
    if value is None:
        return default
    text = value.strip()
    if text.isdigit():
        return int(text)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(
            f"invalid time {value!r}; use ISO 8601 or unix milliseconds"
        ) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return int(parsed.timestamp() * 1000)


def print_output(output: Output, as_json: bool) -> None:
    if as_json:
        print(json.dumps(jsonable(output.data), indent=2, sort_keys=True))
    elif output.message is not None:
        print(output.message)
    elif output.headers:
        if not output.rows:
            print("No results.")
        else:
            print(format_table(output.headers, output.rows, right=output.right))
    elif isinstance(output.data, str):
        print(output.data)
    else:
        print(json.dumps(jsonable(output.data), indent=2, sort_keys=True))


def _api(client: Any) -> Any:
    """Return the underlying REST client for either SDK client shape."""
    return getattr(client, "api_client", client)


def _paginate(fetch: Callable[[dict], dict], params: dict, limit: int) -> list[dict]:
    results: list[dict] = []
    cursor: str | None = None
    while len(results) < limit:
        page_params = dict(params)
        page_params["page_size"] = min(100, limit - len(results))
        if cursor:
            page_params["cursor"] = cursor
        response = fetch(page_params)
        results.extend(response.get("results") or [])
        cursor = response.get("next")
        if not cursor:
            break
    return results[:limit]


def _filter_csv(value: str | None) -> set[str] | None:
    if not value:
        return None
    return {part.strip().upper() for part in value.split(",") if part.strip()}


def _sort_by(results: list[dict], key: str, *, reverse: bool = False) -> list[dict]:
    return sorted(results, key=lambda item: item.get(key) or "", reverse=reverse)


__all__ = [
    "Context",
    "Output",
    "_api",
    "_filter_csv",
    "_paginate",
    "_sort_by",
    "fmt_num",
    "fmt_pct",
    "fmt_ts",
    "format_key_values",
    "format_table",
    "parse_time",
    "print_output",
]
