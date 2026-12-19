"""Option-chain discovery for the Paradex CLI.

The API lists thousands of option markets — 11,508 on testnet at the time of
writing, across 27 underlyings — so nothing is usable without filtering by
underlying, expiry, strike and call/put. This module turns market metadata into
rows and filters them; it does no I/O, so it can be tested without the network.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Iterable, Sequence

MS_PER_DAY: int = 86_400_000

TYPE_ALIASES: dict[str, str] = {
    "C": "CALL",
    "CALL": "CALL",
    "P": "PUT",
    "PUT": "PUT",
}


@dataclass(frozen=True)
class OptionRow:
    """One listed option market, reduced to what discovery needs."""

    symbol: str
    underlying: str
    quote: str
    option_type: str  # CALL | PUT
    strike: float
    expiry_ms: int
    dte: int  # whole days remaining, floored at 0
    tick: str
    size_increment: str
    min_notional: str

    @property
    def expiry_date(self) -> date:
        return datetime.fromtimestamp(self.expiry_ms / 1000, tz=timezone.utc).date()


def _number(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except TypeError, ValueError:
        return None


def _text(value: Any) -> str:
    return "" if value is None else str(value)


def parse_expiry(value: str) -> date:
    """Accept ``YYYY-MM-DD`` or an ISO datetime; returns the UTC date."""
    text = value.strip()
    if text.isdigit():
        return datetime.fromtimestamp(int(text) / 1000, tz=timezone.utc).date()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"invalid expiry {value!r}; use YYYY-MM-DD") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).date()


def parse_types(value: str | None) -> set[str]:
    """Accept ``C``, ``PUT``, ``call,put`` and so on; returns {CALL, PUT}."""
    if not value:
        return set()
    wanted: set[str] = set()
    for part in value.split(","):
        token = part.strip().upper()
        if not token:
            continue
        if token not in TYPE_ALIASES:
            raise ValueError(f"unknown option type {part!r}; use C or P")
        wanted.add(TYPE_ALIASES[token])
    return wanted


def parse_strike_range(value: str | None) -> tuple[float | None, float | None]:
    """Accept ``55000``, ``50000-60000`` or ``50000-``."""
    if not value:
        return None, None
    text = value.strip()
    if "-" in text:
        low, _, high = text.partition("-")
        return (_number(low), _number(high))
    exact = _number(text)
    if exact is None:
        raise ValueError(f"invalid strike {value!r}; use N or MIN-MAX")
    return exact, exact


def build_rows(markets: Iterable[dict[str, Any]], *, now_ms: int) -> list[OptionRow]:
    """Keep the OPTION markets and reduce them to rows, newest expiry last."""
    rows: list[OptionRow] = []
    for market in markets:
        if str(market.get("asset_kind", "")).upper() != "OPTION":
            continue
        strike = _number(market.get("strike_price"))
        expiry = _number(market.get("expiry_at"))
        option_type = str(market.get("option_type", "")).upper()
        if strike is None or expiry is None or option_type not in ("CALL", "PUT"):
            continue
        expiry_ms = int(expiry)
        remaining = expiry_ms - now_ms
        rows.append(
            OptionRow(
                symbol=_text(market.get("symbol")),
                underlying=_text(market.get("base_currency")).upper(),
                quote=_text(market.get("quote_currency")).upper(),
                option_type=option_type,
                strike=strike,
                expiry_ms=expiry_ms,
                dte=max(0, remaining // MS_PER_DAY),
                tick=_text(market.get("price_tick_size")),
                size_increment=_text(market.get("order_size_increment")),
                min_notional=_text(market.get("min_notional")),
            )
        )
    return rows


def filter_rows(
    rows: Sequence[OptionRow],
    *,
    underlying: str | None = None,
    types: set[str] | None = None,
    expiry: date | None = None,
    min_dte: int | None = None,
    max_dte: int | None = None,
    strike_low: float | None = None,
    strike_high: float | None = None,
) -> list[OptionRow]:
    """Apply the discovery filters. Underlying accepts a comma-separated list."""
    wanted_underlyings = (
        {part.strip().upper() for part in underlying.split(",") if part.strip()}
        if underlying
        else set()
    )
    selected: list[OptionRow] = []
    for row in rows:
        if wanted_underlyings and row.underlying not in wanted_underlyings:
            continue
        if types and row.option_type not in types:
            continue
        if expiry is not None and row.expiry_date != expiry:
            continue
        if min_dte is not None and row.dte < min_dte:
            continue
        if max_dte is not None and row.dte > max_dte:
            continue
        if strike_low is not None and row.strike < strike_low:
            continue
        if strike_high is not None and row.strike > strike_high:
            continue
        selected.append(row)
    return selected


def sort_rows(rows: Sequence[OptionRow], key: str = "expiry") -> list[OptionRow]:
    if key == "symbol":
        return sorted(rows, key=lambda row: row.symbol)
    if key == "strike":
        return sorted(
            rows, key=lambda row: (row.strike, row.expiry_ms, row.option_type)
        )
    return sorted(rows, key=lambda row: (row.expiry_ms, row.strike, row.option_type))


def find_symbol(rows: Sequence[OptionRow], symbol: str) -> OptionRow | None:
    wanted = symbol.strip().upper()
    for row in rows:
        if row.symbol.upper() == wanted:
            return row
    return None


__all__ = [
    "MS_PER_DAY",
    "OptionRow",
    "build_rows",
    "filter_rows",
    "find_symbol",
    "parse_expiry",
    "parse_strike_range",
    "parse_types",
    "sort_rows",
]
