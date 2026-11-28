from datetime import date, datetime, timezone

import pytest

from paradex_cli.options import (
    OptionRow,
    build_rows,
    filter_rows,
    find_symbol,
    parse_expiry,
    parse_strike_range,
    parse_types,
    sort_rows,
)

NOW = 1_700_000_000_000  # fixed ms for deterministic DTE


def market(
    symbol,
    *,
    kind="OPTION",
    underlying="BTC",
    option_type="CALL",
    strike=55000,
    dte=10,
    tick="0.01",
    inc="0.001",
):
    return {
        "symbol": symbol,
        "asset_kind": kind,
        "base_currency": underlying,
        "quote_currency": "USD",
        "option_type": option_type,
        "strike_price": strike,
        "expiry_at": NOW + dte * 86_400_000,
        "price_tick_size": tick,
        "order_size_increment": inc,
        "min_notional": "20",
    }


def test_parse_expiry_accepts_dates_and_milliseconds():
    assert parse_expiry("2026-12-11") == date(2026, 12, 11)
    assert parse_expiry("2026-12-11T08:00:00Z") == date(2026, 12, 11)
    assert (
        parse_expiry(str(NOW))
        == datetime.fromtimestamp(NOW / 1000, tz=timezone.utc).date()
    )

    with pytest.raises(ValueError, match="invalid expiry"):
        parse_expiry("11DEC26")


def test_parse_types_accepts_short_and_long_forms():
    assert parse_types("C") == {"CALL"}
    assert parse_types("put") == {"PUT"}
    assert parse_types("c,P") == {"CALL", "PUT"}
    assert parse_types(None) == set()

    with pytest.raises(ValueError, match="unknown option type"):
        parse_types("straddle")


def test_parse_strike_range():
    assert parse_strike_range("55000") == (55000.0, 55000.0)
    assert parse_strike_range("50000-60000") == (50000.0, 60000.0)
    assert parse_strike_range("50000-") == (50000.0, None)
    assert parse_strike_range(None) == (None, None)

    with pytest.raises(ValueError, match="invalid strike"):
        parse_strike_range("abc")


def test_build_rows_keeps_only_well_formed_options():
    rows = build_rows(
        [
            market("BTC-USD-A-55000-C", dte=10),
            market("BTC-USD-A-55000-P", option_type="PUT", dte=10),
            market("BTC-USD-PERP", kind="PERP"),
            market("BROKEN", strike=None),
            market("ALSO-BROKEN", option_type=""),
        ],
        now_ms=NOW,
    )

    assert [row.symbol for row in rows] == ["BTC-USD-A-55000-C", "BTC-USD-A-55000-P"]
    assert rows[0].option_type == "CALL"
    assert rows[0].dte == 10
    assert rows[0].min_notional == "20"
    expected = datetime.fromtimestamp(
        (NOW + 10 * 86_400_000) / 1000, tz=timezone.utc
    ).date()
    assert rows[0].expiry_date == expected


def test_build_rows_floors_expired_options_at_zero_days():
    rows = build_rows([market("OLD", dte=-5)], now_ms=NOW)
    assert rows[0].dte == 0


def test_filter_rows_combines_filters():
    rows = build_rows(
        [
            market("BTC-C-55000", dte=5),
            market("BTC-P-55000", option_type="PUT", dte=5),
            market("BTC-C-60000", strike=60000, dte=5),
            market("BTC-C-55000-far", dte=40),
            market("ETH-C-3000", underlying="ETH", strike=3000, dte=5),
        ],
        now_ms=NOW,
    )

    assert len(filter_rows(rows)) == 5
    assert {r.symbol for r in filter_rows(rows, underlying="BTC")} == {
        "BTC-C-55000",
        "BTC-P-55000",
        "BTC-C-60000",
        "BTC-C-55000-far",
    }
    assert {r.symbol for r in filter_rows(rows, underlying="btc,eth")} == {
        "BTC-C-55000",
        "BTC-P-55000",
        "BTC-C-60000",
        "BTC-C-55000-far",
        "ETH-C-3000",
    }
    assert {r.symbol for r in filter_rows(rows, types={"PUT"})} == {"BTC-P-55000"}
    assert {r.symbol for r in filter_rows(rows, max_dte=10)} == {
        "BTC-C-55000",
        "BTC-P-55000",
        "BTC-C-60000",
        "ETH-C-3000",
    }
    assert {r.symbol for r in filter_rows(rows, min_dte=20)} == {"BTC-C-55000-far"}
    assert {r.symbol for r in filter_rows(rows, strike_low=56000)} == {"BTC-C-60000"}
    assert {r.symbol for r in filter_rows(rows, strike_high=4000)} == {"ETH-C-3000"}


def test_filter_rows_by_exact_expiry_date():
    rows = build_rows([market("A", dte=5), market("B", dte=10)], now_ms=NOW)

    target = rows[1].expiry_date
    assert [r.symbol for r in filter_rows(rows, expiry=target)] == ["B"]


def test_sort_rows_orders_by_expiry_strike_then_type():
    rows = build_rows(
        [
            market("LATE-C", dte=30, strike=55000),
            market("EARLY-P", dte=5, strike=55000, option_type="PUT"),
            market("EARLY-C", dte=5, strike=55000),
            market("EARLY-C-LOW", dte=5, strike=50000),
        ],
        now_ms=NOW,
    )

    assert [r.symbol for r in sort_rows(rows)] == [
        "EARLY-C-LOW",
        "EARLY-C",
        "EARLY-P",
        "LATE-C",
    ]
    assert [r.symbol for r in sort_rows(rows, "strike")][0] == "EARLY-C-LOW"
    assert [r.symbol for r in sort_rows(rows, "symbol")][0] == "EARLY-C"


def test_find_symbol_is_case_insensitive():
    rows = [
        OptionRow(
            "BTC-USD-A-1-C", "BTC", "USD", "CALL", 1.0, NOW, 0, "0.01", "0.001", "20"
        )
    ]

    assert find_symbol(rows, "btc-usd-a-1-c") is rows[0]
    assert find_symbol(rows, "NOPE") is None
