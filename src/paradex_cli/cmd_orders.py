"""Private account, position, order lifecycle, and fills commands."""

from __future__ import annotations

import argparse
from typing import Any

from paradex_cli import orders
from paradex_cli.client import jsonable, key_kind
from paradex_cli.cmd_auth import _load_credential
from paradex_cli.formatting import (
    Context,
    Output,
    _api,
    _paginate,
    _sort_by,
    fmt_num,
    fmt_ts,
    format_key_values,
    parse_time,
)

MAIN_KEY_WARNING = (
    "warning: this key is the account's main signer; it can withdraw and transfer, "
    "not just trade. A registered subkey would be safer for trading."
)


def _cli() -> Any:
    from paradex_cli import cli

    return cli


def cmd_account(ctx: Context, args: argparse.Namespace) -> Output:
    credential = _load_credential(ctx)
    client = _cli().make_authenticated_client(ctx.env, credential, ctx.timeout)
    summary = _api(client).fetch_account_summary()
    message = format_key_values(
        [
            ("environment", ctx.env),
            ("account", summary.account),
            ("status", summary.status),
            ("account_value", fmt_num(summary.account_value)),
            ("total_collateral", fmt_num(summary.total_collateral)),
            ("free_collateral", fmt_num(summary.free_collateral)),
            ("initial_margin", fmt_num(summary.initial_margin_requirement)),
            ("maintenance_margin", fmt_num(summary.maintenance_margin_requirement)),
            ("margin_cushion", fmt_num(summary.margin_cushion)),
            ("settlement_asset", summary.settlement_asset),
            ("updated", fmt_ts(summary.updated_at)),
        ]
    )
    return Output(data=summary, message=message)


def cmd_balances(ctx: Context, args: argparse.Namespace) -> Output:
    credential = _load_credential(ctx)
    client = _cli().make_authenticated_client(ctx.env, credential, ctx.timeout)
    response = _api(client).fetch_balances()
    results = _sort_by(response.get("results") or [], "token")
    rows = [
        (
            item.get("token", "-"),
            fmt_num(item.get("size")),
            fmt_num(item.get("cost")),
            fmt_num(item.get("cost_usd")),
            fmt_num(item.get("average_entry_price")),
            fmt_num(item.get("average_entry_price_usd")),
            fmt_ts(item.get("last_updated_at")),
        )
        for item in results
    ]
    return Output(
        data={"results": results},
        headers=(
            "TOKEN",
            "SIZE",
            "COST",
            "COST USD",
            "AVG ENTRY",
            "AVG ENTRY USD",
            "UPDATED",
        ),
        rows=tuple(rows),
        right=(1, 2, 3, 4, 5),
    )


def cmd_positions(ctx: Context, args: argparse.Namespace) -> Output:
    credential = _load_credential(ctx)
    client = _cli().make_authenticated_client(ctx.env, credential, ctx.timeout)
    response = _api(client).fetch_positions()
    results = response.get("results") or []

    if args.market:
        market = args.market.upper()
        results = [p for p in results if str(p.get("market", "")).upper() == market]
    if not args.all:
        results = [p for p in results if str(p.get("status", "")).upper() == "OPEN"]

    results = _sort_by(results, "market")
    rows = [
        (
            p.get("market", "-"),
            p.get("side", "-"),
            fmt_num(p.get("size")),
            fmt_num(p.get("average_entry_price")),
            fmt_num(p.get("cost")),
            fmt_num(p.get("unrealized_pnl")),
            fmt_num(p.get("realized_positional_pnl")),
            fmt_num(p.get("unrealized_funding_pnl")),
            fmt_num(p.get("liquidation_price")),
            fmt_num(p.get("leverage"), 2),
        )
        for p in results
    ]
    return Output(
        data={"results": results},
        headers=(
            "MARKET",
            "SIDE",
            "SIZE",
            "ENTRY",
            "COST",
            "UNREAL PNL",
            "REAL PNL",
            "FUNDING PNL",
            "LIQ PRICE",
            "LEVERAGE",
        ),
        rows=tuple(rows),
        right=(2, 3, 4, 5, 6, 7, 8, 9),
    )


def cmd_orders(ctx: Context, args: argparse.Namespace) -> Output:
    credential = _load_credential(ctx)
    client = _cli().make_authenticated_client(ctx.env, credential, ctx.timeout)
    params = {"market": args.market} if args.market else None
    response = _api(client).fetch_orders(params)
    results = _sort_by(response.get("results") or [], "created_at", reverse=True)
    rows = [
        (
            order.get("id", "-"),
            order.get("market", "-"),
            order.get("side", "-"),
            order.get("type", "-"),
            fmt_num(order.get("size")),
            fmt_num(order.get("remaining_size")),
            fmt_num(order.get("price")),
            order.get("status", "-"),
            order.get("instruction", "-"),
            fmt_ts(order.get("created_at")),
        )
        for order in results
    ]
    return Output(
        data={"results": results},
        headers=(
            "ID",
            "MARKET",
            "SIDE",
            "TYPE",
            "SIZE",
            "REMAINING",
            "PRICE",
            "STATUS",
            "INSTRUCTION",
            "CREATED",
        ),
        rows=tuple(rows),
        right=(4, 5, 6),
    )


def _order_request(args: argparse.Namespace) -> orders.OrderRequest:
    return orders.OrderRequest(
        market=args.market,
        side=args.side,
        size=args.size,
        price=args.price,
        type=getattr(args, "type", "limit"),
        client_id=args.client_id,
        reduce_only=args.reduce_only,
    )


def _build_order_context(
    ctx: Context, args: argparse.Namespace
) -> tuple[Any, orders.PreparedOrder, str | None, str]:
    """Shared validation and preview for `order plan` and `order place`.

    One path, so a preview cannot disagree with what is submitted: both build the
    order here, and only `place` goes on to submit it. Returns the API client, the
    prepared order, the account's free collateral and the signing key kind.
    """
    credential = _load_credential(ctx)
    client = _cli().make_authenticated_client(ctx.env, credential, ctx.timeout)
    api = _api(client)

    markets = api.fetch_markets({"market": args.market})
    spec = orders.find_market(markets.get("results") or [], args.market)

    mark = None
    if (args.price or "").strip().lower() == orders.PRICE_MARK:
        summary = api.fetch_markets_summary({"market": args.market})
        row = (summary.get("results") or [{}])[0]
        mark = row.get("mark_price")
        if mark in (None, ""):
            raise ValueError(
                f"no mark price for {args.market}; pass --price explicitly"
            )

    account = api.fetch_account_summary()
    free_collateral = str(getattr(account, "free_collateral", "") or "") or None

    prepared = orders.prepare(_order_request(args), spec=spec, mark=mark)
    return api, prepared, free_collateral, key_kind(client, credential)


def _render_order_preview(data: dict) -> str:
    price = data["price"] + ("  (from mark)" if data["price_source"] == "mark" else "")
    return "\n".join(
        [
            f"market         {data['market']}",
            f"side           {data['side']}",
            f"type           {data['type']}  {data['instruction']}",
            f"size           {data['size']}",
            f"price          {price}",
            f"notional       {data['notional']}",
            f"client id      {data['client_id']}",
            f"reduce only    {data['reduce_only']}",
            f"free collat.   {data['free_collateral'] or '-'}",
            f"key kind       {data['key_kind']}",
        ]
    )


def cmd_order_plan(ctx: Context, args: argparse.Namespace) -> Output:
    _, prepared, free_collateral, kind = _build_order_context(ctx, args)
    data = orders.preview(prepared, free_collateral=free_collateral)
    data["key_kind"] = kind
    message = "plan only: no order is submitted\n\n" + _render_order_preview(data)
    if kind == "main":
        message += "\n\n" + MAIN_KEY_WARNING
    return Output(data=data, message=message)


def cmd_order_place(ctx: Context, args: argparse.Namespace) -> Output:
    api, prepared, free_collateral, kind = _build_order_context(ctx, args)
    result = api.submit_order(prepared.order)
    result = result if isinstance(result, dict) else jsonable(result)

    data = orders.preview(prepared, free_collateral=free_collateral)
    data["key_kind"] = kind
    data["result"] = result

    message = "\n".join(
        [
            "order submitted",
            f"order id       {result.get('id') or '-'}",
            f"status         {result.get('status') or '-'}",
            f"client id      {data['client_id']}",
            "",
            _render_order_preview(data),
        ]
    )
    if kind == "main":
        message += "\n\n" + MAIN_KEY_WARNING
    return Output(data=data, message=message)


def cmd_order_modify(ctx: Context, args: argparse.Namespace) -> Output:
    api, prepared, free_collateral, kind = _build_order_context(ctx, args)
    data = orders.preview(prepared, free_collateral=free_collateral)
    data["key_kind"] = kind
    data["order_id"] = args.order_id

    if args.dry_run:
        message = "dry run: no modification is submitted\n\n" + _render_order_preview(
            data
        )
        if kind == "main":
            message += "\n\n" + MAIN_KEY_WARNING
        return Output(data=data, message=message)

    result = api.modify_order(args.order_id, prepared.order)
    result = result if isinstance(result, dict) else jsonable(result)
    data["result"] = result

    message = "\n".join(
        [
            "order modified",
            f"order id       {args.order_id}",
            f"status         {result.get('status') or '-'}",
            f"client id      {data['client_id']}",
            "",
            _render_order_preview(data),
        ]
    )
    if kind == "main":
        message += "\n\n" + MAIN_KEY_WARNING
    return Output(data=data, message=message)


def cmd_order_show(ctx: Context, args: argparse.Namespace) -> Output:
    credential = _load_credential(ctx)
    client = _cli().make_authenticated_client(ctx.env, credential, ctx.timeout)
    order = _api(client).fetch_order(args.order_id)
    order = order if isinstance(order, dict) else jsonable(order)
    rows = [
        (
            order.get("market", "-"),
            order.get("side", "-"),
            order.get("type", "-"),
            fmt_num(order.get("size")),
            fmt_num(order.get("remaining_size")),
            fmt_num(order.get("price")),
            order.get("status", "-"),
            order.get("instruction", "-"),
        )
    ]
    return Output(
        data={"order": order},
        headers=(
            "MARKET",
            "SIDE",
            "TYPE",
            "SIZE",
            "REMAINING",
            "PRICE",
            "STATUS",
            "INSTRUCTION",
        ),
        rows=tuple(rows),
        right=(3, 4, 5),
    )


def cmd_order_cancel(ctx: Context, args: argparse.Namespace) -> Output:
    credential = _load_credential(ctx)
    client = _cli().make_authenticated_client(ctx.env, credential, ctx.timeout)
    _api(client).cancel_order(args.order_id)
    return Output(
        data={"order_id": args.order_id, "cancelled": True},
        message=f"cancel submitted for order {args.order_id}",
    )


def cmd_order_cancel_all(ctx: Context, args: argparse.Namespace) -> Output:
    credential = _load_credential(ctx)
    client = _cli().make_authenticated_client(ctx.env, credential, ctx.timeout)
    params = {"market": args.market} if args.market else None
    _api(client).cancel_all_orders(params)
    return Output(
        data={"market": args.market, "cancelled": True},
        message=f"cancel-all submitted for {args.market or 'all markets'}",
    )


def cmd_fills(ctx: Context, args: argparse.Namespace) -> Output:
    credential = _load_credential(ctx)
    client = _cli().make_authenticated_client(ctx.env, credential, ctx.timeout)
    params: dict[str, Any] = {}
    if args.market:
        params["market"] = args.market
    if args.start:
        params["start_at"] = parse_time(args.start, 0)
    if args.end:
        params["end_at"] = parse_time(args.end, 0)

    results = _paginate(_api(client).fetch_fills, params, args.limit)
    rows = [
        (
            fmt_ts(fill.get("created_at")),
            fill.get("market", "-"),
            fill.get("side", "-"),
            fmt_num(fill.get("size")),
            fmt_num(fill.get("price")),
            fmt_num(fill.get("fee")),
            fill.get("fee_currency", "-"),
            fill.get("liquidity", "-"),
            fill.get("fill_type", "-"),
            fmt_num(fill.get("realized_pnl")),
        )
        for fill in results
    ]
    return Output(
        data={"results": results},
        headers=(
            "TIME",
            "MARKET",
            "SIDE",
            "SIZE",
            "PRICE",
            "FEE",
            "FEE CCY",
            "LIQUIDITY",
            "TYPE",
            "REALIZED PNL",
        ),
        rows=tuple(rows),
        right=(3, 4, 5, 9),
    )


__all__ = [
    "MAIN_KEY_WARNING",
    "cmd_account",
    "cmd_balances",
    "cmd_fills",
    "cmd_order_cancel",
    "cmd_order_cancel_all",
    "cmd_order_modify",
    "cmd_order_place",
    "cmd_order_plan",
    "cmd_order_show",
    "cmd_orders",
    "cmd_positions",
]
