"""Private account, position, order lifecycle, history, fills, and ledger commands."""

from __future__ import annotations

import argparse
from typing import Any, Callable

from paradex_py.api.markets_v2 import expand_markets_v2

from paradex import margin as margin_mod
from paradex import orders
from paradex.client import jsonable, key_kind, market_book_target
from paradex.cmd_auth import _load_credential
from paradex.credentials import DEFAULT_AUTH_MODE
from paradex.formatting import (
    Context,
    Output,
    _api,
    _paginate,
    _sort_by,
    fmt_exact,
    fmt_num,
    fmt_ts,
    format_key_values,
    parse_time,
)

MAIN_KEY_WARNING = (
    "warning: this key is the account's main signer; it can withdraw and transfer, "
    "not just trade. A registered subkey would be safer for trading."
)

VALID_HISTORY_STATUSES: tuple[str, ...] = ("OPEN", "CLOSED", "NEW")
VALID_TRANSFER_STATUSES: tuple[str, ...] = (
    "PENDING",
    "AVAILABLE",
    "COMPLETED",
    "FAILED",
)


def _cli() -> Any:
    from paradex import cli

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


def _normalise_choice(value: str, valid: tuple[str, ...], label: str) -> str:
    cleaned = value.strip().upper()
    if cleaned not in valid:
        raise ValueError(
            f"unknown {label} {value!r}; expected one of {', '.join(valid)}"
        )
    return cleaned


def cmd_orders(ctx: Context, args: argparse.Namespace) -> Output:
    history = bool(getattr(args, "history", False))
    client_id = getattr(args, "client_id", None)
    status = getattr(args, "status", None)
    side = getattr(args, "side", None)
    start = getattr(args, "start", None)
    end = getattr(args, "end", None)
    limit = getattr(args, "limit", None)

    if not history:
        if any((client_id, status, side, start, end)):
            raise ValueError(
                "pass --history to filter historical orders by --client-id, --status, --side, --start, or --end"
            )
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
                fmt_exact(order.get("size")),
                fmt_exact(order.get("remaining_size")),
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

    params_hist: dict[str, Any] = {}
    if getattr(args, "market", None):
        params_hist["market"] = args.market
    if client_id:
        params_hist["client_id"] = client_id.strip()
    if status:
        params_hist["status"] = _normalise_choice(
            status, VALID_HISTORY_STATUSES, "order status"
        )
    if side:
        params_hist["side"] = orders.parse_side(side).upper()
    if start:
        params_hist["start_at"] = parse_time(start, 0)
    if end:
        params_hist["end_at"] = parse_time(end, 0)

    credential = _load_credential(ctx)
    client = _cli().make_authenticated_client(ctx.env, credential, ctx.timeout)
    results = _paginate(
        _api(client).fetch_orders_history, params_hist, int(limit or 50)
    )
    rows = [
        (
            order.get("id", "-"),
            order.get("client_id") or "-",
            order.get("market", "-"),
            order.get("side", "-"),
            order.get("type", "-"),
            fmt_exact(order.get("size")),
            fmt_exact(order.get("remaining_size")),
            fmt_num(order.get("price")),
            fmt_num(order.get("avg_fill_price")),
            order.get("status", "-"),
            order.get("instruction", "-"),
            order.get("cancel_reason") or "-",
            fmt_ts(order.get("last_updated_at") or order.get("created_at")),
        )
        for order in results
    ]
    return Output(
        data={"results": results},
        headers=(
            "ID",
            "CLIENT ID",
            "MARKET",
            "SIDE",
            "TYPE",
            "SIZE",
            "REMAINING",
            "PRICE",
            "AVG FILL",
            "STATUS",
            "INSTRUCTION",
            "CANCEL REASON",
            "UPDATED",
        ),
        rows=tuple(rows),
        right=(5, 6, 7, 8),
    )


def _order_request(args: argparse.Namespace) -> orders.OrderRequest:
    raw_size = getattr(args, "size", None)
    raw_notional = getattr(args, "notional", None)
    has_size = isinstance(raw_size, str) and bool(raw_size.strip())
    has_notional = isinstance(raw_notional, str) and bool(raw_notional.strip())
    if has_size == has_notional:
        raise ValueError("pass either --size or --notional, not both")
    return orders.OrderRequest(
        market=args.market,
        side=args.side,
        size=raw_size,
        notional=raw_notional,
        price=args.price,
        type=getattr(args, "type", "limit"),
        client_id=getattr(args, "client_id", None),
        reduce_only=bool(getattr(args, "reduce_only", False)),
        instruction=getattr(args, "instruction", None) or "GTC",
    )


def _fetch_bbo_context(
    api: Any,
    symbol: str,
    prepared: orders.PreparedOrder,
    *,
    auth_mode: str = DEFAULT_AUTH_MODE,
) -> dict[str, Any]:
    raw_bbo: dict[str, Any] | None = None
    bbo_err: str | None = None
    try:
        fetched = api.fetch_bbo(market_book_target(symbol, auth_mode))
        raw_bbo = fetched if isinstance(fetched, dict) else jsonable(fetched)
    except Exception as exc:  # noqa: BLE001 - BBO is non-blocking degraded context
        bbo_err = str(exc) or exc.__class__.__name__
    return orders.evaluate_bbo(
        raw_bbo,
        side=prepared.order.order_side.value,
        price=prepared.price,
        instruction=prepared.order.instruction,
        error=bbo_err,
    )


def _extract_market_rows(markets_payload: Any) -> list[dict[str, Any]]:
    if isinstance(markets_payload, dict) and "configs" in markets_payload:
        return expand_markets_v2(markets_payload)
    if isinstance(markets_payload, dict):
        return list(markets_payload.get("results") or [])
    return []


def _prepare_request_with_api(
    api: Any, client: Any, credential: Any, request: orders.OrderRequest
) -> tuple[orders.PreparedOrder, str | None, str, dict[str, Any], Any]:
    markets = api.fetch_markets({"market": request.market})
    spec = orders.find_market(_extract_market_rows(markets), request.market)

    mark = None
    if (request.price or "").strip().lower() == orders.PRICE_MARK:
        summary = api.fetch_markets_summary({"market": request.market})
        row = (summary.get("results") or [{}])[0]
        mark = row.get("mark_price")
        if mark in (None, ""):
            raise ValueError(
                f"no mark price for {request.market}; pass --price explicitly"
            )

    account = api.fetch_account_summary()
    free_collateral = str(getattr(account, "free_collateral", "") or "") or None
    prepared = orders.prepare(request, spec=spec, mark=mark)
    bbo_ctx = _fetch_bbo_context(
        api,
        spec.symbol,
        prepared,
        auth_mode=getattr(credential, "auth_mode", DEFAULT_AUTH_MODE),
    )
    return prepared, free_collateral, key_kind(client, credential), bbo_ctx, account


def _build_order_context(
    ctx: Context, args: argparse.Namespace
) -> tuple[Any, orders.PreparedOrder, str | None, str, dict[str, Any], str, Any]:
    """Shared validation and preview for `order plan` and `order place`."""
    credential = _load_credential(ctx)
    client = _cli().make_authenticated_client(ctx.env, credential, ctx.timeout)
    api = _api(client)
    prepared, free_collateral, kind, bbo_ctx, account = _prepare_request_with_api(
        api, client, credential, _order_request(args)
    )
    return (
        api,
        prepared,
        free_collateral,
        kind,
        bbo_ctx,
        credential.auth_mode,
        account,
    )


def _error_text(exc: Exception) -> str:
    return str(exc) or exc.__class__.__name__


def _fetch_margin_and_fee_context(
    api: Any,
    prepared: orders.PreparedOrder,
    *,
    account_summary: Any,
    bbo_ctx: dict[str, Any],
    auth_mode: str,
    margin_mode: str = "auto",
    drop_order_id: str | None = None,
) -> dict[str, Any]:
    mode = margin_mod.parse_margin_mode(margin_mode)
    fetch_errors: dict[str, str] = {}

    account_info: dict[str, Any] | None = None
    try:
        account_info = margin_mod.first_account_info(api.fetch_account_info())
    except Exception as exc:  # noqa: BLE001 - degraded preview context
        fetch_errors["account_info"] = _error_text(exc)

    account_margin: dict[str, Any] | None = None
    if mode == "auto":
        try:
            raw_margin = api._get_authorized(path="account/margin")
            account_margin = (
                raw_margin if isinstance(raw_margin, dict) else jsonable(raw_margin)
            )
        except Exception as exc:  # noqa: BLE001 - degraded preview context
            fetch_errors["account_margin"] = _error_text(exc)

    positions_resp: Any = None
    try:
        positions_resp = api.fetch_positions()
    except Exception as exc:  # noqa: BLE001 - degraded preview context
        fetch_errors["positions"] = _error_text(exc)

    orders_resp: Any = None
    try:
        orders_resp = api.fetch_orders()
    except Exception as exc:  # noqa: BLE001 - degraded preview context
        fetch_errors["orders"] = _error_text(exc)

    balances_resp: Any = None
    try:
        balances_resp = api.fetch_balances()
    except Exception as exc:  # noqa: BLE001 - degraded preview context
        fetch_errors["balance"] = _error_text(exc)

    resolved_methodology = (
        "portfolio_margin"
        if mode == "portfolio"
        else (
            "cross_margin"
            if mode == "cross"
            else str((account_margin or {}).get("margin_methodology") or "")
            .strip()
            .lower()
        )
    )
    pm_config_resp: Any = None
    if resolved_methodology == "portfolio_margin":
        try:
            pm_config_resp = api.fetch_portfolio_margin_config()
        except Exception as exc:  # noqa: BLE001 - degraded preview context
            fetch_errors["pm_config"] = _error_text(exc)

    symbols = margin_mod.active_margin_symbols(
        target_market=prepared.spec.symbol,
        positions_resp=positions_resp,
        orders_resp=orders_resp,
        balances_resp=balances_resp,
        include_underlying_perp=(resolved_methodology == "portfolio_margin"),
    )
    chunks = margin_mod.chunk_symbols(symbols, chunk_size=100)

    market_bodies: list[dict[str, Any]] = []
    try:
        for chunk in chunks:
            payload = api.fetch_markets_v2({"symbol": chunk})
            if isinstance(payload, dict):
                market_bodies.append(payload)
    except Exception as exc:  # noqa: BLE001 - degraded preview context
        fetch_errors["markets"] = _error_text(exc)

    summary_bodies: list[dict[str, Any]] = []
    try:
        for chunk in chunks:
            payload = api.fetch_markets_summary_v2({"symbol": chunk})
            if isinstance(payload, dict):
                summary_bodies.append(payload)
    except Exception as exc:  # noqa: BLE001 - degraded preview context
        fetch_errors["markets_summary"] = _error_text(exc)

    markets_list, summaries_list = margin_mod.expand_v2_markets_and_summaries(
        market_bodies, summary_bodies
    )
    market_spec_raw = next(
        (m for m in markets_list if m.get("symbol") == prepared.spec.symbol), None
    )
    summary_row = next(
        (s for s in summaries_list if s.get("symbol") == prepared.spec.symbol), None
    )

    account_value = getattr(account_summary, "account_value", None)
    free_collateral = getattr(account_summary, "free_collateral", None)

    result = margin_mod.evaluate_margin(
        target_market=prepared.spec.symbol,
        side=prepared.order.order_side.value,
        size=prepared.order.size,
        reduce_only=prepared.order.reduce_only,
        account_value=account_value,
        free_collateral=free_collateral,
        positions_resp=positions_resp,
        orders_resp=orders_resp,
        balances_resp=balances_resp,
        markets=markets_list,
        summaries=summaries_list,
        account_info=account_info,
        account_margin=account_margin,
        pm_config_resp=pm_config_resp,
        margin_mode=mode,
        drop_order_id=drop_order_id,
        fetch_errors=fetch_errors,
    )
    result.update(
        margin_mod.evaluate_fee_and_slippage(
            side=prepared.order.order_side.value,
            size=prepared.order.size,
            price=prepared.price,
            instruction=prepared.order.instruction,
            bbo_ctx=bbo_ctx,
            market_spec=market_spec_raw,
            summary_row=summary_row,
            account_info=account_info,
            auth_mode=auth_mode,
            account_info_error=fetch_errors.get("account_info"),
        )
    )
    return result


def _format_bbo_line(data: dict[str, Any]) -> str:
    status = data.get("bbo_status")
    bbo = data.get("bbo") or {}
    if status == "ok":
        bps = bbo.get("spread_bps")
        bps_part = f", {bps} bps" if bps is not None else ""
        return f"{bbo['bid']} / {bbo['ask']}  (spread {bbo['spread']}{bps_part})"
    if status == "empty":
        return f"{bbo.get('bid') or '-'} / {bbo.get('ask') or '-'}  (empty book)"
    if status == "unavailable":
        return f"unavailable ({data.get('bbo_error') or 'fetch failed'})"
    return "-"


def _format_margin_lines(data: dict[str, Any]) -> list[str]:
    if "margin_status" not in data:
        return []
    status = data.get("margin_status")
    methodology = data.get("margin_methodology") or "-"
    lines: list[str] = []
    if status == "ok" and isinstance(data.get("margin"), dict):
        m = data["margin"]
        lines.extend(
            [
                f"margin mode    {methodology}",
                f"init. margin   {m['imr_before']} -> {m['imr_after']}  (delta {m['imr_delta']})",
                f"maint. margin  {m['mmr_before']} -> {m['mmr_after']}  (delta {m['mmr_delta']})",
                f"free after     {m['free_collateral_after']}",
                f"port. delta    {m['portfolio_delta_before']} -> {m['portfolio_delta_after']}",
            ]
        )
    else:
        reason = data.get("margin_error") or "unavailable"
        mode_part = f" ({methodology})" if methodology != "-" else ""
        lines.append(f"margin mode    {status}{mode_part}: {reason}")

    fee_status = data.get("fee_status")
    if fee_status == "ok" and isinstance(data.get("estimates"), dict):
        est = data["estimates"]
        cap_part = ", capped" if est.get("fee_capped") else ""
        mid_part = (
            f"  (vs mid {est['limit_vs_mid_bps']} bps)"
            if est.get("limit_vs_mid_bps") is not None
            else ""
        )
        lines.append(
            f"est. fee       {est['estimated_fee_usdc']} USDC  "
            f"({est['fee_role']} {est['fee_rate']} via {est['fee_source']}{cap_part}){mid_part}"
        )
    elif fee_status is not None:
        lines.append(
            f"est. fee       {fee_status} ({data.get('fee_error') or 'unavailable'})"
        )
    return lines


def _render_order_preview(data: dict) -> str:
    size_line = data["size"]
    if data.get("size_source") == "notional" and data.get("requested_notional"):
        size_line += f"  (from notional {data['requested_notional']})"
    price = data["price"] + ("  (from mark)" if data["price_source"] == "mark" else "")
    lines = [
        f"market         {data['market']}",
        f"side           {data['side']}",
        f"type           {data['type']}  {data['instruction']}",
        f"size           {size_line}",
        f"price          {price}",
        f"notional       {data['notional']}",
        f"bbo            {_format_bbo_line(data)}",
        f"client id      {data['client_id']}",
        f"reduce only    {data['reduce_only']}",
        f"free collat.   {data['free_collateral'] or '-'}",
        *_format_margin_lines(data),
        f"key kind       {data['key_kind']}",
        f"token usage    {data.get('token_usage', DEFAULT_AUTH_MODE)}",
    ]
    return "\n".join(lines)


def _append_preview_warnings(message: str, data: dict[str, Any], kind: str) -> str:
    for field in ("bbo_warning", "reduce_only_warning", "margin_warning"):
        if data.get(field):
            message += "\n\n" + str(data[field])
    if kind == "main":
        message += "\n\n" + MAIN_KEY_WARNING
    return message


def cmd_order_plan(ctx: Context, args: argparse.Namespace) -> Output:
    margin_mode = margin_mod.parse_margin_mode(getattr(args, "margin_mode", None))
    (
        api,
        prepared,
        free_collateral,
        kind,
        bbo_ctx,
        token_usage,
        account_summary,
    ) = _build_order_context(ctx, args)
    data = orders.preview(prepared, free_collateral=free_collateral)
    data.update(bbo_ctx)
    data.update(
        _fetch_margin_and_fee_context(
            api,
            prepared,
            account_summary=account_summary,
            bbo_ctx=bbo_ctx,
            auth_mode=token_usage,
            margin_mode=margin_mode,
        )
    )
    data["key_kind"] = kind
    data["token_usage"] = token_usage
    message = "plan only: no order is submitted\n\n" + _render_order_preview(data)
    message = _append_preview_warnings(message, data, kind)
    return Output(data=data, message=message)


def cmd_order_place(ctx: Context, args: argparse.Namespace) -> Output:
    (
        api,
        prepared,
        free_collateral,
        kind,
        bbo_ctx,
        token_usage,
        _account_summary,
    ) = _build_order_context(ctx, args)
    result = api.submit_order(prepared.order)
    result = result if isinstance(result, dict) else jsonable(result)

    data = orders.preview(prepared, free_collateral=free_collateral)
    data.update(bbo_ctx)
    data["key_kind"] = kind
    data["token_usage"] = token_usage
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
    message = _append_preview_warnings(message, data, kind)
    return Output(data=data, message=message)


def cmd_order_modify(ctx: Context, args: argparse.Namespace) -> Output:
    raw_margin_mode = getattr(args, "margin_mode", None)
    dry_run = bool(getattr(args, "dry_run", False))
    if raw_margin_mode is not None and not dry_run:
        raise ValueError(
            "--margin-mode is only supported with --dry-run on `order modify`"
        )
    margin_mode = (
        margin_mod.parse_margin_mode(raw_margin_mode)
        if raw_margin_mode is not None
        else "auto"
    )

    raw_size = getattr(args, "size", None)
    raw_notional = getattr(args, "notional", None)
    raw_price = getattr(args, "price", None)
    if raw_size is not None and raw_notional is not None:
        raise ValueError("pass either --size or --notional, not both")
    if raw_size is None and raw_notional is None and raw_price is None:
        raise ValueError(
            "order modify requires at least --price or --size (or --notional) to update"
        )

    credential = _load_credential(ctx)
    client = _cli().make_authenticated_client(ctx.env, credential, ctx.timeout)
    api = _api(client)

    existing_raw = api.fetch_order(args.order_id)
    existing = (
        existing_raw if isinstance(existing_raw, dict) else jsonable(existing_raw)
    )

    raw_reduce_only = getattr(args, "reduce_only", None)
    reduce_override: bool | None = True if raw_reduce_only is True else None

    request = orders.merge_modify_fields(
        existing,
        order_id=args.order_id,
        market=getattr(args, "market", None),
        side=getattr(args, "side", None),
        size=raw_size,
        notional=raw_notional,
        price=raw_price,
        instruction=getattr(args, "instruction", None),
        type_name=getattr(args, "type", "limit"),
        client_id=getattr(args, "client_id", None),
        reduce_only=reduce_override,
    )
    prepared, free_collateral, kind, bbo_ctx, account_summary = (
        _prepare_request_with_api(api, client, credential, request)
    )
    data = orders.preview(prepared, free_collateral=free_collateral)
    data.update(bbo_ctx)
    data["key_kind"] = kind
    data["token_usage"] = credential.auth_mode
    data["order_id"] = args.order_id

    if dry_run:
        data.update(
            _fetch_margin_and_fee_context(
                api,
                prepared,
                account_summary=account_summary,
                bbo_ctx=bbo_ctx,
                auth_mode=credential.auth_mode,
                margin_mode=margin_mode,
                drop_order_id=args.order_id,
            )
        )
        message = "dry run: no modification is submitted\n\n" + _render_order_preview(
            data
        )
        message = _append_preview_warnings(message, data, kind)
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
    message = _append_preview_warnings(message, data, kind)
    return Output(data=data, message=message)


def _resolve_order_target(args: argparse.Namespace) -> tuple[str | None, str | None]:
    order_id = getattr(args, "order_id", None)
    client_id = getattr(args, "client_id", None)
    order_id = (
        order_id.strip() if isinstance(order_id, str) and order_id.strip() else None
    )
    client_id = (
        client_id.strip() if isinstance(client_id, str) and client_id.strip() else None
    )
    if bool(order_id) == bool(client_id):
        raise ValueError("pass either ORDER_ID or --client-id, not both")
    return order_id, client_id


def cmd_order_show(ctx: Context, args: argparse.Namespace) -> Output:
    order_id, client_id = _resolve_order_target(args)
    credential = _load_credential(ctx)
    client = _cli().make_authenticated_client(ctx.env, credential, ctx.timeout)
    api = _api(client)

    if client_id is not None:
        try:
            order = api.fetch_order_by_client_id(client_id)
        except Exception as exc:  # noqa: BLE001 - add orders --history guidance on closed lookup
            raise ValueError(
                f"no open order found for client_id {client_id!r} ({exc}); "
                f"inspect closed or filled orders with "
                f"`paradex orders --history --client-id {client_id}`"
            ) from exc
    else:
        assert order_id is not None
        order = api.fetch_order(order_id)

    order = order if isinstance(order, dict) else jsonable(order)
    rows = [
        (
            order.get("market", "-"),
            order.get("side", "-"),
            order.get("type", "-"),
            fmt_exact(order.get("size")),
            fmt_exact(order.get("remaining_size")),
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
    order_id, client_id = _resolve_order_target(args)
    credential = _load_credential(ctx)
    client = _cli().make_authenticated_client(ctx.env, credential, ctx.timeout)
    api = _api(client)

    if client_id is not None:
        api.cancel_order_by_client_id(client_id)
        return Output(
            data={"client_id": client_id, "cancelled": True},
            message=f"cancel submitted for client_id {client_id}",
        )
    assert order_id is not None
    api.cancel_order(order_id)
    return Output(
        data={"order_id": order_id, "cancelled": True},
        message=f"cancel submitted for order {order_id}",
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


def cmd_funding(ctx: Context, args: argparse.Namespace) -> Output:
    credential = _load_credential(ctx)
    client = _cli().make_authenticated_client(ctx.env, credential, ctx.timeout)
    params: dict[str, Any] = {}
    if getattr(args, "market", None):
        params["market"] = args.market
    if getattr(args, "start", None):
        params["start_at"] = parse_time(args.start, 0)
    if getattr(args, "end", None):
        params["end_at"] = parse_time(args.end, 0)

    limit = int(getattr(args, "limit", None) or 50)
    results = _paginate(_api(client).fetch_funding_payments, params, limit)
    rows = [
        (
            fmt_ts(item.get("created_at")),
            item.get("market", "-"),
            fmt_num(item.get("payment")),
            fmt_num(item.get("index")),
            item.get("fill_id") or "-",
        )
        for item in results
    ]
    return Output(
        data={"results": results},
        headers=("TIME", "MARKET", "PAYMENT", "INDEX", "FILL ID"),
        rows=tuple(rows),
        right=(2, 3),
    )


def cmd_transfers(ctx: Context, args: argparse.Namespace) -> Output:
    params: dict[str, Any] = {}
    raw_status = getattr(args, "status", None)
    if raw_status:
        params["status"] = _normalise_choice(
            raw_status, VALID_TRANSFER_STATUSES, "transfer status"
        )
    if getattr(args, "start", None):
        params["start_at"] = parse_time(args.start, 0)
    if getattr(args, "end", None):
        params["end_at"] = parse_time(args.end, 0)

    credential = _load_credential(ctx)
    client = _cli().make_authenticated_client(ctx.env, credential, ctx.timeout)
    limit = int(getattr(args, "limit", None) or 50)
    results = _paginate(_api(client).fetch_transfers, params, limit)
    rows = [
        (
            fmt_ts(item.get("created_at")),
            item.get("kind", "-"),
            item.get("direction", "-"),
            item.get("token", "-"),
            fmt_num(item.get("amount")),
            item.get("status", "-"),
            item.get("bridge") or "-",
            item.get("external_txn_hash") or "-",
        )
        for item in results
    ]
    return Output(
        data={"results": results},
        headers=("TIME", "KIND", "DIR", "TOKEN", "AMOUNT", "STATUS", "BRIDGE", "L1 TX"),
        rows=tuple(rows),
        right=(4,),
    )


def _add_order_arguments(
    parser: argparse.ArgumentParser, *, for_modify: bool = False
) -> None:
    """Shared arguments for `order plan`, `order place`, and `order modify`."""
    parser.add_argument(
        "--market",
        required=not for_modify,
        help=(
            "market symbol (optional check against open order)"
            if for_modify
            else "market symbol, e.g. BTC-USD-PERP"
        ),
    )
    parser.add_argument(
        "--side",
        required=not for_modify,
        choices=("buy", "sell"),
        help=(
            "order side (optional check against open order)"
            if for_modify
            else "order side"
        ),
    )
    parser.add_argument(
        "--size",
        help=(
            "replacement size in market units (inherited when omitted; mutually exclusive with --notional)"
            if for_modify
            else "size in the market's own units (mutually exclusive with --notional)"
        ),
    )
    parser.add_argument(
        "--notional",
        help="target USD notional on PERP and SPOT markets (floored to order_size_increment; mutually exclusive with --size)",
    )
    parser.add_argument(
        "--price",
        help="limit price, or the word 'mark' to use the mark price",
    )
    parser.add_argument(
        "--instruction",
        default=None if for_modify else "GTC",
        help=(
            "time-in-force instruction: GTC, POST_ONLY, or IOC (inherited when omitted)"
            if for_modify
            else "time-in-force instruction: GTC, POST_ONLY, or IOC (default: %(default)s)"
        ),
    )
    parser.add_argument(
        "--type", default="limit", help="order type (only limit is supported)"
    )
    parser.add_argument(
        "--client-id",
        help="client order id (generated when omitted; reuse it to retry safely)",
    )
    parser.add_argument(
        "--reduce-only",
        action="store_true",
        default=None if for_modify else False,
        help="only reduce an existing position",
    )


def register_order_parsers(
    subparsers: argparse._SubParsersAction,
    *,
    add_write_arguments: Callable[[argparse.ArgumentParser], None],
    add_market_filter: Callable[..., None],
    add_limit_argument: Callable[..., None],
    add_time_range_arguments: Callable[[argparse.ArgumentParser], None],
) -> None:
    """Register orders, order lifecycle, fills, funding, and transfers parsers."""
    orders_cmd = subparsers.add_parser(
        "orders",
        help="list open orders, or query historical orders with --history",
    )
    add_market_filter(orders_cmd)
    orders_cmd.add_argument(
        "--history",
        action="store_true",
        help="query historical orders (closed, filled, cancelled, and open)",
    )
    orders_cmd.add_argument(
        "--client-id", help="with --history: filter by client order id"
    )
    orders_cmd.add_argument(
        "--status", help="with --history: filter by OPEN, CLOSED, or NEW"
    )
    orders_cmd.add_argument("--side", help="with --history: filter by buy or sell")
    add_time_range_arguments(orders_cmd)
    add_limit_argument(
        orders_cmd,
        "with --history: number of orders to fetch (default: %(default)s)",
        default=50,
    )
    orders_cmd.set_defaults(func=cmd_orders)

    order = subparsers.add_parser(
        "order", help="place, inspect, modify, and cancel orders (requires credentials)"
    )
    order_sub = order.add_subparsers(dest="order_command", required=True)

    order_plan = order_sub.add_parser(
        "plan",
        help="validate an order and print the preview without submitting it",
        description="Builds the same order `order place` would send, checks it against the market, and prints it.",
    )
    _add_order_arguments(order_plan)
    order_plan.add_argument(
        "--margin-mode",
        choices=margin_mod.MARGIN_MODES,
        default="auto",
        help="margin preview methodology: auto, cross, or portfolio (default: %(default)s)",
    )
    order_plan.set_defaults(func=cmd_order_plan)

    order_place = order_sub.add_parser(
        "place",
        help="validate and submit a limit order",
        description="Runs the same checks as `order plan`, then submits the order.",
    )
    _add_order_arguments(order_place)
    add_write_arguments(order_place)
    order_place.set_defaults(func=cmd_order_place)

    order_modify = order_sub.add_parser(
        "modify",
        help="modify an open limit order's price or size (use --dry-run to preview)",
        description=(
            "Fetches the open order, applies updated --price and/or --size with the same "
            "market checks as `place`, signs a SNIP-12 ModifyOrder payload, and submits it."
        ),
    )
    order_modify.add_argument("order_id", help="order id to modify")
    _add_order_arguments(order_modify, for_modify=True)
    order_modify.add_argument(
        "--dry-run", action="store_true", help="validate and preview without submitting"
    )
    order_modify.add_argument(
        "--margin-mode",
        choices=margin_mod.MARGIN_MODES,
        default=None,
        help="margin preview methodology for --dry-run: auto, cross, or portfolio",
    )
    add_write_arguments(order_modify)
    order_modify.set_defaults(func=cmd_order_modify)

    order_show = order_sub.add_parser(
        "show", help="show one open order by id or --client-id"
    )
    order_show.add_argument("order_id", nargs="?", help="order id")
    order_show.add_argument(
        "--client-id", help="lookup an open order by client order id"
    )
    order_show.set_defaults(func=cmd_order_show)

    order_cancel = order_sub.add_parser(
        "cancel", help="cancel one open order by id or --client-id"
    )
    order_cancel.add_argument("order_id", nargs="?", help="order id")
    order_cancel.add_argument(
        "--client-id", help="cancel an open order by client order id"
    )
    add_write_arguments(order_cancel)
    order_cancel.set_defaults(func=cmd_order_cancel)

    order_cancel_all = order_sub.add_parser(
        "cancel-all", help="cancel all open orders, optionally for one market"
    )
    add_market_filter(order_cancel_all, "limit the cancel to this market")
    add_write_arguments(order_cancel_all)
    order_cancel_all.set_defaults(func=cmd_order_cancel_all)

    fills = subparsers.add_parser("fills", help="list fills (requires credentials)")
    add_market_filter(fills)
    add_limit_argument(
        fills, "number of fills to fetch (default: %(default)s)", default=50
    )
    add_time_range_arguments(fills)
    fills.set_defaults(func=cmd_fills)

    funding = subparsers.add_parser(
        "funding", help="list perpetual funding payments (requires credentials)"
    )
    add_market_filter(funding)
    add_limit_argument(
        funding,
        "number of funding payments to fetch (default: %(default)s)",
        default=50,
    )
    add_time_range_arguments(funding)
    funding.set_defaults(func=cmd_funding)

    transfers = subparsers.add_parser(
        "transfers", help="list account transfers (requires credentials)"
    )
    transfers.add_argument(
        "--status",
        help="filter by PENDING, AVAILABLE, COMPLETED, or FAILED",
    )
    add_limit_argument(
        transfers, "number of transfers to fetch (default: %(default)s)", default=50
    )
    add_time_range_arguments(transfers)
    transfers.set_defaults(func=cmd_transfers)


__all__ = [
    "MAIN_KEY_WARNING",
    "VALID_HISTORY_STATUSES",
    "VALID_TRANSFER_STATUSES",
    "cmd_account",
    "cmd_balances",
    "cmd_fills",
    "cmd_funding",
    "cmd_order_cancel",
    "cmd_order_cancel_all",
    "cmd_order_modify",
    "cmd_order_place",
    "cmd_order_plan",
    "cmd_order_show",
    "cmd_orders",
    "cmd_positions",
    "cmd_transfers",
    "register_order_parsers",
]
