"""Public market data, option discovery, and system commands."""

from __future__ import annotations

import argparse
import math
from datetime import datetime, timezone
from typing import Any, Callable, Sequence

from paradex.client import market_book_target
from paradex.credentials import DEFAULT_ENV
from paradex.formatting import (
    Context,
    Output,
    _api,
    _filter_csv,
    _paginate,
    _sort_by,
    fmt_num,
    fmt_pct,
    fmt_ts,
    format_key_values,
    format_table,
    parse_time,
)
from paradex.options import (
    OptionRow,
    build_rows,
    filter_rows,
    find_symbol,
    parse_expiry,
    parse_strike_range,
    parse_types,
    sort_rows,
)

RESOLUTIONS: tuple[int, ...] = (1, 3, 5, 15, 30, 60)
KLINE_COLUMNS: tuple[str, ...] = ("TIME", "OPEN", "HIGH", "LOW", "CLOSE", "VOLUME")
FUNDING_DATA_COLUMNS: tuple[str, ...] = (
    "TIME",
    "MARKET",
    "RATE",
    "RATE 8H",
    "PREMIUM",
    "INDEX",
    "PERIOD (H)",
)
TRADE_COLUMNS: tuple[str, ...] = (
    "TIME",
    "ID",
    "MARKET",
    "SIDE",
    "PRICE",
    "SIZE",
    "TYPE",
)


def _cli() -> Any:
    from paradex import cli

    return cli


def _option_rows(client: Any) -> list[OptionRow]:
    markets = _api(client).fetch_markets(None).get("results") or []
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    return build_rows(markets, now_ms=now_ms)


def cmd_options_list(ctx: Context, args: argparse.Namespace) -> Output:
    client = _cli().make_public_client(ctx.env, ctx.timeout)
    rows = _option_rows(client)

    types = parse_types(args.type)
    strike_low, strike_high = parse_strike_range(args.strike)
    expiry = parse_expiry(args.expiry) if args.expiry else None

    selected = filter_rows(
        rows,
        underlying=args.underlying,
        types=types,
        expiry=expiry,
        min_dte=args.min_dte,
        max_dte=args.max_dte,
        strike_low=strike_low,
        strike_high=strike_high,
    )
    selected = sort_rows(selected, args.sort)
    total = len(selected)
    shown = selected[: args.limit]

    lines = [
        f"environment    {ctx.env}   ({total:,} matching of {len(rows):,} option markets)"
    ]
    if not shown:
        lines.append("")
        lines.append(
            "No options matched; widen the filters (try --underlying BTC --max-dte 30)."
        )
        return Output(data={"results": [], "total": total}, message="\n".join(lines))

    table_rows = [
        (
            row.symbol,
            row.option_type,
            row.expiry_date.isoformat(),
            f"{row.strike:,.0f}",
            row.dte,
            row.tick,
            row.size_increment,
            row.min_notional,
        )
        for row in shown
    ]
    lines.extend(
        [
            "",
            format_table(
                (
                    "SYMBOL",
                    "TYPE",
                    "EXPIRY",
                    "STRIKE",
                    "DTE",
                    "TICK",
                    "SIZE INC",
                    "MIN NOTIONAL",
                ),
                table_rows,
                right=(3, 4, 5, 6, 7),
            ),
        ]
    )
    if total > len(shown):
        lines.append(f"showing {len(shown):,} of {total:,}; raise --limit to see more")
    lines.append("")
    lines.append(
        "Quote one with: paradex "
        + ("" if ctx.env == DEFAULT_ENV else f"--env {ctx.env} ")
        + "options show SYMBOL"
    )
    return Output(
        data={
            "results": [
                row.__dict__ | {"expiry_date": row.expiry_date.isoformat()}
                for row in shown
            ],
            "total": total,
        },
        message="\n".join(lines),
    )


def cmd_options_show(ctx: Context, args: argparse.Namespace) -> Output:
    client = _cli().make_public_client(ctx.env, ctx.timeout)
    api = _api(client)
    rows = _option_rows(client)
    row = find_symbol(rows, args.symbol)
    if row is None:
        raise ValueError(
            f"no option market {args.symbol!r} on {ctx.env}; "
            "find one with `paradex options list --underlying BTC --max-dte 30`"
        )

    market = (api.fetch_markets({"market": row.symbol}).get("results") or [{}])[0]
    quoted = (api.fetch_markets_summary({"market": row.symbol}).get("results") or [{}])[
        0
    ]
    greeks = quoted.get("greeks") or {}
    bid, ask = quoted.get("bid"), quoted.get("ask")
    book = (
        f"{fmt_num(bid)} / {fmt_num(ask)}" if (bid or ask) else "no book (mark/IV only)"
    )

    items: list[tuple[str, Any]] = [
        ("environment", ctx.env),
        ("symbol", row.symbol),
        ("underlying", f"{row.underlying} / {row.quote}"),
        ("type", row.option_type),
        ("expiry", f"{row.expiry_date.isoformat()}  ({row.dte} days)"),
        ("strike", f"{row.strike:,.2f}"),
        ("mark", fmt_num(quoted.get("mark_price"))),
        ("mark iv", fmt_pct(quoted.get("mark_iv"))),
        ("bid / ask", book),
        ("underlying price", fmt_num(quoted.get("underlying_price"))),
        ("open interest", fmt_num(quoted.get("open_interest"))),
        ("volume 24h", fmt_num(quoted.get("volume_24h"), 0)),
        ("24h change", fmt_pct(quoted.get("price_change_rate_24h"))),
    ]
    for name in ("delta", "gamma", "vega", "theta", "rho", "vanna", "volga"):
        if greeks.get(name) not in (None, ""):
            items.append((f"greek {name}", fmt_num(greeks.get(name), 6)))
    items.extend(
        [
            ("price tick", f"{row.tick}  (min price increment)"),
            ("size increment", row.size_increment),
            ("min notional", row.min_notional),
            ("position limit", fmt_num(market.get("position_limit"), 0)),
            ("settlement", market.get("settlement_currency", "-")),
        ]
    )
    return Output(
        data={"market": market, "summary": quoted},
        message=format_key_values(items),
    )


def cmd_markets(ctx: Context, args: argparse.Namespace) -> Output:
    client = _cli().make_public_client(ctx.env, ctx.timeout)
    params = {"market": args.market} if args.market else None
    response = _api(client).fetch_markets(params)
    results = response.get("results") or []

    kinds = _filter_csv(args.kind)
    bases = _filter_csv(args.base)
    if kinds:
        results = [m for m in results if str(m.get("asset_kind", "")).upper() in kinds]
    if bases:
        results = [
            m for m in results if str(m.get("base_currency", "")).upper() in bases
        ]

    results = _sort_by(results, "symbol")
    if args.limit is not None:
        results = results[: args.limit]

    rows = [
        (
            m.get("symbol", "-"),
            m.get("asset_kind", "-"),
            m.get("base_currency", "-"),
            m.get("quote_currency", "-"),
            m.get("settlement_currency", "-"),
            m.get("market_kind", "-"),
            m.get("trading_mode", "-"),
        )
        for m in results
    ]
    return Output(
        data={"results": results},
        headers=("SYMBOL", "KIND", "BASE", "QUOTE", "SETTLE", "MARGIN", "MODE"),
        rows=tuple(rows),
    )


def cmd_summary(ctx: Context, args: argparse.Namespace) -> Output:
    client = _cli().make_public_client(ctx.env, ctx.timeout)
    all_markets = args.market.upper() == "ALL"
    params: dict[str, Any] = {"market": "ALL" if all_markets else args.market}
    if all_markets:
        if args.kind:
            params["asset_kind"] = ",".join(sorted(_filter_csv(args.kind) or ()))
        if args.base:
            params["base_asset"] = ",".join(sorted(_filter_csv(args.base) or ()))

    response = _api(client).fetch_markets_summary(params)
    results = response.get("results") or []
    results = _sort_by(results, "symbol")
    if args.limit is not None:
        results = results[: args.limit]

    rows = [
        (
            r.get("symbol", "-"),
            fmt_num(r.get("mark_price")),
            fmt_num(r.get("bid")),
            fmt_num(r.get("ask")),
            fmt_num(r.get("last_traded_price")),
            fmt_pct(r.get("price_change_rate_24h")),
            fmt_num(r.get("volume_24h"), 0),
            fmt_num(r.get("open_interest"), 2),
            fmt_pct(r.get("funding_rate"), 4),
        )
        for r in results
    ]
    return Output(
        data={"results": results},
        headers=(
            "SYMBOL",
            "MARK",
            "BID",
            "ASK",
            "LAST",
            "24H",
            "VOL 24H",
            "OPEN INT",
            "FUNDING",
        ),
        rows=tuple(rows),
        right=(1, 2, 3, 4, 5, 6, 7, 8),
    )


def cmd_bbo(ctx: Context, args: argparse.Namespace) -> Output:
    client = _cli().make_public_client(ctx.env, ctx.timeout)
    response = _api(client).fetch_bbo(market_book_target(args.market, ctx.auth_mode))
    message = format_key_values(
        [
            ("market", response.get("market", args.market)),
            ("bid", fmt_num(response.get("bid"))),
            ("bid_size", fmt_num(response.get("bid_size"))),
            ("ask", fmt_num(response.get("ask"))),
            ("ask_size", fmt_num(response.get("ask_size"))),
            ("updated", fmt_ts(response.get("last_updated_at"))),
            ("seq_no", response.get("seq_no", "-")),
        ]
    )
    return Output(data=response, message=message)


def _level(level: Sequence[Any]) -> tuple[str, str]:
    if len(level) >= 2:
        return fmt_num(level[0]), fmt_num(level[1])
    if len(level) == 1:
        return fmt_num(level[0]), "-"
    return "-", "-"


def cmd_orderbook(ctx: Context, args: argparse.Namespace) -> Output:
    client = _cli().make_public_client(ctx.env, ctx.timeout)
    response = _api(client).fetch_orderbook(
        market_book_target(args.market, ctx.auth_mode), {"depth": args.depth}
    )
    bids = response.get("bids") or []
    asks = response.get("asks") or []

    rows = []
    for index in range(max(len(bids), len(asks))):
        bid_price, bid_size = _level(bids[index]) if index < len(bids) else ("-", "-")
        ask_price, ask_size = _level(asks[index]) if index < len(asks) else ("-", "-")
        rows.append((bid_price, bid_size, ask_price, ask_size))

    return Output(
        data=response,
        headers=("BID PRICE", "BID SIZE", "ASK PRICE", "ASK SIZE"),
        rows=tuple(rows),
        right=(0, 1, 2, 3),
    )


def cmd_klines(ctx: Context, args: argparse.Namespace) -> Output:
    client = _cli().make_public_client(ctx.env, ctx.timeout)
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    end_at = parse_time(args.end, now_ms)
    start_at = parse_time(args.start, end_at - int(args.days * 86_400_000))
    if start_at >= end_at:
        raise ValueError("--start must be earlier than --end")

    response = _api(client).fetch_klines(
        args.market, str(args.resolution), start_at, end_at
    )
    results = response.get("results") or []
    rows = [
        (
            fmt_ts(row[0]) if len(row) > 0 else "-",
            fmt_num(row[1]) if len(row) > 1 else "-",
            fmt_num(row[2]) if len(row) > 2 else "-",
            fmt_num(row[3]) if len(row) > 3 else "-",
            fmt_num(row[4]) if len(row) > 4 else "-",
            fmt_num(row[5], 2) if len(row) > 5 else "-",
        )
        for row in results
    ]
    return Output(
        data=response,
        headers=KLINE_COLUMNS,
        rows=tuple(rows),
        right=(1, 2, 3, 4, 5),
    )


def cmd_funding_data(ctx: Context, args: argparse.Namespace) -> Output:
    if args.limit <= 0:
        raise ValueError("--limit must be a positive integer")
    if not math.isfinite(args.days) or args.days <= 0:
        raise ValueError("--days must be positive and finite")
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    end_at = parse_time(args.end, now_ms)
    start_at = parse_time(args.start, end_at - int(args.days * 86_400_000))
    if start_at >= end_at:
        raise ValueError("--start must be earlier than --end")

    client = _cli().make_public_client(ctx.env, ctx.timeout)
    params: dict[str, Any] = {
        "market": args.market,
        "start_at": start_at,
        "end_at": end_at,
    }
    results = _paginate(_api(client).fetch_funding_data, params, args.limit)
    rows = [
        (
            fmt_ts(row.get("created_at")),
            row.get("market", args.market),
            fmt_pct(row.get("funding_rate"), 4),
            fmt_pct(row.get("funding_rate_8h"), 4),
            fmt_num(row.get("funding_premium"), 6),
            fmt_num(row.get("funding_index"), 4),
            fmt_num(row.get("funding_period_hours"), 2),
        )
        for row in results
    ]
    return Output(
        data={"results": results},
        headers=FUNDING_DATA_COLUMNS,
        rows=tuple(rows),
        right=(2, 3, 4, 5, 6),
    )


def cmd_trades(ctx: Context, args: argparse.Namespace) -> Output:
    if args.limit <= 0:
        raise ValueError("--limit must be a positive integer")
    if args.days is not None and (not math.isfinite(args.days) or args.days <= 0):
        raise ValueError("--days must be positive and finite")
    if args.start is not None and args.days is not None:
        raise ValueError("--start and --days cannot be used together")

    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    params: dict[str, Any] = {"market": args.market}
    end_at = parse_time(args.end, now_ms) if args.end is not None else None
    if args.start is not None:
        start_at = parse_time(args.start, now_ms)
        if end_at is not None and start_at >= end_at:
            raise ValueError("--start must be earlier than --end")
        params["start_at"] = start_at
    elif args.days is not None:
        anchor_end = end_at if end_at is not None else now_ms
        params["start_at"] = anchor_end - int(args.days * 86_400_000)
        end_at = anchor_end
    if end_at is not None:
        params["end_at"] = end_at

    client = _cli().make_public_client(ctx.env, ctx.timeout)
    results = _paginate(_api(client).fetch_trades, params, args.limit)
    rows = [
        (
            fmt_ts(row.get("created_at")),
            row.get("id", "-"),
            row.get("market", args.market),
            row.get("side", "-"),
            fmt_num(row.get("price")),
            fmt_num(row.get("size"), 6),
            row.get("trade_type", "-"),
        )
        for row in results
    ]
    return Output(
        data={"results": results},
        headers=TRADE_COLUMNS,
        rows=tuple(rows),
        right=(4, 5),
    )


def register_market_parsers(
    subparsers: argparse._SubParsersAction,
    *,
    add_limit_argument: Callable[..., None],
    add_time_range_arguments: Callable[[argparse.ArgumentParser], None],
) -> None:
    """Register public market-data parsers added after the initial CLI split."""
    funding_data = subparsers.add_parser(
        "funding-data",
        help="show historical public funding rates for a market",
    )
    funding_data.add_argument("market", help="market symbol, e.g. BTC-USD-PERP")
    add_time_range_arguments(funding_data)
    funding_data.add_argument(
        "--days",
        type=float,
        default=7,
        help="lookback when --start is omitted (default: %(default)s)",
    )
    add_limit_argument(
        funding_data,
        "number of funding rate rows to fetch (default: %(default)s)",
        default=50,
    )
    funding_data.set_defaults(func=cmd_funding_data)

    trades = subparsers.add_parser(
        "trades",
        help="show recent public trades for a market",
    )
    trades.add_argument("market", help="market symbol, e.g. BTC-USD-PERP")
    add_time_range_arguments(trades)
    trades.add_argument(
        "--days",
        type=float,
        help="optional lookback in days when --start is omitted",
    )
    add_limit_argument(
        trades,
        "number of trades to fetch (default: %(default)s)",
        default=50,
    )
    trades.set_defaults(func=cmd_trades)


def cmd_system(ctx: Context, args: argparse.Namespace) -> Output:
    client = _cli().make_public_client(ctx.env, ctx.timeout)
    state = _api(client).fetch_system_state()
    server_time = _api(client).fetch_system_time()

    data: dict[str, Any] = {"state": state, "time": server_time}
    items: list[tuple[str, Any]] = [
        ("environment", ctx.env),
        ("status", state.get("status", "-")),
        ("server_time", fmt_ts(server_time.get("server_time"))),
    ]

    if args.config:
        config = _api(client).fetch_system_config()
        data["config"] = config
        items.extend(
            [
                ("starknet_chain_id", config.starknet_chain_id),
                ("paraclear_address", config.paraclear_address),
                ("paraclear_decimals", config.paraclear_decimals),
                ("starknet_rpc", config.starknet_fullnode_rpc_url),
            ]
        )

    return Output(data=data, message=format_key_values(items))


__all__ = [
    "FUNDING_DATA_COLUMNS",
    "KLINE_COLUMNS",
    "RESOLUTIONS",
    "TRADE_COLUMNS",
    "cmd_bbo",
    "cmd_funding_data",
    "cmd_klines",
    "cmd_markets",
    "cmd_options_list",
    "cmd_options_show",
    "cmd_orderbook",
    "cmd_summary",
    "cmd_system",
    "cmd_trades",
    "register_market_parsers",
]
