#!/usr/bin/env python3
"""
Synthetic IBIT / Multi-Session Intraday Slicer for Binance BTCUSDT.
Partitions 24/7 5m klines into US_AH, APAC, EU_LDN, US_RTH (09:30-16:00 ET),
and the 15:00-16:00 ET CME BRRNY fixing window.
Persists deduplicated monthly 5m klines and point-in-time checkpoint snapshots.
"""

from __future__ import annotations

import json
import math
import os
import time
from datetime import date, datetime, timedelta, timezone
from functools import cache
from pathlib import Path
from typing import Any, Final
from zoneinfo import ZoneInfo

import exchange_calendars as xcals
import numpy as np
import pandas as pd
import requests

# Dedicated Binance public market-data endpoint (no API key required)
BINANCE_KLINES_URL: Final[str] = "https://data-api.binance.vision/api/v3/klines"
NY_TZ: Final[str] = "America/New_York"
NY_ZONE: Final[ZoneInfo] = ZoneInfo(NY_TZ)
# Data lives at the repository root (gitignored); override with IBP_DATA_DIR.
DATA_DIR: Final[Path] = Path(
    os.environ.get("IBP_DATA_DIR", Path(__file__).resolve().parents[3] / "data")
)
RTH_OPEN_MINS: Final[int] = 9 * 60 + 30
RTH_CLOSE_MINS: Final[int] = 16 * 60


@cache
def nyse_calendar() -> xcals.ExchangeCalendar:
    return xcals.get_calendar("XNYS")


def rth_close_minutes(cycle_dates: pd.Series) -> pd.Series:
    """
    Maps each ET cycle date to its NYSE close in minutes from 00:00 ET
    (960 normally, 780 on 13:00 early-close days) or NaN when the market is closed.
    """
    cal = nyse_calendar()
    closes: dict[date, float] = {}
    for d in pd.unique(cycle_dates):
        ts = pd.Timestamp(d)
        if ts < cal.first_session or ts > cal.last_session or not cal.is_session(ts):
            closes[d] = np.nan
            continue
        close_et = cal.session_close(ts).tz_convert(NY_TZ)
        closes[d] = float(close_et.hour * 60 + close_et.minute)
    return cycle_dates.map(closes)


def previous_trading_day(d: date) -> date | None:
    cal = nyse_calendar()
    ts = pd.Timestamp(d)
    if ts <= cal.first_session or ts > cal.last_session:
        return None
    return cal.date_to_session(ts - pd.Timedelta(days=1), direction="previous").date()


def fetch_binance_klines(
    symbol: str = "BTCUSDT",
    interval: str = "5m",
    days_back: int = 21,
) -> pd.DataFrame:
    """Paginates forward from `days_back` to now, returning a UTC->NY timezone DataFrame."""
    now_utc = datetime.now(timezone.utc)
    start_dt = now_utc - timedelta(days=days_back)
    start_ms = int(start_dt.timestamp() * 1000)
    end_ms = int(now_utc.timestamp() * 1000)

    all_rows: list[list] = []
    session = requests.Session()

    while start_ms < end_ms:
        params = {
            "symbol": symbol,
            "interval": interval,
            "startTime": start_ms,
            "endTime": end_ms,
            "limit": 1000,
        }
        resp = session.get(BINANCE_KLINES_URL, params=params, timeout=10)
        resp.raise_for_status()
        batch = resp.json()
        if not batch:
            break

        all_rows.extend(batch)
        last_open_ms = int(batch[-1][0])
        # Advance by 1ms past the last candle's open time to avoid duplicates
        start_ms = last_open_ms + 1
        if len(batch) < 1000:
            break
        time.sleep(0.05)

    cols = [
        "open_ms",
        "open",
        "high",
        "low",
        "close",
        "base_vol",
        "close_ms",
        "quote_vol",
        "trades",
        "taker_buy_base",
        "taker_buy_quote",
        "ignore",
    ]
    df = pd.DataFrame(all_rows, columns=cols).drop(columns=["ignore"])
    df = (
        df.drop_duplicates(subset=["open_ms"])
        .sort_values("open_ms")
        .reset_index(drop=True)
    )

    float_cols = [
        "open",
        "high",
        "low",
        "close",
        "base_vol",
        "quote_vol",
        "taker_buy_base",
        "taker_buy_quote",
    ]
    df[float_cols] = df[float_cols].astype(float)
    df["open_ms"] = df["open_ms"].astype("int64")
    df["close_ms"] = df["close_ms"].astype("int64")
    df["trades"] = df["trades"].astype("int64")

    # Convert UTC milliseconds to DST-aware America/New_York timestamps
    df["dt_utc"] = pd.to_datetime(df["open_ms"], unit="ms", utc=True)
    df["dt_et"] = df["dt_utc"].dt.tz_convert(NY_TZ)

    # Drop the currently forming (incomplete) 5m candle
    if not df.empty and df.iloc[-1]["close_ms"] > int(
        datetime.now(timezone.utc).timestamp() * 1000
    ):
        df = df.iloc[:-1].copy()

    return df


def assign_sessions(df: pd.DataFrame) -> pd.DataFrame:
    """
    Tags each 5m candle with:
      1. `et_cycle_date`: anchored at 16:00 ET (so 16:00 ET Day T-1 -> 15:55 ET Day T share Day T).
      2. `is_trading_cycle`: True when the cycle date is an NYSE session (excludes weekends and holidays).
      3. `rth_close_mins`: that session's close in minutes from 00:00 ET (780 on 13:00 early closes).
      4. `session`: US_AH, APAC, EU_LDN, or US_RTH. On early-close days US_RTH ends at the
         early close and the remainder of the afternoon is tagged US_AH.
      5. `is_brrny`: True for 15:00 - 16:00 ET (CME CF BRRNY fixing hour).
    """
    out = df.copy()
    ny_wall = out["dt_et"].dt.tz_localize(None)

    # +8h shifts 16:00:00 ET to 00:00:00 of the next calendar date
    out["et_cycle_date"] = (ny_wall + pd.Timedelta(hours=8)).dt.date
    out["rth_close_mins"] = rth_close_minutes(out["et_cycle_date"])
    out["is_trading_cycle"] = out["rth_close_mins"].notna()

    # Minutes from midnight in New York wall-clock time
    mins = ny_wall.dt.hour * 60 + ny_wall.dt.minute
    rth_close = out["rth_close_mins"].fillna(RTH_CLOSE_MINS)

    # Session boundaries in minutes from 00:00 ET:
    # 03:00 = 180, 09:30 = 570, 15:00 = 900, 16:00 = 960, 20:00 = 1200
    conds = [
        (mins >= rth_close) & (mins < 1200),  # RTH close (normally 16:00) - 20:00 ET
        (mins >= 1200) | (mins < 180),  # 20:00 - 03:00 ET
        (mins >= 180) & (mins < 570),  # 03:00 - 09:30 ET
        (mins >= 570) & (mins < rth_close),  # 09:30 - RTH close ET
    ]
    choices = ["US_AH", "APAC", "EU_LDN", "US_RTH"]
    out["session"] = np.select(conds, choices, default="OTHER")
    out["is_brrny"] = (mins >= 900) & (mins < 960)

    return out


def summarize_window(slice_df: pd.DataFrame, hours: float) -> dict[str, float]:
    """Calculates Open-to-Close %, High-Low Range %, Hourly Vol ($M), and Taker Buy %."""
    if slice_df.empty:
        return {
            "open": np.nan,
            "close": np.nan,
            "ret_pct": np.nan,
            "range_pct": np.nan,
            "vol_m_per_hr": np.nan,
            "taker_buy_pct": np.nan,
        }
    o = float(slice_df["open"].iloc[0])
    c = float(slice_df["close"].iloc[-1])
    high = float(slice_df["high"].max())
    low = float(slice_df["low"].min())
    q_vol = float(slice_df["quote_vol"].sum())
    tb_vol = float(slice_df["taker_buy_quote"].sum())

    return {
        "open": o,
        "close": c,
        "ret_pct": ((c - o) / o) * 100.0,
        "range_pct": ((high - low) / o) * 100.0,
        "vol_m_per_hr": (q_vol / 1e6) / max(hours, 0.0833),
        "taker_buy_pct": (tb_vol / q_vol * 100.0) if q_vol > 0 else np.nan,
    }


def build_daily_session_table(df: pd.DataFrame) -> pd.DataFrame:
    """
    Builds an NYSE-session table comparing Overnight Gap (spanning weekends and holidays)
    against US_AH/Wknd, APAC, EU_LDN, US_RTH (09:30-16:00 ET), and the 15:00-16:00 ET BRRNY fix.
    """
    records: list[dict[str, Any]] = []
    trading_df = df[df["is_trading_cycle"]]

    for cycle_date, grp in trading_df.groupby("et_cycle_date"):
        rth = grp[grp["session"] == "US_RTH"]
        rth_hours = (float(grp["rth_close_mins"].iloc[0]) - RTH_OPEN_MINS) / 60.0
        # Require a complete US_RTH session (78 five-minute candles, or 42 on a 13:00 early close)
        if len(rth) < round(rth_hours * 12):
            # Skip incomplete current day, partial first day, or days with missing klines
            continue

        apac = grp[grp["session"] == "APAC"]
        eu = grp[grp["session"] == "EU_LDN"]
        brrny = grp[grp["is_brrny"]]
        off_hours_same_cycle = grp[grp["session"] != "US_RTH"]

        off_hours_present = len(off_hours_same_cycle) / 12.0

        s_apac = (
            summarize_window(apac, len(apac) / 12.0)
            if len(apac) >= 80
            else summarize_window(pd.DataFrame(), 7.0)
        )
        s_eu = (
            summarize_window(eu, len(eu) / 12.0)
            if len(eu) >= 75
            else summarize_window(pd.DataFrame(), 6.5)
        )
        s_rth = summarize_window(rth, rth_hours)
        s_brrny = summarize_window(brrny, 1.0)
        s_off = (
            summarize_window(off_hours_same_cycle, off_hours_present)
            if off_hours_present >= 16.0
            else {"vol_m_per_hr": np.nan}
        )

        records.append(
            {
                "date": cycle_date,
                "dow": pd.to_datetime(cycle_date).strftime("%a"),
                "rth_open": s_rth["open"],
                "rth_close": s_rth["close"],
                "apac_open": float(apac["open"].iloc[0]) if len(apac) >= 80 else np.nan,
                "apac_ret%": s_apac["ret_pct"],
                "eu_ret%": s_eu["ret_pct"],
                "us_rth_ret%": s_rth["ret_pct"],
                "brrny_1h_ret%": s_brrny["ret_pct"],
                "rth_range%": s_rth["range_pct"],
                "rth_vol_M/hr": s_rth["vol_m_per_hr"],
                "off_vol_M/hr": s_off["vol_m_per_hr"],
                "rth_taker_buy%": s_rth["taker_buy_pct"],
            }
        )

    res = pd.DataFrame(records)
    if res.empty:
        return res

    # Exact IBIT Overnight Gap: Prior NYSE Session RTH Close -> Current RTH Open (09:30 ET).
    # The prior session comes from the NYSE calendar, so Mondays span Friday's close and
    # post-holiday sessions span the holiday. If that session's klines are incomplete the gap is
    # left NaN rather than silently stretched across multiple sessions.
    close_by_date = dict(zip(res["date"], res["rth_close"]))
    res["prev_date"] = res["date"].map(previous_trading_day)
    res["prev_rth_close"] = (
        res["prev_date"].map(lambda d: close_by_date.get(d, np.nan)).astype(float)
    )
    res["us_ah_wknd_ret%"] = (
        (res["apac_open"] - res["prev_rth_close"]) / res["prev_rth_close"]
    ) * 100.0
    res["ibit_ovn_gap%"] = (
        (res["rth_open"] - res["prev_rth_close"]) / res["prev_rth_close"]
    ) * 100.0

    cols_order = [
        "date",
        "dow",
        "prev_date",
        "ibit_ovn_gap%",
        "us_ah_wknd_ret%",
        "apac_ret%",
        "eu_ret%",
        "us_rth_ret%",
        "brrny_1h_ret%",
        "rth_range%",
        "rth_vol_M/hr",
        "off_vol_M/hr",
        "rth_taker_buy%",
    ]
    return res[cols_order]


def print_live_tracker(df: pd.DataFrame) -> dict[str, Any]:
    """
    Measures all 5m candles elapsed since the last completed NYSE session's US_RTH close
    (16:00 ET, or 13:00 ET on early-close days).
    Prints and returns the live developing IBIT overnight/weekend gap, range, hourly volume, and taker buy %.
    """
    trading_rth = df[df["is_trading_cycle"] & (df["session"] == "US_RTH")]
    if trading_rth.empty:
        return {}

    # Find the last cycle date with a full US_RTH session (78 candles, 42 on early closes)
    rth_counts = trading_rth.groupby("et_cycle_date").size()
    expected = (
        trading_rth.groupby("et_cycle_date")["rth_close_mins"]
        .first()
        .sub(RTH_OPEN_MINS)
        .div(5)
    )
    full_dates = rth_counts[rth_counts >= expected].index
    if len(full_dates) == 0:
        return {}

    last_full_date = full_dates[-1]
    last_rth_df = trading_rth[trading_rth["et_cycle_date"] == last_full_date]
    anchor_close = float(last_rth_df["close"].iloc[-1])
    anchor_close_ms = int(last_rth_df["close_ms"].iloc[-1])

    # Slice all 5m candles after that 16:00 ET close
    live_slice = df[df["open_ms"] > anchor_close_ms]
    if live_slice.empty:
        return {}

    hours_elapsed = len(live_slice) / 12.0
    curr_price = float(live_slice["close"].iloc[-1])
    last_dt_et = live_slice["dt_et"].iloc[-1].strftime("%Y-%m-%d %H:%M %Z")
    high_p = float(live_slice["high"].max())
    low_p = float(live_slice["low"].min())
    live_gap_pct = ((curr_price - anchor_close) / anchor_close) * 100.0
    live_range_pct = ((high_p - low_p) / anchor_close) * 100.0

    q_vol = float(live_slice["quote_vol"].sum())
    tb_vol = float(live_slice["taker_buy_quote"].sum())
    vol_m_hr = (q_vol / 1e6) / hours_elapsed
    tb_pct = (tb_vol / q_vol * 100.0) if q_vol > 0 else np.nan

    print("\n=== LIVE DEVELOPING GAP (SINCE LAST RTH CLOSE) ===")
    close_mins = int(last_rth_df["rth_close_mins"].iloc[0])
    close_hhmm = f"{close_mins // 60:02d}:{close_mins % 60:02d}"
    print(f"Anchor RTH Close ({last_full_date} {close_hhmm} ET) : ${anchor_close:,.2f}")
    print(
        f"Latest 5m Close  ({last_dt_et}) : ${curr_price:,.2f} ({hours_elapsed:.1f}h elapsed)"
    )
    print(
        f"Developing IBIT Gap  : {live_gap_pct:+.2f}%  (Range: {live_range_pct:.2f}% | Low: ${low_p:,.2f} - High: ${high_p:,.2f})"
    )
    print(f"Developing Flow      : ${vol_m_hr:,.1f}M/hr | Taker Buy: {tb_pct:.1f}%")

    return {
        "anchor_rth_date": str(last_full_date),
        "anchor_rth_close": anchor_close,
        "latest_close_et": last_dt_et,
        "latest_price": curr_price,
        "hours_elapsed": round(hours_elapsed, 2),
        "developing_ibit_gap_pct": round(live_gap_pct, 4),
        "developing_range_pct": round(live_range_pct, 4),
        "low_price": low_p,
        "high_price": high_p,
        "vol_m_per_hr": round(vol_m_hr, 3),
        "taker_buy_pct": round(tb_pct, 2) if pd.notna(tb_pct) else None,
    }


def infer_checkpoint_tag(now_et: datetime) -> str:
    """Labels the run with the nearest scheduled checkpoint (within +/-10 mins) or 'manual'."""
    hhmm = now_et.hour * 60 + now_et.minute
    checkpoints = {
        "0302ET": 3 * 60 + 2,
        "0932ET": 9 * 60 + 32,
        "1502ET": 15 * 60 + 2,
        "1602ET": 16 * 60 + 2,
        "2002ET": 20 * 60 + 2,
    }
    for tag, target_mins in checkpoints.items():
        if abs(hhmm - target_mins) <= 10:
            return tag
    return "manual"


def _sanitize_for_json(obj: Any) -> Any:
    """Recursively converts NaN/Inf floats and numpy scalars into strict JSON-safe Python types."""
    if isinstance(obj, dict):
        return {k: _sanitize_for_json(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_for_json(v) for v in obj]
    if isinstance(obj, (float, np.floating)):
        val = float(obj)
        return None if (math.isnan(val) or math.isinf(val)) else val
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    return obj


def persist_run(
    raw_df: pd.DataFrame,
    daily_table: pd.DataFrame,
    live_state: dict[str, Any],
    diagnostics: dict[str, Any],
) -> tuple[Path, Path]:
    """
    1. Merges closed 5m klines into monthly gzipped CSVs in data/klines_5m/ (deduplicated on open_ms).
    2. Saves a point-in-time JSON snapshot to data/runs/YYYYMMDD/<unix_ms>_<tag>.json.
    """
    klines_dir = DATA_DIR / "klines_5m"
    klines_dir.mkdir(parents=True, exist_ok=True)

    store_df = raw_df.copy()
    store_df["ym"] = store_df["dt_utc"].dt.strftime("%Y-%m")
    last_kline_path = klines_dir

    for ym, month_grp in store_df.groupby("ym"):
        chunk = month_grp.drop(columns=["ym"])
        csv_path = klines_dir / f"{ym}.csv.gz"

        if csv_path.exists():
            existing = pd.read_csv(csv_path)
            existing["dt_utc"] = pd.to_datetime(
                existing["open_ms"], unit="ms", utc=True
            )
            existing["dt_et"] = existing["dt_utc"].dt.tz_convert(NY_TZ)
            chunk = (
                pd.concat([existing, chunk], ignore_index=True)
                .drop_duplicates(subset=["open_ms"], keep="last")
                .sort_values("open_ms")
                .reset_index(drop=True)
            )
        chunk.to_csv(csv_path, index=False, compression="gzip")
        last_kline_path = csv_path

    # Write point-in-time run snapshot
    now_utc = datetime.now(timezone.utc)
    now_et = now_utc.astimezone(NY_ZONE)
    unix_ms = int(now_utc.timestamp() * 1000)
    date_folder = now_et.strftime("%Y%m%d")
    tag = infer_checkpoint_tag(now_et)

    run_dir = DATA_DIR / "runs" / date_folder
    run_dir.mkdir(parents=True, exist_ok=True)
    snap_path = run_dir / f"{unix_ms}_{tag}.json"

    serializable_table = daily_table.copy()
    for col in ("date", "prev_date"):
        serializable_table[col] = serializable_table[col].map(
            lambda d: d.isoformat() if d else None
        )

    payload = _sanitize_for_json(
        {
            "meta": {
                "unix_ms": unix_ms,
                "utc_iso": now_utc.isoformat(),
                "et_iso": now_et.isoformat(),
                "checkpoint": tag,
                "symbol": "BTCUSDT",
                "interval": "5m",
            },
            "live_developing_gap": live_state,
            "regime_diagnostics": diagnostics,
            "daily_sessions": serializable_table.to_dict(orient="records"),
        }
    )

    with snap_path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)

    return last_kline_path, snap_path


def main() -> None:
    print("Fetching 5m BTCUSDT klines from Binance public data API...")
    raw_df = fetch_binance_klines(symbol="BTCUSDT", interval="5m", days_back=21)
    tagged_df = assign_sessions(raw_df)
    table = build_daily_session_table(tagged_df)

    if table.empty:
        print("Insufficient data for a full session cycle.")
        return

    pd.set_option("display.max_columns", None)
    pd.set_option("display.width", 160)
    pd.set_option(
        "display.float_format", lambda x: f"{x:+.2f}" if pd.notna(x) else "   NaN"
    )

    # Format volume and taker buy columns without +/- signs
    fmt_table = table.copy()
    pct_cols = [
        "ibit_ovn_gap%",
        "us_ah_wknd_ret%",
        "apac_ret%",
        "eu_ret%",
        "us_rth_ret%",
        "brrny_1h_ret%",
    ]
    for col in pct_cols:
        fmt_table[col] = fmt_table[col].map(
            lambda x: f"{x:+.2f}%" if pd.notna(x) else "  N/A "
        )
    fmt_table["rth_range%"] = fmt_table["rth_range%"].map(lambda x: f"{x:.2f}%")
    fmt_table["rth_vol_M/hr"] = fmt_table["rth_vol_M/hr"].map(
        lambda x: f"${x:,.1f}M" if pd.notna(x) else "  N/A "
    )
    fmt_table["off_vol_M/hr"] = fmt_table["off_vol_M/hr"].map(
        lambda x: f"${x:,.1f}M" if pd.notna(x) else "  N/A "
    )
    fmt_table["rth_taker_buy%"] = fmt_table["rth_taker_buy%"].map(lambda x: f"{x:.1f}%")

    print("\n=== SYNTHETIC IBIT (US RTH 09:30-16:00 ET) vs. GLOBAL SESSIONS ===")
    print(fmt_table.to_string(index=False))

    # Regime summary diagnostics
    valid = table.dropna(subset=["ibit_ovn_gap%", "us_rth_ret%"])
    valid_vol = table.dropna(subset=["rth_vol_M/hr", "off_vol_M/hr"])
    same_dir = float(
        (np.sign(valid["ibit_ovn_gap%"]) == np.sign(valid["us_rth_ret%"])).mean()
        * 100.0
    )
    vol_ratio = float((valid_vol["rth_vol_M/hr"] / valid_vol["off_vol_M/hr"]).mean())

    diagnostics = {
        "mean_abs_ovn_gap_pct": round(float(valid["ibit_ovn_gap%"].abs().mean()), 4),
        "mean_abs_us_rth_pct": round(float(table["us_rth_ret%"].abs().mean()), 4),
        "mean_abs_brrny_fix_pct": round(float(table["brrny_1h_ret%"].abs().mean()), 4),
        "gap_continuation_rate_pct": round(same_dir, 2),
        "gap_fade_rate_pct": round(100.0 - same_dir, 2),
        "rth_vol_multiplier": round(vol_ratio, 3),
    }

    print("\n=== REGIME DIAGNOSTICS ===")
    print(
        f"Mean Abs Overnight Gap (16:00->09:30 ET): {diagnostics['mean_abs_ovn_gap_pct']:.2f}%"
    )
    print(
        f"Mean Abs US RTH Move   (09:30->16:00 ET): {diagnostics['mean_abs_us_rth_pct']:.2f}%"
    )
    print(
        f"Mean Abs BRRNY Fix     (15:00->16:00 ET): {diagnostics['mean_abs_brrny_fix_pct']:.2f}%"
    )
    print(
        f"Gap Continuation Rate  (RTH == OVN sign): {same_dir:.1f}% (Fade Rate: {100.0 - same_dir:.1f}%)"
    )
    print(f"US RTH Hourly Volume Multiplier vs Off-Hrs: {vol_ratio:.2f}x")

    live_state = print_live_tracker(tagged_df)
    kline_path, snap_path = persist_run(raw_df, table, live_state, diagnostics)
    print(f"\n[Cache] Updated klines : {kline_path.relative_to(DATA_DIR.parent)}")
    print(f"[Cache] Saved snapshot : {snap_path.relative_to(DATA_DIR.parent)}")


if __name__ == "__main__":
    main()
