from datetime import date

import numpy as np
import pandas as pd
import pytest

from quant.ibp import btc_slicer
from quant.ibp.btc_slicer import (
    NY_TZ,
    assign_sessions,
    build_daily_session_table,
    persist_run,
    print_live_tracker,
)


def make_klines(start_et: str, end_et: str) -> pd.DataFrame:
    """Synthetic closed 5m klines with a strictly rising price (open of candle i = 100 + 0.01 * i)."""
    idx = pd.date_range(
        pd.Timestamp(start_et, tz=NY_TZ),
        pd.Timestamp(end_et, tz=NY_TZ),
        freq="5min",
        inclusive="left",
    )
    n = len(idx)
    open_ms = (
        (idx.tz_convert("UTC") - pd.Timestamp("1970-01-01", tz="UTC"))
        // pd.Timedelta(milliseconds=1)
    ).astype("int64")
    opens = 100.0 + 0.01 * np.arange(n)
    df = pd.DataFrame(
        {
            "open_ms": open_ms,
            "open": opens,
            "high": opens + 0.02,
            "low": opens - 0.02,
            "close": opens + 0.01,
            "base_vol": 1.0,
            "close_ms": open_ms + 299_999,
            "quote_vol": 1_000_000.0,
            "trades": 10,
            "taker_buy_base": 0.5,
            "taker_buy_quote": 500_000.0,
        }
    )
    df["dt_utc"] = pd.to_datetime(df["open_ms"], unit="ms", utc=True)
    df["dt_et"] = df["dt_utc"].dt.tz_convert(NY_TZ)
    return df


def row_at(tagged: pd.DataFrame, wall_et: str) -> pd.Series:
    return tagged[tagged["dt_et"] == pd.Timestamp(wall_et, tz=NY_TZ)].iloc[0]


def rth_close_price(tagged: pd.DataFrame, cycle: date) -> float:
    rth = tagged[(tagged["et_cycle_date"] == cycle) & (tagged["session"] == "US_RTH")]
    return float(rth["close"].iloc[-1])


def test_session_tagging_regular_day():
    tagged = assign_sessions(make_klines("2026-11-22 20:00", "2026-11-24 00:00"))

    assert row_at(tagged, "2026-11-23 03:00")["session"] == "EU_LDN"
    assert row_at(tagged, "2026-11-23 09:30")["session"] == "US_RTH"
    brrny = row_at(tagged, "2026-11-23 15:55")
    assert brrny["session"] == "US_RTH" and brrny["is_brrny"]
    ah = row_at(tagged, "2026-11-23 16:00")
    assert ah["session"] == "US_AH" and ah["et_cycle_date"] == date(2026, 11, 24)
    assert row_at(tagged, "2026-11-23 20:00")["session"] == "APAC"


def test_holiday_excluded_and_early_close_truncates_rth():
    tagged = assign_sessions(make_klines("2026-11-25 20:00", "2026-11-28 00:00"))

    # Thanksgiving: BTC trades but NYSE is closed
    assert not row_at(tagged, "2026-11-26 10:00")["is_trading_cycle"]

    # Day after Thanksgiving closes at 13:00 ET
    assert row_at(tagged, "2026-11-27 12:55")["session"] == "US_RTH"
    after_close = row_at(tagged, "2026-11-27 13:00")
    assert after_close["session"] == "US_AH"
    assert after_close["et_cycle_date"] == date(2026, 11, 27)
    # BRRNY fixing hour is still 15:00-16:00 ET
    assert row_at(tagged, "2026-11-27 15:00")["is_brrny"]


def test_gap_spans_holiday_using_previous_session_close():
    tagged = assign_sessions(make_klines("2026-11-23 16:00", "2026-11-28 00:00"))
    table = build_daily_session_table(tagged).set_index("date")

    assert list(table.index) == [
        date(2026, 11, 24),
        date(2026, 11, 25),
        date(2026, 11, 27),
    ]
    fri = table.loc[date(2026, 11, 27)]
    assert fri["prev_date"] == date(2026, 11, 25)

    prev_close = rth_close_price(tagged, date(2026, 11, 25))
    rth_open = float(row_at(tagged, "2026-11-27 09:30")["open"])
    assert fri["ibit_ovn_gap%"] == pytest.approx(
        (rth_open - prev_close) / prev_close * 100.0
    )


def test_early_close_day_is_complete_with_42_candles():
    tagged = assign_sessions(make_klines("2026-11-26 16:00", "2026-11-28 00:00"))
    table = build_daily_session_table(tagged)

    assert list(table["date"]) == [date(2026, 11, 27)]
    # 42 candles of $1M quote volume over 3.5 hours
    assert table["rth_vol_M/hr"].iloc[0] == pytest.approx(42 / 3.5)


def test_monday_gap_spans_weekend():
    tagged = assign_sessions(make_klines("2026-11-19 16:00", "2026-11-24 00:00"))
    table = build_daily_session_table(tagged).set_index("date")

    mon = table.loc[date(2026, 11, 23)]
    assert mon["prev_date"] == date(2026, 11, 20)
    assert mon["dow"] == "Mon"
    assert pd.notna(mon["ibit_ovn_gap%"])


def test_gap_is_nan_when_previous_session_incomplete():
    raw = make_klines("2026-11-29 16:00", "2026-12-03 00:00")
    gap_start = pd.Timestamp("2026-12-01 11:00", tz=NY_TZ)
    gap_end = pd.Timestamp("2026-12-01 11:30", tz=NY_TZ)
    raw = raw[~((raw["dt_et"] >= gap_start) & (raw["dt_et"] < gap_end))]
    table = build_daily_session_table(assign_sessions(raw)).set_index("date")

    assert date(2026, 12, 1) not in table.index
    wed = table.loc[date(2026, 12, 2)]
    assert wed["prev_date"] == date(2026, 12, 1)
    assert pd.isna(wed["ibit_ovn_gap%"])


def test_live_tracker_anchors_on_last_trading_session_not_holiday():
    tagged = assign_sessions(make_klines("2026-11-24 16:00", "2026-11-26 18:00"))
    state = print_live_tracker(tagged)

    assert state["anchor_rth_date"] == "2026-11-25"
    assert state["anchor_rth_close"] == pytest.approx(
        rth_close_price(tagged, date(2026, 11, 25))
    )


def test_persist_run_merges_and_dedupes_monthly_csv(tmp_path, monkeypatch):
    monkeypatch.setattr(btc_slicer, "DATA_DIR", tmp_path)
    raw = make_klines("2026-11-23 16:00", "2026-11-25 00:00")
    table = build_daily_session_table(assign_sessions(raw))

    persist_run(raw.iloc[:300], table, {}, {})
    kline_path, snap_path = persist_run(raw.iloc[200:], table, {}, {})

    assert kline_path == tmp_path / "klines_5m" / "2026-11.csv.gz"
    stored = pd.read_csv(kline_path)
    assert len(stored) == len(raw)
    assert stored["open_ms"].is_unique
    assert stored["open_ms"].is_monotonic_increasing
    assert snap_path.exists()
    assert not list((tmp_path / "klines_5m").glob("*.parquet"))
