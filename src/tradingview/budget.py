"""A local ledger of MCP tool calls, to stay inside the plan's daily budget.

TradingView's Premium plan allows 50 MCP server requests per day, and the wire
exposes no balance: the ``x-ratelimit-*`` headers are a short-window request
counter that recovers within a session. So the CLI records the calls it makes
here and reports them.

The count is partial by construction — calls made from other MCP clients on the
same account are invisible — and ``summary()`` says so.
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timezone
from math import ceil
from pathlib import Path

DEFAULT_CAP = 50
RETENTION_DAYS = 14
WARN_FRACTION = 0.8
ENV_STATE_DIR = "TRADINGVIEW_STATE_DIR"
ENV_CAP = "TRADINGVIEW_DAILY_LIMIT"

SCOPE = (
    "counts calls made by this CLI only; calls from other MCP clients on the "
    "same account are not included"
)


def state_dir() -> Path:
    """Where the ledger lives: ``$TRADINGVIEW_STATE_DIR``, else the XDG state dir."""
    override = os.environ.get(ENV_STATE_DIR)
    if override:
        return Path(override)
    base = os.environ.get("XDG_STATE_HOME")
    root = Path(base) if base else Path.home() / ".local" / "state"
    return root / "tradingview"


def ledger_path() -> Path:
    return state_dir() / "usage.json"


def cap(override: int | None = None) -> int:
    """The daily call cap: an explicit value, else the env, else Premium's 50."""
    if override is not None:
        return override
    raw = os.environ.get(ENV_CAP)
    if raw:
        try:
            return max(1, int(raw))
        except ValueError:
            return DEFAULT_CAP
    return DEFAULT_CAP


def utc_day(timestamp: float | None = None) -> str:
    """The UTC day a call belongs to. TradingView's own reset is undocumented."""
    return datetime.fromtimestamp(
        time.time() if timestamp is None else timestamp, tz=timezone.utc
    ).strftime("%Y-%m-%d")


def warn(message: str) -> None:
    """Warnings go to stderr, as they do for the other tools."""
    print(f"warning: {message}", file=sys.stderr)


def _read(path: Path) -> list[dict]:
    try:
        raw = path.read_text()
    except OSError:
        return []
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return []
    calls = payload.get("calls") if isinstance(payload, dict) else None
    if not isinstance(calls, list):
        return []
    return [call for call in calls if isinstance(call, dict)]


def _write(path: Path, calls: list[dict]) -> None:
    # Write then replace, so a crash mid-write cannot truncate the ledger.
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps({"calls": calls}, indent=2) + "\n")
    os.replace(temporary, path)


def _day_of(call: dict) -> str | None:
    stamp = call.get("t")
    return utc_day(stamp) if isinstance(stamp, (int, float)) else None


def _trim(calls: list[dict], now: float) -> list[dict]:
    cutoff = now - RETENTION_DAYS * 86400
    return [
        call
        for call in calls
        if isinstance(call.get("t"), (int, float)) and call["t"] >= cutoff
    ]


def calls_today(*, now: float | None = None, path: Path | None = None) -> int:
    day = utc_day(now)
    return sum(1 for call in _read(path or ledger_path()) if _day_of(call) == day)


def record(
    tool: str, outcome: str, *, now: float | None = None, path: Path | None = None
) -> tuple[int, int] | None:
    """Append one dispatched call.

    Returns ``(before, after)`` counts for today, or ``None`` when the ledger
    could not be written — bookkeeping must never break the call itself.
    """
    target = path or ledger_path()
    stamp = time.time() if now is None else now
    day = utc_day(stamp)
    try:
        calls = _read(target)
        before = sum(1 for call in calls if _day_of(call) == day)
        calls.append({"t": stamp, "tool": tool, "outcome": outcome})
        _write(target, _trim(calls, stamp))
    except OSError as exc:
        warn(f"could not record the MCP call in {target}: {exc}")
        return None
    return before, before + 1


def note_call(
    tool: str,
    outcome: str,
    *,
    limit: int | None = None,
    now: float | None = None,
    path: Path | None = None,
) -> None:
    """Record a dispatched call and warn if it crossed a budget threshold."""
    counts = record(tool, outcome, now=now, path=path)
    if counts is None:
        return
    before, after = counts
    cap_value = cap(limit)
    for threshold in sorted({ceil(cap_value * WARN_FRACTION), cap_value}):
        if before < threshold <= after:
            if threshold >= cap_value:
                warn(
                    f"daily MCP call cap reached: {after} of {cap_value} used today; "
                    "it resets at 00:00 UTC"
                )
            else:
                warn(
                    f"{after} of {cap_value} MCP calls used today — approaching the "
                    "daily cap (it resets at 00:00 UTC)"
                )


def summary(
    *, now: float | None = None, limit: int | None = None, path: Path | None = None
) -> dict:
    """Today's usage against the cap, with the scope caveat attached."""
    used = calls_today(now=now, path=path)
    cap_value = cap(limit)
    return {
        "day": utc_day(now),
        "used": used,
        "cap": cap_value,
        "remaining": max(0, cap_value - used),
        "scope": SCOPE,
    }
