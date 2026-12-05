"""Read bars from a local CSV: a date column, a close, optional OHLCV.

Recognised headers (case-insensitive): ``date``/``time``/``t`` and
``close``/``c`` are required; ``open``/``high``/``low``/``volume`` (or their
first letters) are optional and default to the close / 0.
"""

from __future__ import annotations

import csv
from datetime import datetime, timezone
from pathlib import Path

from quant.risk.candles import Bar
from quant.risk.errors import RiskMetricError

_DATE_KEYS = ("date", "time", "t")
_OPEN_KEYS = ("open", "o")
_HIGH_KEYS = ("high", "h")
_LOW_KEYS = ("low", "l")
_CLOSE_KEYS = ("close", "c")
_VOLUME_KEYS = ("volume", "v")


class CsvSource:
    name = "csv"

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def candles(
        self, symbol: str, *, interval: str = "1W", count: int = 1000
    ) -> list[Bar]:
        if not self.path.exists():
            raise RiskMetricError(f"csv source: no file at {self.path}")
        with self.path.open(newline="") as handle:
            reader = csv.DictReader(handle)
            columns = {
                (name or "").strip().lower(): name for name in (reader.fieldnames or [])
            }
            date_col = _pick(columns, _DATE_KEYS)
            close_col = _pick(columns, _CLOSE_KEYS)
            if date_col is None or close_col is None:
                raise RiskMetricError(
                    "csv source: the file needs a date column and a close column"
                )
            bars = [
                _row(
                    row,
                    date_col,
                    close_col,
                    _pick(columns, _OPEN_KEYS),
                    _pick(columns, _HIGH_KEYS),
                    _pick(columns, _LOW_KEYS),
                    _pick(columns, _VOLUME_KEYS),
                )
                for row in reader
                if row.get(date_col) and row.get(close_col)
            ]
        if not bars:
            raise RiskMetricError(f"csv source: {self.path} has no usable rows")
        return bars[-count:] if count > 0 else []


def _pick(columns: dict[str, str], keys: tuple[str, ...]) -> str | None:
    for key in keys:
        if key in columns:
            return columns[key]
    return None


def _row(
    row: dict[str, str],
    date_col: str,
    close_col: str,
    open_col: str | None,
    high_col: str | None,
    low_col: str | None,
    volume_col: str | None,
) -> Bar:
    close = float(row[close_col])
    return Bar(
        t=_parse_date(row[date_col]),
        open=_optional(row, open_col, close),
        high=_optional(row, high_col, close),
        low=_optional(row, low_col, close),
        close=close,
        volume=_optional(row, volume_col, 0.0),
    )


def _optional(row: dict[str, str], column: str | None, default: float) -> float:
    if column is None or not row.get(column):
        return float(default)
    return float(row[column])


def _parse_date(text: str) -> int:
    text = text.strip()
    try:
        return int(
            datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()
        )
    except ValueError:
        moment = int(float(text))
        return moment // 1000 if moment > 10**12 else moment
