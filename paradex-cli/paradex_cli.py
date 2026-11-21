#!/usr/bin/env python3
"""Read-only command-line client for the Paradex REST API.

Credentials are read from a local JSON file (see ``paradex_credentials``), so
the L2 key never has to appear in the environment or on the command line.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Sequence

import httpx

from paradex_client import (
    DEFAULT_TIMEOUT,
    jsonable,
    make_authenticated_client,
    make_public_client,
)
from paradex_credentials import (
    DEFAULT_ENV,
    VALID_ENVIRONMENTS,
    Credential,
    CredentialError,
    clear_all,
    clear_credential,
    credential_file_warning,
    default_credentials_path,
    file_mode,
    load_credential,
    mask_private_key,
    save_credential,
)
from paradex_deposit import (
    DEFAULT_MIN_ETH_RESERVE_ETH,
    DEFAULT_MSG_FEE_ETH,
    Plan,
    build_plan,
    format_units,
    parse_eth,
    plan_to_dict,
)
from paradex_l1 import DEFAULT_RPC_URL, EthRpc

RESOLUTIONS: tuple[int, ...] = (1, 3, 5, 15, 30, 60)
KLINE_COLUMNS: tuple[str, ...] = ("TIME", "OPEN", "HIGH", "LOW", "CLOSE", "VOLUME")


@dataclass(frozen=True)
class Context:
    env: str
    credentials_path: Path
    timeout: float = DEFAULT_TIMEOUT


@dataclass
class Output:
    data: Any
    message: str | None = None
    headers: tuple[str, ...] = ()
    rows: tuple[tuple[Any, ...], ...] = ()
    right: tuple[int, ...] = ()
    exit_code: int = 0


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------


def format_table(
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    *,
    right: Sequence[int] = (),
) -> str:
    """Render a plain-text table with per-column alignment."""
    cells = [[("" if value is None else str(value)) for value in row] for row in rows]
    widths = [len(header) for header in headers]
    for row in cells:
        for index, cell in enumerate(row):
            if index < len(widths):
                widths[index] = max(widths[index], len(cell))

    right_set = set(right)

    def render(row: Sequence[str]) -> str:
        parts = []
        for index, cell in enumerate(row):
            if index >= len(widths):
                parts.append(cell)
            elif index in right_set:
                parts.append(cell.rjust(widths[index]))
            else:
                parts.append(cell.ljust(widths[index]))
        return "  ".join(parts).rstrip()

    lines = [render(headers), "  ".join("-" * width for width in widths)]
    lines.extend(render(row) for row in cells)
    return "\n".join(lines)


def format_key_values(items: Sequence[tuple[str, Any]]) -> str:
    width = max((len(key) for key, _ in items), default=0)
    return "\n".join(f"{key.rjust(width)}  {value}" for key, value in items)


def fmt_num(value: Any, digits: int = 4) -> str:
    if value is None or value == "":
        return "-"
    try:
        return f"{float(value):,.{digits}f}"
    except (TypeError, ValueError):
        return str(value)


def fmt_pct(value: Any, digits: int = 2) -> str:
    if value is None or value == "":
        return "-"
    try:
        return f"{float(value) * 100:.{digits}f}%"
    except (TypeError, ValueError):
        return str(value)


def fmt_ts(milliseconds: Any) -> str:
    if milliseconds is None or milliseconds == "":
        return "-"
    try:
        stamp = int(milliseconds) / 1000
    except (TypeError, ValueError):
        return str(milliseconds)
    return datetime.fromtimestamp(stamp, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")


def parse_time(value: str | None, default: int) -> int:
    """Parse an ISO-8601 timestamp or a unix-millisecond value."""
    if value is None:
        return default
    text = value.strip()
    if text.isdigit():
        return int(text)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"invalid time {value!r}; use ISO 8601 or unix milliseconds") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return int(parsed.timestamp() * 1000)


def print_output(output: Output, as_json: bool) -> None:
    if as_json:
        print(json.dumps(jsonable(output.data), indent=2, sort_keys=True))
    elif output.message is not None:
        print(output.message)
    elif output.headers:
        if not output.rows:
            print("No results.")
        else:
            print(format_table(output.headers, output.rows, right=output.right))
    elif isinstance(output.data, str):
        print(output.data)
    else:
        print(json.dumps(jsonable(output.data), indent=2, sort_keys=True))


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def _api(client: Any) -> Any:
    """Return the underlying REST client for either SDK client shape."""
    return getattr(client, "api_client", client)


def _load_credential(ctx: Context) -> Credential:
    warning = credential_file_warning(ctx.credentials_path)
    if warning:
        print(f"warning: {warning}", file=sys.stderr)
    return load_credential(ctx.credentials_path, ctx.env)


def _paginate(fetch: Callable[[dict], dict], params: dict, limit: int) -> list[dict]:
    results: list[dict] = []
    cursor: str | None = None
    while len(results) < limit:
        page_params = dict(params)
        page_params["page_size"] = min(100, limit - len(results))
        if cursor:
            page_params["cursor"] = cursor
        response = fetch(page_params)
        results.extend(response.get("results") or [])
        cursor = response.get("next")
        if not cursor:
            break
    return results[:limit]


def _filter_csv(value: str | None) -> set[str] | None:
    if not value:
        return None
    return {part.strip().upper() for part in value.split(",") if part.strip()}


def _sort_by(results: list[dict], key: str, *, reverse: bool = False) -> list[dict]:
    return sorted(results, key=lambda item: item.get(key) or "", reverse=reverse)


# ---------------------------------------------------------------------------
# auth
# ---------------------------------------------------------------------------


def cmd_auth_set(ctx: Context, args: argparse.Namespace) -> Output:
    private_key = args.private_key
    if not private_key:
        try:
            private_key = getpass.getpass("L2 private key (input hidden): ")
        except EOFError as exc:
            raise CredentialError("no private key provided and stdin is not interactive") from exc
    if not private_key.strip():
        raise CredentialError("no private key provided")

    credential = Credential(l2_address=args.address, l2_private_key=private_key)
    save_credential(ctx.credentials_path, ctx.env, credential, force=args.force)

    verified = False
    account: str | None = None
    if args.check:
        try:
            client = make_authenticated_client(ctx.env, credential, ctx.timeout)
            summary = _api(client).fetch_account_summary()
            verified = True
            account = summary.account
        except Exception as exc:  # noqa: BLE001 - surface the API error verbatim
            raise CredentialError(
                f"saved to {ctx.credentials_path}, but the auth check failed: {exc}"
            ) from exc

    lines = [
        f"Saved {ctx.env} L2 credentials to {ctx.credentials_path}",
        f"  l2_address:     {credential.l2_address}",
        f"  l2_private_key: {mask_private_key(credential.l2_private_key)}",
    ]
    if args.check:
        lines.append(f"  auth check:     OK (account {account})")

    return Output(
        data={
            "environment": ctx.env,
            "credentials_path": str(ctx.credentials_path),
            "l2_address": credential.l2_address,
            "verified": verified,
            "account": account,
        },
        message="\n".join(lines),
    )


def cmd_auth_status(ctx: Context, args: argparse.Namespace) -> Output:
    credential = load_credential(ctx.credentials_path, ctx.env)
    warning = credential_file_warning(ctx.credentials_path)
    mode = file_mode(ctx.credentials_path)

    lines = [
        f"credentials:    {ctx.credentials_path}",
        f"environment:    {ctx.env}",
        f"l2_address:     {credential.l2_address}",
        f"l2_private_key: {mask_private_key(credential.l2_private_key)}",
        f"file_mode:      {mode}",
    ]
    if warning:
        lines.append(f"warning:        {warning}")

    verified: bool | None = None
    account: str | None = None
    check_error: str | None = None
    if args.check:
        try:
            client = make_authenticated_client(ctx.env, credential, ctx.timeout)
            summary = _api(client).fetch_account_summary()
            verified = True
            account = summary.account
            lines.append(f"auth check:     OK (account {account})")
        except Exception as exc:  # noqa: BLE001 - report the failure in the status block
            verified = False
            check_error = str(exc)
            lines.append(f"auth check:     FAILED ({check_error})")

    return Output(
        data={
            "environment": ctx.env,
            "credentials_path": str(ctx.credentials_path),
            "l2_address": credential.l2_address,
            "l2_private_key": mask_private_key(credential.l2_private_key),
            "file_mode": mode,
            "insecure": warning is not None,
            "verified": verified,
            "account": account,
            "check_error": check_error,
        },
        message="\n".join(lines),
        exit_code=0 if verified is not False else 1,
    )


def cmd_auth_clear(ctx: Context, args: argparse.Namespace) -> Output:
    if args.all:
        removed = clear_all(ctx.credentials_path)
        message = (
            f"Deleted {ctx.credentials_path}"
            if removed
            else f"No credential file at {ctx.credentials_path}"
        )
        return Output(
            data={"credentials_path": str(ctx.credentials_path), "cleared": removed, "all": True},
            message=message,
        )

    deleted = clear_credential(ctx.credentials_path, ctx.env)
    message = (
        f"Deleted {ctx.credentials_path} (no environments left)"
        if deleted
        else f"Removed {ctx.env} credentials from {ctx.credentials_path}"
    )
    return Output(
        data={
            "credentials_path": str(ctx.credentials_path),
            "environment": ctx.env,
            "cleared": True,
            "all": False,
        },
        message=message,
    )


# ---------------------------------------------------------------------------
# Public market data
# ---------------------------------------------------------------------------


def cmd_markets(ctx: Context, args: argparse.Namespace) -> Output:
    client = make_public_client(ctx.env, ctx.timeout)
    params = {"market": args.market} if args.market else None
    response = _api(client).fetch_markets(params)
    results = response.get("results") or []

    kinds = _filter_csv(args.kind)
    bases = _filter_csv(args.base)
    if kinds:
        results = [m for m in results if str(m.get("asset_kind", "")).upper() in kinds]
    if bases:
        results = [m for m in results if str(m.get("base_currency", "")).upper() in bases]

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
    client = make_public_client(ctx.env, ctx.timeout)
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
    client = make_public_client(ctx.env, ctx.timeout)
    response = _api(client).fetch_bbo(args.market)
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
    client = make_public_client(ctx.env, ctx.timeout)
    response = _api(client).fetch_orderbook(args.market, {"depth": args.depth})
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
    client = make_public_client(ctx.env, ctx.timeout)
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    end_at = parse_time(args.end, now_ms)
    start_at = parse_time(args.start, end_at - int(args.days * 86_400_000))
    if start_at >= end_at:
        raise ValueError("--start must be earlier than --end")

    response = _api(client).fetch_klines(args.market, str(args.resolution), start_at, end_at)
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


def cmd_system(ctx: Context, args: argparse.Namespace) -> Output:
    client = make_public_client(ctx.env, ctx.timeout)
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


# ---------------------------------------------------------------------------
# Private account data
# ---------------------------------------------------------------------------


def cmd_account(ctx: Context, args: argparse.Namespace) -> Output:
    credential = _load_credential(ctx)
    client = make_authenticated_client(ctx.env, credential, ctx.timeout)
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
    client = make_authenticated_client(ctx.env, credential, ctx.timeout)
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
        headers=("TOKEN", "SIZE", "COST", "COST USD", "AVG ENTRY", "AVG ENTRY USD", "UPDATED"),
        rows=tuple(rows),
        right=(1, 2, 3, 4, 5),
    )


def cmd_positions(ctx: Context, args: argparse.Namespace) -> Output:
    credential = _load_credential(ctx)
    client = make_authenticated_client(ctx.env, credential, ctx.timeout)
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
    client = make_authenticated_client(ctx.env, credential, ctx.timeout)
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


def cmd_fills(ctx: Context, args: argparse.Namespace) -> Output:
    credential = _load_credential(ctx)
    client = make_authenticated_client(ctx.env, credential, ctx.timeout)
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


# ---------------------------------------------------------------------------
# Deposits
# ---------------------------------------------------------------------------


def _resolve_l2_address(ctx: Context, explicit: str | None) -> tuple[str, list[str]]:
    """Use the stored account by default and flag a mismatched override."""
    warnings: list[str] = []
    if explicit:
        try:
            credential = load_credential(ctx.credentials_path, ctx.env)
        except CredentialError:
            credential = None
        if credential and credential.l2_address.lower() != explicit.lower():
            warnings.append(
                f"--l2-address {explicit} does not match the stored {ctx.env} credential "
                f"({credential.l2_address}); funds would land in an account this CLI cannot operate"
            )
        return explicit, warnings

    credential = _load_credential(ctx)
    return credential.l2_address, warnings


def _eth_display(wei: int, digits: int = 8) -> str:
    """Render wei for display without the full 18-decimal tail."""
    return f"{Decimal(wei) / Decimal(10**18):,.{digits}f}"


def render_plan(plan: Plan, rpc_url: str) -> str:
    observations = plan.observations
    lines = [
        f"network        chain {observations.get('chain_id', '?')} via {rpc_url}",
        f"l1 wallet      {plan.l1_address}",
        f"l2 recipient   {plan.l2_address}",
        f"asset          {plan.asset.upper()}",
        f"amount         {plan.amount}",
        f"eth balance    {_eth_display(int(observations.get('eth_balance_wei', 0)), 6)} ETH",
        f"usdc balance   {format_units(int(observations.get('usdc_balance_units', 0)), 6)} USDC",
    ]
    if plan.asset == "usdc":
        lines.append(
            f"usdc allowance {format_units(int(observations.get('usdc_allowance_units', 0)), 6)} USDC"
        )

    if plan.blocked:
        lines.extend(["", f"BLOCKED  {plan.blocked}"])
    else:
        rows = [
            (
                step.label,
                step.to,
                _eth_display(step.value_wei),
                f"{step.gas:,}",
                _eth_display(step.max_cost_wei),
            )
            for step in plan.steps
        ]
        lines.extend(
            [
                "",
                format_table(
                    ("STEP", "CONTRACT", "VALUE (ETH)", "GAS", "MAX COST (ETH)"),
                    rows,
                    right=(2, 3, 4),
                ),
                "",
                f"max total cost {_eth_display(plan.max_cost_wei)} ETH",
            ]
        )

    for warning in plan.warnings:
        lines.append(f"warning: {warning}")
    lines.append("")
    lines.append("Sign these transactions in a wallet you control; this tool holds no Ethereum key.")
    return "\n".join(lines)


def cmd_deposit_plan(ctx: Context, args: argparse.Namespace) -> Output:
    l2_address, warnings = _resolve_l2_address(ctx, args.l2_address)
    config = _api(make_public_client(ctx.env, ctx.timeout)).fetch_system_config()

    rpc_url = args.rpc_url or os.environ.get("ETH_RPC_URL") or DEFAULT_RPC_URL
    with EthRpc(rpc_url, ctx.timeout) as rpc:
        plan = build_plan(
            rpc,
            config,
            l1_address=args.l1_address,
            l2_address=l2_address,
            amount=args.amount,
            asset=args.asset,
            msg_fee_wei=parse_eth(args.msg_fee),
            min_eth_reserve_wei=parse_eth(args.min_eth_reserve),
        )

    message = render_plan(plan, rpc_url)
    if warnings:
        message = "\n".join(f"warning: {warning}" for warning in warnings) + "\n" + message

    data = plan_to_dict(plan)
    data["warnings"] = warnings + data["warnings"]
    return Output(data=data, message=message, exit_code=1 if plan.blocked else 0)


def _short_hash(value: Any) -> str:
    text = str(value or "")
    if not text:
        return "-"
    return f"{text[:10]}…{text[-6:]}" if len(text) > 20 else text


def cmd_deposit_status(ctx: Context, args: argparse.Namespace) -> Output:
    credential = _load_credential(ctx)
    client = make_authenticated_client(ctx.env, credential, ctx.timeout)
    api = _api(client)

    summary = api.fetch_account_summary()
    balances = api.fetch_balances().get("results") or []
    transfers = api.fetch_transfers({"page_size": args.limit}).get("results") or []

    lines = [
        f"account        {summary.account}",
        f"status         {summary.status}",
        f"account_value  {fmt_num(summary.account_value)} {summary.settlement_asset}",
    ]
    if str(summary.status).upper() in ("", "UNSPECIFIED"):
        lines.append(
            "note           UNSPECIFIED means the account is not deployed yet; "
            "the first credit deploys it"
        )

    held = ", ".join(
        f"{item.get('token', '?')} {fmt_num(item.get('size'), 6)}" for item in balances
    )
    lines.append(f"balances       {held or 'none'}")

    if transfers:
        rows = [
            (
                fmt_ts(transfer.get("created_at")),
                transfer.get("kind", "-"),
                transfer.get("direction", "-"),
                transfer.get("token", "-"),
                fmt_num(transfer.get("amount")),
                transfer.get("status", "-"),
                transfer.get("bridge") or "-",
                _short_hash(transfer.get("external_txn_hash")),
            )
            for transfer in transfers
        ]
        lines.extend(
            [
                "",
                format_table(
                    ("TIME", "KIND", "DIR", "TOKEN", "AMOUNT", "STATUS", "BRIDGE", "L1 TX"),
                    rows,
                ),
            ]
        )
    else:
        lines.append("transfers      none")

    return Output(
        data={
            "account": summary,
            "balances": {"results": balances},
            "transfers": {"results": transfers},
        },
        message="\n".join(lines),
    )


# ---------------------------------------------------------------------------
# Argument parsing and dispatch
# ---------------------------------------------------------------------------


def _default_env() -> str:
    env = os.environ.get("PARADEX_ENV", DEFAULT_ENV)
    return env if env in VALID_ENVIRONMENTS else DEFAULT_ENV


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="paradex_cli.py",
        description="Read-only Paradex REST API client and deposit planner.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "examples:\n"
            "  paradex_cli.py auth set --address 0x...\n"
            "  paradex_cli.py markets --kind PERP --base BTC,ETH\n"
            "  paradex_cli.py summary --market BTC-USD-PERP\n"
            "  paradex_cli.py --json account\n"
            "  paradex_cli.py deposit plan --l1-address 0x... --amount 500\n"
            "  paradex_cli.py --env testnet auth status --check"
        ),
    )
    parser.add_argument(
        "--env",
        choices=VALID_ENVIRONMENTS,
        default=_default_env(),
        help="Paradex environment (default: %(default)s; env: PARADEX_ENV)",
    )
    parser.add_argument(
        "--credentials",
        metavar="PATH",
        help="credential file (default: $XDG_CONFIG_HOME/paradex/credentials.json)",
    )
    parser.add_argument("--json", action="store_true", help="emit JSON instead of tables")
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT,
        metavar="SECONDS",
        help="HTTP timeout (default: %(default)s)",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    auth = subparsers.add_parser("auth", help="manage the local credential store")
    auth_sub = auth.add_subparsers(dest="auth_command", required=True)

    auth_set = auth_sub.add_parser(
        "set",
        help="store an L2 address and private key",
        description=(
            "Store an L2 address and private key. The key is prompted for by "
            "default; --private-key is available for scripts but is visible in "
            "shell history and process listings."
        ),
    )
    auth_set.add_argument("--address", required=True, help="L2 address (main account address for a subkey)")
    auth_set.add_argument("--private-key", help="L2 private key (omit to be prompted)")
    auth_set.add_argument("--force", action="store_true", help="overwrite the file even if it is invalid")
    auth_set.add_argument("--check", action="store_true", help="verify the credentials against the API")
    auth_set.set_defaults(func=cmd_auth_set)

    auth_status = auth_sub.add_parser("status", help="show the stored credentials")
    auth_status.add_argument("--check", action="store_true", help="verify the credentials against the API")
    auth_status.set_defaults(func=cmd_auth_status)

    auth_clear = auth_sub.add_parser("clear", help="remove stored credentials")
    auth_clear.add_argument("--all", action="store_true", help="delete the whole credential file")
    auth_clear.set_defaults(func=cmd_auth_clear)

    markets = subparsers.add_parser("markets", help="list markets")
    markets.add_argument("--market", help="market symbol, e.g. BTC-USD-PERP")
    markets.add_argument("--kind", help="comma-separated asset kinds, e.g. PERP,SPOT")
    markets.add_argument("--base", help="comma-separated base assets, e.g. BTC,ETH")
    markets.add_argument("--limit", type=int, help="cap the number of rows")
    markets.set_defaults(func=cmd_markets)

    summary = subparsers.add_parser("summary", help="show market summaries")
    summary.add_argument("--market", default="ALL", help="market symbol or ALL (default: %(default)s)")
    summary.add_argument("--kind", help="with --market ALL: comma-separated asset kinds")
    summary.add_argument("--base", help="with --market ALL: comma-separated base assets")
    summary.add_argument("--limit", type=int, help="cap the number of rows")
    summary.set_defaults(func=cmd_summary)

    bbo = subparsers.add_parser("bbo", help="show the best bid and offer")
    bbo.add_argument("market", help="market symbol, e.g. BTC-USD-PERP")
    bbo.set_defaults(func=cmd_bbo)

    orderbook = subparsers.add_parser("orderbook", help="show an order-book snapshot")
    orderbook.add_argument("market", help="market symbol, e.g. BTC-USD-PERP")
    orderbook.add_argument("--depth", type=int, default=20, help="number of levels (default: %(default)s)")
    orderbook.set_defaults(func=cmd_orderbook)

    klines = subparsers.add_parser("klines", help="show OHLCV candles")
    klines.add_argument("market", help="market symbol, e.g. BTC-USD-PERP")
    klines.add_argument(
        "--resolution",
        type=int,
        choices=RESOLUTIONS,
        default=60,
        help="candle size in minutes (default: %(default)s)",
    )
    klines.add_argument("--start", help="start time (ISO 8601 or unix milliseconds)")
    klines.add_argument("--end", help="end time (ISO 8601 or unix milliseconds)")
    klines.add_argument("--days", type=float, default=7, help="lookback when --start is omitted (default: %(default)s)")
    klines.set_defaults(func=cmd_klines)

    account = subparsers.add_parser("account", help="show the account summary (requires credentials)")
    account.set_defaults(func=cmd_account)

    balances = subparsers.add_parser("balances", help="list balances (requires credentials)")
    balances.set_defaults(func=cmd_balances)

    positions = subparsers.add_parser("positions", help="list positions (requires credentials)")
    positions.add_argument("--market", help="filter by market symbol")
    positions.add_argument("--all", action="store_true", help="include closed positions")
    positions.set_defaults(func=cmd_positions)

    orders = subparsers.add_parser("orders", help="list open orders (requires credentials)")
    orders.add_argument("--market", help="filter by market symbol")
    orders.set_defaults(func=cmd_orders)

    fills = subparsers.add_parser("fills", help="list fills (requires credentials)")
    fills.add_argument("--market", help="filter by market symbol")
    fills.add_argument("--limit", type=int, default=50, help="number of fills to fetch (default: %(default)s)")
    fills.add_argument("--start", help="start time (ISO 8601 or unix milliseconds)")
    fills.add_argument("--end", help="end time (ISO 8601 or unix milliseconds)")
    fills.set_defaults(func=cmd_fills)

    system = subparsers.add_parser("system", help="show system state and time")
    system.add_argument("--config", action="store_true", help="include the system configuration")
    system.set_defaults(func=cmd_system)

    deposit = subparsers.add_parser(
        "deposit",
        help="plan and verify an Ethereum -> Paradex deposit (no L1 key held)",
    )
    deposit_sub = deposit.add_subparsers(dest="deposit_command", required=True)

    deposit_plan = deposit_sub.add_parser(
        "plan",
        help="build the unsigned approve/deposit transactions and check gas",
        description=(
            "Read L1 state, choose between USDC and ETH, and print the exact transactions "
            "to sign. Never signs and never asks for an Ethereum private key."
        ),
    )
    deposit_plan.add_argument("--l1-address", required=True, help="Ethereum wallet holding the funds")
    deposit_plan.add_argument("--amount", required=True, help="amount to deposit, e.g. 500 or 0.25")
    deposit_plan.add_argument(
        "--asset",
        choices=("auto", "usdc", "eth"),
        default="auto",
        help="auto uses USDC when the wallet has enough (default: %(default)s)",
    )
    deposit_plan.add_argument("--l2-address", help="Paradex account (default: the stored credential)")
    deposit_plan.add_argument(
        "--rpc-url",
        help="Ethereum JSON-RPC (default: $ETH_RPC_URL or a public endpoint)",
    )
    deposit_plan.add_argument(
        "--msg-fee",
        default=DEFAULT_MSG_FEE_ETH,
        metavar="ETH",
        help="ETH sent as the L1->L2 message fee (default: %(default)s)",
    )
    deposit_plan.add_argument(
        "--min-eth-reserve",
        default=DEFAULT_MIN_ETH_RESERVE_ETH,
        metavar="ETH",
        help="warn when less ETH than this remains after the plan (default: %(default)s)",
    )
    deposit_plan.set_defaults(func=cmd_deposit_plan)

    deposit_status = deposit_sub.add_parser(
        "status",
        help="show the L2 credit and recent transfers",
    )
    deposit_status.add_argument(
        "--limit",
        type=int,
        default=10,
        help="transfers to show (default: %(default)s)",
    )
    deposit_status.set_defaults(func=cmd_deposit_status)

    return parser


def resolve_credentials_path(value: str | None) -> Path:
    return Path(value).expanduser() if value else default_credentials_path()


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    ctx = Context(
        env=args.env,
        credentials_path=resolve_credentials_path(args.credentials),
        timeout=args.timeout,
    )

    try:
        output = args.func(ctx, args)
    except (CredentialError, ValueError, httpx.HTTPError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130

    print_output(output, args.json)
    return output.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
