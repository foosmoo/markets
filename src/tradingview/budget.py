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
from datetime import datetime, timedelta, timezone
from math import ceil
from pathlib import Path

DEFAULT_CAP = 50
RETENTION_DAYS = 14
WARN_FRACTION = 0.8
ENV_STATE_DIR = "TRADINGVIEW_STATE_DIR"
ENV_CAP = "TRADINGVIEW_DAILY_LIMIT"

# Published plan allowances, as of 2026-11-30. They drift, so this is only a
# default: the cap is always overridable and `budget config` is the escape hatch.
PLANS = {
    "essential": 10,
    "legacy": 10,
    "plus": 20,
    "premium": 50,
    "ultimate": 500,
}
AI_ADDON_CAP = 500
STALE_DAYS = 90

SCOPE = (
    "counts calls made by this package only; calls from other MCP clients on the "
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
    """The effective daily cap; :func:`effective_cap` has the precedence."""
    return effective_cap(override)[0]


def effective_cap(override: int | None = None) -> tuple[int, str]:
    """The daily cap and the source that supplied it.

    Precedence: an explicit override, then ``$TRADINGVIEW_DAILY_LIMIT``, then the
    stored configuration, then the built-in default. The source is reported so a
    surprising cap can be traced.
    """
    if override is not None:
        return override, "flag"
    raw = os.environ.get(ENV_CAP)
    if raw:
        try:
            return max(1, int(raw)), "env"
        except ValueError:
            pass
    stored = load_config()
    if stored is not None and isinstance(stored.get("daily_cap"), int):
        return max(1, stored["daily_cap"]), "config"
    return DEFAULT_CAP, "default"


def config_path() -> Path:
    return state_dir() / "budget.json"


_warned: set[str] = set()


def _warn_once(message: str, key: str) -> None:
    if key in _warned:
        return
    _warned.add(key)
    warn(message)


def load_config(path: Path | None = None) -> dict | None:
    """The stored configuration, or ``None`` when absent or unreadable."""
    target = path or config_path()
    try:
        raw = target.read_text()
    except FileNotFoundError:
        return None
    except OSError as exc:
        _warn_once(f"could not read {target}: {exc}", f"read:{target}")
        return None
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        _warn_once(
            f"ignoring an unreadable budget configuration at {target}; using the default",
            f"parse:{target}",
        )
        return None
    return payload if isinstance(payload, dict) else None


def save_config(data: dict, path: Path | None = None) -> None:
    target = path or config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    os.replace(temporary, target)


def plan_cap(plan: str, ai_addon: bool = False) -> int:
    """A plan's published allowance; the AI add-on raises it on any plan."""
    if ai_addon:
        return AI_ADDON_CAP
    return PLANS.get(plan.lower(), DEFAULT_CAP)


def is_stale(configured_at: object, *, now: datetime | None = None) -> bool:
    """Whether a configuration is old enough that its plan numbers bear checking."""
    if not isinstance(configured_at, str) or not configured_at:
        return False
    try:
        when = datetime.fromisoformat(configured_at.replace("Z", "+00:00"))
    except ValueError:
        return False
    return (now or datetime.now(timezone.utc)) - when > timedelta(days=STALE_DAYS)


def config_summary(override: int | None = None) -> dict:
    """The effective cap, its source, and the stored settings behind it."""
    cap_value, source = effective_cap(override)
    stored = load_config() or {}
    configured_at = stored.get("configured_at")
    return {
        "cap": cap_value,
        "source": source,
        "plan": stored.get("plan"),
        "ai_addon": stored.get("ai_addon"),
        "configured_at": configured_at,
        "stale": is_stale(configured_at),
        "config_path": str(config_path()),
    }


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
    cap_value, source = effective_cap(limit)
    configured_at = (load_config() or {}).get("configured_at")
    return {
        "day": utc_day(now),
        "used": used,
        "cap": cap_value,
        "remaining": max(0, cap_value - used),
        "source": source,
        "stale": is_stale(configured_at),
        "scope": SCOPE,
    }
