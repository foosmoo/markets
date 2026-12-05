"""Bars and the source protocol that supplies them."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol, runtime_checkable

WEEK = 604_800


@dataclass(frozen=True)
class Bar:
    """One OHLCV bar; ``t`` is the open time in unix seconds."""

    t: int
    open: float
    high: float
    low: float
    close: float
    volume: float

    @property
    def date(self) -> str:
        return datetime.fromtimestamp(self.t, tz=timezone.utc).strftime("%Y-%m-%d")


@runtime_checkable
class Source(Protocol):
    """Supplies OHLCV bars. ``name`` identifies the source to the CLI."""

    name: str

    def candles(
        self, symbol: str, *, interval: str = "1W", count: int = 1000
    ) -> list[Bar]:
        """Return up to ``count`` most-recent bars, oldest first."""
        ...
