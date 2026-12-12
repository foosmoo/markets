#!/usr/bin/env python3
"""Command-line client for the Paradex REST API, deposit planner, and limit-order CLI.

Credentials are read from a local JSON file (see ``paradex_credentials``), so
the L2 key never has to appear in the environment or on the command line.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
import time
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Sequence

import httpx

from paradex_cli import orders
from paradex_cli.client import (
    DEFAULT_TIMEOUT,
    jsonable,
    key_kind,
    make_authenticated_client,
    make_public_client,
)
from paradex_cli.credentials import (
    DEFAULT_ENV,
    normalise_env,
    VALID_ENVIRONMENTS,
    Credential,
    CredentialError,
    parse_env_file,
    clear_all,
    clear_credential,
    credential_file_warning,
    default_credentials_path,
    file_mode,
    load_credential,
    mask_private_key,
    migrate_store,
    save_credential,
)
from paradex_cli.bridge import (
    DEFAULT_PROBE_AMOUNT_ETH,
    DEFAULT_PROBE_AMOUNT_USDC,
    DEFAULT_SCAN_BLOCKS,
    BridgeHealth,
    bridge_health,
    health_to_dict,
)
from paradex_cli.deposit import (
    DEFAULT_MIN_ETH_RESERVE_ETH,
    Plan,
    bridge_tokens,
    build_plan,
    format_eth,
    format_units,
    parse_eth,
    plan_to_dict,
)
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
from paradex_cli.l1 import (
    DEFAULT_RPC_URL,
    EthRpc,
    RpcError,
    encode_allowance,
    encode_balance_of,
    transaction_detail,
)
from paradex_cli.page import DEFAULT_PAGE_TIMEOUT, render_page, serve_page

RESOLUTIONS: tuple[int, ...] = (1, 3, 5, 15, 30, 60)
KLINE_COLUMNS: tuple[str, ...] = ("TIME", "OPEN", "HIGH", "LOW", "CLOSE", "VOLUME")
L1_EXPLORERS: dict[int, str] = {
    1: "https://etherscan.io/tx/",
    11155111: "https://sepolia.etherscan.io/tx/",
}
# Default L1 endpoint per Paradex environment, so --env testnet talks to Sepolia.
L1_RPC_BY_ENV: dict[str, str] = {
    "mainnet": DEFAULT_RPC_URL,
    "testnet": "https://ethereum-sepolia-rpc.publicnode.com",
}
# A different port per environment, so the URL itself says which network it is.
PAGE_PORT_BY_ENV: dict[str, int] = {"mainnet": 8765, "testnet": 8865}
ETH_PRICE_MARKET: str = "ETH-USD-PERP"
DEFAULT_WATCH_TIMEOUT: float = 900.0
# A long watch should ride out a flaky connection rather than die on one call.
MAX_TRANSIENT_ERRORS: int = 5
DEFAULT_WATCH_INTERVAL: float = 15.0
# L1 lookups are a courtesy, not the job: never let a dead RPC stall them.
L1_DETAIL_TIMEOUT: float = 10.0

# Indirection so tests can avoid real sleeping.
_sleep = time.sleep
_time = time.monotonic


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
    except TypeError, ValueError:
        return str(value)


def fmt_pct(value: Any, digits: int = 2) -> str:
    if value is None or value == "":
        return "-"
    try:
        return f"{float(value) * 100:.{digits}f}%"
    except TypeError, ValueError:
        return str(value)


def fmt_ts(milliseconds: Any) -> str:
    if milliseconds is None or milliseconds == "":
        return "-"
    try:
        stamp = int(milliseconds) / 1000
    except TypeError, ValueError:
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
        raise ValueError(
            f"invalid time {value!r}; use ISO 8601 or unix milliseconds"
        ) from exc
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
            raise CredentialError(
                "no private key provided and stdin is not interactive"
            ) from exc
    if not private_key.strip():
        raise CredentialError("no private key provided")

    credential = Credential(
        l2_address=args.address,
        l2_private_key=private_key,
        l1_address=getattr(args, "l1_address", None),
    )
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
        f"Saved {ctx.env} credentials to {ctx.credentials_path}",
        f"  l2_address:     {credential.l2_address}",
        f"  l2_private_key: {mask_private_key(credential.l2_private_key)}",
    ]
    if credential.l1_address:
        lines.append(f"  l1_address:     {credential.l1_address}")
    if args.check:
        lines.append(f"  auth check:     OK (account {account})")

    return Output(
        data={
            "environment": ctx.env,
            "credentials_path": str(ctx.credentials_path),
            "l2_address": credential.l2_address,
            "l1_address": credential.l1_address,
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
        f"l1_address:     {credential.l1_address or '(not set)'}",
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
            "l1_address": credential.l1_address,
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


def cmd_auth_import(ctx: Context, args: argparse.Namespace) -> Output:
    """Move credentials out of a dotenv file into the store."""
    source = Path(args.source).expanduser()
    fields = parse_env_file(source)

    # A file may hold only some fields (e.g. a mainnet .env with just the L1
    # address), so merge with whatever is already stored for this environment.
    try:
        existing = load_credential(ctx.credentials_path, ctx.env)
    except CredentialError:
        existing = None

    def field(name: str) -> str | None:
        value = fields.get(name)
        if value:
            return value
        return getattr(existing, name) if existing else None

    missing = [name for name in ("l2_address", "l2_private_key") if not field(name)]
    if missing:
        raise CredentialError(
            f"{source}: missing {', '.join(missing)} and no stored {ctx.env} credential to merge with. "
            f"Store one first with `paradex-cli --env {ctx.env} auth set --address 0x...`"
        )

    credential = Credential(
        l2_address=field("l2_address"),
        l2_private_key=field("l2_private_key"),
        l1_address=field("l1_address"),
    )
    save_credential(ctx.credentials_path, ctx.env, credential, force=args.force)

    lines = [
        f"Imported into {ctx.credentials_path} for {ctx.env}",
        f"  from:           {source}",
        f"  fields found:   {', '.join(sorted(fields))}",
        f"  l2_address:     {credential.l2_address}",
        f"  l1_address:     {credential.l1_address or '(not set)'}",
        f"  l2_private_key: {mask_private_key(credential.l2_private_key)}",
    ]
    source_mode = file_mode(source)
    if source_mode and source_mode != "-rw-------":
        lines.append(
            f"  warning:        {source} has mode {source_mode} and holds a key; "
            "the import has succeeded, so chmod 600 it or delete it"
        )
    return Output(
        data={
            "environment": ctx.env,
            "credentials_path": str(ctx.credentials_path),
            "source": str(source),
            "fields": sorted(fields),
            "l2_address": credential.l2_address,
            "l1_address": credential.l1_address,
        },
        message="\n".join(lines),
    )


def _rpc_url(ctx: Context, explicit: str | None = None) -> str:
    """Pick the L1 endpoint: --rpc-url, then $ETH_RPC_URL, then the env default."""
    return (
        explicit
        or os.environ.get("ETH_RPC_URL")
        or L1_RPC_BY_ENV.get(ctx.env, DEFAULT_RPC_URL)
    )


def _option_rows(client: Any) -> list[OptionRow]:
    markets = _api(client).fetch_markets(None).get("results") or []
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    return build_rows(markets, now_ms=now_ms)


def cmd_options_list(ctx: Context, args: argparse.Namespace) -> Output:
    client = make_public_client(ctx.env, ctx.timeout)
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
        "Quote one with: paradex-cli "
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
    client = make_public_client(ctx.env, ctx.timeout)
    api = _api(client)
    rows = _option_rows(client)
    row = find_symbol(rows, args.symbol)
    if row is None:
        raise ValueError(
            f"no option market {args.symbol!r} on {ctx.env}; "
            "find one with `paradex-cli options list --underlying BTC --max-dte 30`"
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


def _resolve_l1_address(ctx: Context, explicit: str | None) -> str | None:
    """Use --l1-address when given, else the address stored for this environment."""
    if explicit:
        return explicit
    try:
        return load_credential(ctx.credentials_path, ctx.env).l1_address
    except CredentialError:
        return None


def cmd_auth_clear(ctx: Context, args: argparse.Namespace) -> Output:
    if args.all:
        removed = clear_all(ctx.credentials_path)
        message = (
            f"Deleted {ctx.credentials_path}"
            if removed
            else f"No credential file at {ctx.credentials_path}"
        )
        return Output(
            data={
                "credentials_path": str(ctx.credentials_path),
                "cleared": removed,
                "all": True,
            },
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


def cmd_auth_migrate(ctx: Context, args: argparse.Namespace) -> Output:
    report = migrate_store(ctx.credentials_path, dry_run=args.dry_run)
    status = report["status"]
    path = ctx.credentials_path

    if status == "absent":
        return Output(
            data=report, message=f"No credential file at {path}; nothing to migrate"
        )
    if status == "current":
        return Output(
            data=report,
            message=f"{path} is already in the current format; nothing to migrate",
        )

    renamed = ", ".join(
        f"{change['from']} -> {change['to']}" for change in report["changes"]
    )
    renamed = renamed or "no environment keys to rename"
    if status == "would-migrate":
        return Output(
            data=report,
            message=f"Would rewrite {path}: {renamed} (dry run; nothing written)",
        )
    return Output(data=report, message=f"Rewrote {path}: {renamed}")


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


# ---------------------------------------------------------------------------
# Order lifecycle (the first write capability)
# ---------------------------------------------------------------------------

MAIN_KEY_WARNING = (
    "warning: this key is the account's main signer; it can withdraw and transfer, "
    "not just trade. A registered subkey would be safer for trading."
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
    client = make_authenticated_client(ctx.env, credential, ctx.timeout)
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
    client = make_authenticated_client(ctx.env, credential, ctx.timeout)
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
    client = make_authenticated_client(ctx.env, credential, ctx.timeout)
    _api(client).cancel_order(args.order_id)
    return Output(
        data={"order_id": args.order_id, "cancelled": True},
        message=f"cancel submitted for order {args.order_id}",
    )


def cmd_order_cancel_all(ctx: Context, args: argparse.Namespace) -> Output:
    credential = _load_credential(ctx)
    client = make_authenticated_client(ctx.env, credential, ctx.timeout)
    params = {"market": args.market} if args.market else None
    _api(client).cancel_all_orders(params)
    return Output(
        data={"market": args.market, "cancelled": True},
        message=f"cancel-all submitted for {args.market or 'all markets'}",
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
        f"note           this funds {plan.l2_address}, controlled by the stored L2 key",
        f"asset          {plan.asset.upper()}",
        f"amount         {plan.amount}",
        f"eth balance    {_eth_display(int(observations.get('eth_balance_wei', 0)), 6)} ETH",
        f"usdc balance   {format_units(int(observations.get('usdc_balance_units', 0)), 6)} USDC",
    ]
    if plan.asset == "usdc":
        lines.append(
            f"usdc allowance {format_units(int(observations.get('usdc_allowance_units', 0)), 6)} USDC"
        )
    approve_target = observations.get("usdc_approve_units")
    if approve_target and approve_target != plan.amount_units:
        lines.append(
            f"approve target {format_units(int(approve_target), 6)} USDC"
            " (stands for later deposits)"
        )
    if plan.overhead_usd is not None:
        pct = (
            f" ({plan.overhead_pct:.1f}% of the deposit)"
            if plan.overhead_pct is not None
            else ""
        )
        lines.append(
            f"est. overhead  ${plan.overhead_usd:,.2f}{pct}  "
            f"(gas {_eth_display(plan.gas_total_wei)} + fee {_eth_display(plan.msg_fee_wei)} ETH)"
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
    lines.append(
        "Sign these transactions in a wallet you control; this tool holds no Ethereum key."
    )
    return "\n".join(lines)


def _eth_price_usd(client: Any) -> float | None:
    """Fetch the ETH mark price from Paradex; None when unavailable."""
    try:
        results = (
            _api(client)
            .fetch_markets_summary({"market": ETH_PRICE_MARKET})
            .get("results")
            or []
        )
        if results:
            return float(results[0]["mark_price"])
    except Exception:  # noqa: BLE001 - a missing price only skips the overhead checks
        return None
    return None


def _build_deposit_plan(
    ctx: Context, args: argparse.Namespace
) -> tuple[Plan, str, list[str]]:
    """Shared planning path for `deposit plan` and `deposit page`."""
    l1_address = _resolve_l1_address(ctx, args.l1_address)
    if not l1_address:
        raise CredentialError(
            "no L1 address: pass --l1-address 0x..., or store one with "
            f"`paradex-cli --env {ctx.env} auth set --l1-address 0x...`"
        )
    l2_address, warnings = _resolve_l2_address(ctx, args.l2_address)
    client = make_public_client(ctx.env, ctx.timeout)
    config = _api(client).fetch_system_config()
    eth_price = _eth_price_usd(client)

    rpc_url = _rpc_url(ctx, args.rpc_url)
    with EthRpc(rpc_url, ctx.timeout) as rpc:
        plan = build_plan(
            rpc,
            config,
            l1_address=l1_address,
            l2_address=l2_address,
            amount=args.amount,
            asset=args.asset,
            msg_fee_wei=parse_eth(args.msg_fee) if args.msg_fee else None,
            min_eth_reserve_wei=parse_eth(args.min_eth_reserve),
            paraclear_address=getattr(config, "paraclear_address", None),
            approve_amount=getattr(args, "allowance", None),
            eth_price_usd=eth_price,
            max_fee_pct=args.max_fee_pct,
            min_deposit_usd=args.min_deposit,
        )

    if getattr(args, "strict", False) and plan.warnings and not plan.blocked:
        plan = replace(
            plan,
            blocked="strict: " + "; ".join(plan.warnings),
            steps=(),
        )
    return plan, rpc_url, warnings


def _page_hint(ctx: Context, args: argparse.Namespace) -> str:
    """The equivalent `deposit page` invocation for a plan, so it is one copy-paste away."""
    parts = ["paradex-cli"]
    if ctx.env != DEFAULT_ENV:
        parts += ["--env", ctx.env]
    if getattr(args, "l1_address", None):
        parts += ["--l1-address", args.l1_address]
    parts += ["deposit", "page", "--amount", args.amount]
    if getattr(args, "asset", "auto") != "auto":
        parts += ["--asset", args.asset]
    if getattr(args, "allowance", None):
        parts += ["--allowance", args.allowance]
    return " ".join(parts)


def cmd_deposit_plan(ctx: Context, args: argparse.Namespace) -> Output:
    plan, rpc_url, warnings = _build_deposit_plan(ctx, args)

    message = render_plan(plan, rpc_url)
    if not plan.blocked and plan.steps:
        message = f"{message}\n\nplan only: nothing is signed. Sign it with:\n  {_page_hint(ctx, args)}"
    if warnings:
        message = (
            "\n".join(f"warning: {warning}" for warning in warnings) + "\n" + message
        )

    data = plan_to_dict(plan)
    data["warnings"] = warnings + data["warnings"]
    return Output(data=data, message=message, exit_code=1 if plan.blocked else 0)


def verify_hashes(
    rpc_url: str,
    hashes: Sequence[str],
    *,
    timeout: float = 120.0,
    interval: float = 6.0,
    rpc: Any = None,
) -> list[dict[str, Any]]:
    """Check each L1 hash against an independent node, waiting for receipts.

    The signing page relies on the wallet's provider; this is the independent
    check, so a transaction that was dropped before broadcast shows up as
    ``not found`` instead of silently looking successful.
    """
    results: list[dict[str, Any]] = []
    owned = rpc is None
    client = rpc or EthRpc(rpc_url, 20.0)
    try:
        pending = {h: None for h in hashes}
        deadline = _time() + timeout
        while True:
            for h in pending:
                if pending[h] is not None:
                    continue
                receipt = _receipt(client, h)
                if receipt is not None:
                    pending[h] = receipt
            if (
                all(value is not None for value in pending.values())
                or _time() >= deadline
            ):
                break
            _sleep(interval)
        for h in hashes:
            receipt = pending[h]
            if receipt is None:
                # Distinguish "still in the mempool" from "never accepted", so a
                # rejected broadcast is not mistaken for a slow confirmation.
                status = "pending" if _transaction_exists(client, h) else "not found"
                results.append({"hash": h, "status": status, "block": None})
            else:
                ok = receipt.get("status") == "0x1"
                results.append(
                    {
                        "hash": h,
                        "status": "mined" if ok else "reverted",
                        "block": int(receipt["blockNumber"], 16),
                    }
                )
    finally:
        if owned:
            client.close()
    return results


def _transaction_exists(client: Any, tx_hash: str) -> bool:
    try:
        return bool(client.call("eth_getTransactionByHash", [tx_hash]))
    except Exception:  # noqa: BLE001 - an RPC hiccup is not evidence either way
        return False


def _receipt(client: Any, tx_hash: str) -> dict[str, Any] | None:
    try:
        return client.call("eth_getTransactionReceipt", [tx_hash])
    except Exception:  # noqa: BLE001 - a transient RPC error just means "try again"
        return None


def cmd_deposit_page(ctx: Context, args: argparse.Namespace) -> Output:
    plan, rpc_url, warnings = _build_deposit_plan(ctx, args)
    data = plan_to_dict(plan)
    data["warnings"] = warnings + data["warnings"]
    if plan.blocked:
        raise ValueError(f"plan is blocked: {plan.blocked}")

    chain_id = int(plan.observations.get("chain_id", 0))
    html = render_page(data, etherscan_base=L1_EXPLORERS.get(chain_id), env=ctx.env)
    if args.out:
        Path(args.out).expanduser().write_text(html, encoding="utf-8")
        print(f"wrote {Path(args.out).expanduser()}")

    port = args.port if args.port is not None else PAGE_PORT_BY_ENV.get(ctx.env, 0)
    payload = serve_page(
        html,
        port=port,
        open_browser=not args.no_open,
        timeout=args.page_timeout,
        label=f"{ctx.env}, chain {chain_id}",
    )
    if payload is None:
        return Output(
            data=data,
            message="no result: the signing page was closed or timed out",
            exit_code=1,
        )
    if "error" in payload:
        return Output(
            data={"page": payload},
            message=f"page error: {payload['error']}",
            exit_code=1,
        )

    txs = payload.get("txs") or []
    hashes = [tx.get("hash") for tx in txs if tx.get("hash")]
    checks = (
        verify_hashes(rpc_url, hashes, timeout=args.verify_timeout) if hashes else []
    )
    by_hash = {check["hash"]: check for check in checks}

    rows = []
    failed = False
    for tx in txs:
        check = by_hash.get(tx.get("hash"), {})
        status = check.get("status", "unknown")
        if status != "mined":
            failed = True
        rows.append(
            (tx.get("label", "-"), tx.get("hash", "-"), status, check.get("block", "-"))
        )

    message_lines = [
        f"l2 recipient   {plan.l2_address}",
        f"asset          {plan.asset.upper()}  {plan.amount}",
    ]
    if payload.get("account"):
        message_lines.append(f"signer         {payload['account']}")
    if payload.get("note"):
        message_lines.append(f"page note      {payload['note']}")
    if rows:
        message_lines.extend(
            ["", format_table(("STEP", "L1 TX HASH", "CHAIN STATUS", "BLOCK"), rows)]
        )
        if failed:
            statuses = {row[2] for row in rows}
            message_lines.append("")
            if "not found" in statuses:
                message_lines.append(
                    "a transaction was never accepted into the mempool (dropped before broadcast); "
                    "the deposit did not complete and no gas was spent on it"
                )
            if "pending" in statuses:
                message_lines.append(
                    "a transaction is still pending in the mempool; re-run `deposit watch`"
                )
    else:
        message_lines.append("no transactions were submitted")
        failed = True
    message_lines.append("")
    message_lines.append("Verify the credit with: paradex-cli deposit status")

    return Output(
        data={"plan": data, "result": payload, "checks": checks},
        message="\n".join(message_lines),
        exit_code=1 if failed else 0,
    )


def _balance_sizes(balances: list[dict[str, Any]]) -> dict[str, Decimal]:
    """Every token's size, so a non-USDC credit is not invisible."""
    return {
        str(item.get("token", "?")): Decimal(str(item.get("size") or "0"))
        for item in balances
    }


def _sizes_delta(
    before: dict[str, Decimal], after: dict[str, Decimal]
) -> dict[str, tuple[Decimal, Decimal]]:
    return {
        token: (before.get(token, Decimal(0)), after.get(token, Decimal(0)))
        for token in sorted(set(before) | set(after))
        if before.get(token) != after.get(token)
    }


def _completed_deposits(transfers: list[dict[str, Any]]) -> set[str]:
    """Deposit transfers that actually credited, ignoring PENDING and AVAILABLE."""
    return {
        str(transfer.get("id"))
        for transfer in transfers
        if str(transfer.get("kind", "")).upper() == "DEPOSIT"
        and str(transfer.get("status", "")).upper() == "COMPLETED"
    }


def _deposit_statuses(api: Any, limit: int) -> list[tuple[str, str]]:
    transfers = api.fetch_transfers({"page_size": limit}).get("results") or []
    return [
        (str(t.get("kind", "")), str(t.get("status", "")))
        for t in transfers
        if str(t.get("kind", "")).upper() == "DEPOSIT"
    ]


def cmd_deposit_watch(ctx: Context, args: argparse.Namespace) -> Output:
    credential = _load_credential(ctx)
    client = make_authenticated_client(ctx.env, credential, ctx.timeout)
    api = _api(client)

    def snapshot() -> tuple[dict[str, Decimal], Any, set[str]]:
        summary = api.fetch_account_summary()
        balances = api.fetch_balances().get("results") or []
        transfers = api.fetch_transfers({"page_size": args.limit}).get("results") or []
        return _balance_sizes(balances), summary, _completed_deposits(transfers)

    reference = snapshot()
    reference_sizes, reference_summary, _ = reference
    started = _time()
    attempts = 1
    errors = 0
    state = reference
    latest_statuses = dict(_deposit_statuses(api, args.limit))
    landed = False

    def arrived(sizes: dict[str, Decimal], summary: Any, completed: set[str]) -> bool:
        # Any balance moving, a completed deposit, or the account deploying
        # (UNSPECIFIED -> ACTIVE) all count: restricting this to USDC would miss
        # an ETH credit and a bare deployment.
        return (
            sizes != reference_sizes
            or bool(completed)
            or str(summary.status) != str(reference_summary.status)
        )

    # A watch started after the credit landed finds nothing moving; say so
    # rather than reporting "ACTIVE -> ACTIVE, unchanged" as if nothing happened.
    already = arrived(*reference)
    while not already:
        sizes, summary, completed = state
        if arrived(sizes, summary, completed):
            landed = True
            break
        if _time() - started + args.interval > args.watch_timeout:
            break
        _sleep(args.interval)
        attempts += 1
        try:
            state = snapshot()
            errors = 0
            latest_statuses = dict(_deposit_statuses(api, args.limit))
        except httpx.HTTPError:
            errors += 1
            if errors >= MAX_TRANSIENT_ERRORS:
                raise
            continue

    if already and not landed:
        landed = True

    sizes, summary, _ = state
    data = {
        "account": credential.l2_address,
        "status_before": str(reference_summary.status),
        "status_after": str(summary.status),
        "balances_before": {t: str(v) for t, v in reference_sizes.items()},
        "balances_after": {t: str(v) for t, v in sizes.items()},
        "attempts": attempts,
        "landed": landed,
    }

    if not landed:
        seen = (
            ", ".join(f"{k}:{v}" for k, v in sorted(latest_statuses.items()))
            or "no deposit record seen"
        )
        data["observed"] = latest_statuses
        return Output(
            data=data,
            message=(
                f"no L2 credit after {args.watch_timeout:g}s ({attempts} checks). "
                f"Deposit status seen: {seen}"
            ),
            exit_code=1,
        )

    lines = [
        f"account        {summary.account}",
        f"status         {reference_summary.status} -> {summary.status}",
    ]
    delta = _sizes_delta(reference_sizes, sizes)
    if delta:
        for token, (before, after) in delta.items():
            lines.append(f"balance        {token} {before} -> {after}")
    else:
        lines.append("balance        unchanged")
    if already:
        lines.append("note           already credited before the watch started")
    lines.append(f"elapsed        ~{_time() - started:.0f}s")
    return Output(data=data, message="\n".join(lines))


def cmd_deposit_check(ctx: Context, args: argparse.Namespace) -> Output:
    """Probe both bridges so a dead rail is visible before signing anything."""
    config = _api(make_public_client(ctx.env, ctx.timeout)).fetch_system_config()
    tokens = bridge_tokens(config)
    rpc_url = _rpc_url(ctx, args.rpc_url)

    checks: list[BridgeHealth] = []
    chain_id: int | None = None
    with EthRpc(rpc_url, ctx.timeout) as rpc:
        chain_id = rpc.chain_id()
        expected = int(str(getattr(config, "l1_chain_id", "1")))
        if chain_id != expected:
            raise ValueError(
                f"RPC is on chain {chain_id} but {ctx.env} uses chain {expected}; "
                "point --rpc-url at an endpoint on that chain"
            )
        head = rpc.block_number()
        for symbol, amount in (("USDC", args.usdc_amount), ("ETH", args.eth_amount)):
            token = tokens.get(symbol)
            if token is None:
                continue
            checks.append(
                bridge_health(
                    rpc,
                    token,
                    amount=amount,
                    sender=_resolve_l1_address(ctx, args.l1_address),
                    blocks=args.blocks,
                    head=head,
                    paraclear=getattr(config, "paraclear_address", None),
                )
            )

    rows = tuple(
        (
            check.symbol,
            check.address,
            check.identity or "-",
            check.held_display,
            check.cap_display or "unreadable",
            check.simulation,
            "-" if check.deposit_events is None else str(check.deposit_events),
            check.verdict,
        )
        for check in checks
    )
    lines = [
        f"network        chain {chain_id} via {rpc_url}",
        f"l1 wallet      {args.l1_address or 'not given (simulations skipped)'}",
        f"probing        {args.usdc_amount} USDC and {args.eth_amount} ETH, {args.blocks:,} blocks back",
        "",
        format_table(
            (
                "BRIDGE",
                "CONTRACT",
                "IDENTITY",
                "HELD",
                "CAP",
                "SIMULATED",
                "DEPOSITS",
                "VERDICT",
            ),
            rows,
        ),
    ]
    for check in checks:
        if check.notes:
            lines.append("")
            lines.append(f"{check.symbol}:")
            lines.extend(f"  - {note}" for note in check.notes)

    def usable(symbol: str) -> bool:
        return any(check.symbol == symbol and check.usable for check in checks)

    # "auto" mirrors the planner, which prefers USDC and does not silently
    # fall back to the ETH bridge.
    wanted = args.asset.lower()
    if wanted == "eth":
        ok = usable("ETH")
    else:
        ok = usable("USDC")

    lines.extend(
        ["", "verdict: " + ", ".join(f"{c.symbol} {c.verdict}" for c in checks)]
    )
    if not ok:
        lines.append(
            "no usable bridge for the selected asset; do not approve an allowance yet"
        )

    return Output(
        data={
            "chain_id": chain_id,
            "checks": [health_to_dict(c) for c in checks],
            "usable": ok,
        },
        message="\n".join(lines),
        exit_code=0 if ok else 1,
    )


def _l1_wallet_lines(rpc: Any, wallet: str, ctx: Context) -> list[tuple[str, str]]:
    """Read the L1 wallet and bridge allowance for an explicit address."""
    if not wallet:
        return []
    tokens = bridge_tokens(
        _api(make_public_client(ctx.env, ctx.timeout)).fetch_system_config()
    )
    usdc = tokens.get("USDC")
    if usdc is None:
        return []
    eth_balance = rpc.get_balance(wallet)
    usdc_balance = rpc.call_uint(usdc.token, encode_balance_of(wallet))
    allowance = rpc.call_uint(usdc.token, encode_allowance(wallet, usdc.bridge))
    return [
        ("l1 wallet", wallet),
        ("l1 eth", f"{format_eth(eth_balance)} ETH"),
        ("l1 usdc", f"{format_units(usdc_balance, usdc.decimals)} USDC"),
        (
            "l1 allowance",
            f"{format_units(allowance, usdc.decimals)} USDC to the bridge",
        ),
    ]


def _l1_transfer_details(
    rpc: Any,
    transfers: list[dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], list[tuple[str, str]]]:
    """Confirmations and message nonce for each transfer that has an L1 hash."""
    hashes = [t["external_txn_hash"] for t in transfers if t.get("external_txn_hash")]
    if not hashes:
        return {}, []
    try:
        head = rpc.block_number()
        details = {h: transaction_detail(rpc, h, head) for h in dict.fromkeys(hashes)}
    except (RpcError, httpx.HTTPError) as exc:
        return {}, [("l1 note", f"L1 confirmations unavailable: {exc}")]
    return details, []


def _confirmations(detail: dict[str, Any] | None) -> str:
    """Render confirmations without turning missing data into a wrong answer."""
    if not detail:
        return "-"
    state = detail.get("state")
    if state == "mined":
        confirmations = detail.get("confirmations")
        return str(confirmations) if confirmations is not None else "-"
    if state == "receipt-unavailable":
        confirmations = detail.get("confirmations")
        if confirmations is None:
            return "receipt unavailable"
        return f"{confirmations} (receipt unavailable)"
    if state == "pending":
        return "pending"
    if state == "not-found":
        return "not found"
    return "-"


def _message_nonce(detail: dict[str, Any] | None) -> str:
    if not detail:
        return "-"
    nonce = detail.get("message_nonce")
    return str(nonce) if nonce is not None else "-"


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
    # L1 work runs only when an L1 address is known: --l1-address, or the one
    # stored for this environment. Without either, no Ethereum calls are made.
    details: dict[str, dict[str, Any]] = {}
    extra_l1: list[tuple[str, str]] = []
    l1_address = _resolve_l1_address(ctx, getattr(args, "l1_address", None))
    want_l1 = bool(l1_address)
    if want_l1:
        rpc_url = _rpc_url(ctx, getattr(args, "rpc_url", None))
        try:
            with EthRpc(rpc_url, min(ctx.timeout, L1_DETAIL_TIMEOUT)) as rpc:
                extra_l1.extend(_l1_wallet_lines(rpc, l1_address, ctx))
                details, notes = _l1_transfer_details(rpc, transfers)
                extra_l1.extend(notes)
        except (RpcError, httpx.HTTPError) as exc:
            extra_l1.append(("l1 note", f"L1 detail unavailable: {exc}"))

    lines.extend(f"{name:<14} {value}" for name, value in extra_l1)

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
        base = ("TIME", "KIND", "DIR", "TOKEN", "AMOUNT", "STATUS", "BRIDGE", "L1 TX")
        rows = []
        for transfer in transfers:
            l1_hash = transfer.get("external_txn_hash") or "-"
            row = [
                fmt_ts(transfer.get("created_at")),
                transfer.get("kind", "-"),
                transfer.get("direction", "-"),
                transfer.get("token", "-"),
                fmt_num(transfer.get("amount")),
                transfer.get("status", "-"),
                transfer.get("bridge") or "-",
                l1_hash,
            ]
            if want_l1:
                detail = details.get(transfer.get("external_txn_hash") or "")
                row.extend([_confirmations(detail), _message_nonce(detail)])
            rows.append(tuple(row))
        headers = base + (("L1 CONF", "MSG NONCE") if want_l1 else ())
        lines.extend(["", format_table(headers, rows, right=(8, 9) if want_l1 else ())])
    else:
        lines.append("transfers      none")

    return Output(
        data={
            "account": summary,
            "balances": {"results": balances},
            "transfers": {"results": transfers},
            "l1": [{"name": name, "value": value} for name, value in extra_l1],
            "l1_transfers": {h: d for h, d in details.items()},
        },
        message="\n".join(lines),
    )


# ---------------------------------------------------------------------------
# Argument parsing and dispatch
# ---------------------------------------------------------------------------


def _default_env() -> str:
    """The environment when --env is absent.

    An unusable PARADEX_ENV is an error rather than a silent fall back to the
    default; substituting one environment for another is exactly the mistake the
    naming exists to prevent.
    """
    raw = os.environ.get("PARADEX_ENV")
    return normalise_env(raw) if raw else DEFAULT_ENV


def resolve_env(explicit: str | None = None) -> str:
    """The environment for this invocation: --env, else PARADEX_ENV, else mainnet."""
    return normalise_env(explicit) if explicit else _default_env()


def _env_arg(value: str) -> str:
    """argparse adapter so --env prod fails with our message, not a generic one."""
    try:
        return normalise_env(value)
    except CredentialError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def require_write_permission(ctx: Context, args: argparse.Namespace) -> None:
    """Refuse a write against mainnet unless ``--allow-mainnet`` was given.

    Testnet needs no flag: a mistake there costs nothing, a mainnet one does not.
    Reads are never guarded. A command opts in by marking its parser with
    ``_add_write_arguments``; cancels included, so the guard is uniform.
    """
    if not getattr(args, "writes", False):
        return
    if ctx.env == "mainnet" and not getattr(args, "allow_mainnet", False):
        raise ValueError(
            "refusing to write to mainnet without --allow-mainnet; mainnet is the real "
            "environment. Re-run with --allow-mainnet to proceed, or use --env testnet."
        )


def _add_write_arguments(parser: argparse.ArgumentParser) -> None:
    """Mark a parser as writing, and let it opt in to mainnet."""
    parser.set_defaults(writes=True)
    parser.add_argument(
        "--allow-mainnet",
        action="store_true",
        help="required for a write against mainnet (the real environment); testnet needs nothing",
    )


def _add_order_arguments(parser: argparse.ArgumentParser) -> None:
    """The shared arguments of `order plan` and `order place`."""
    parser.add_argument(
        "--market", required=True, help="market symbol, e.g. BTC-USD-PERP"
    )
    parser.add_argument(
        "--side", required=True, choices=("buy", "sell"), help="order side"
    )
    parser.add_argument(
        "--size", required=True, help="size in the market's own units (not notional)"
    )
    parser.add_argument(
        "--price", help="limit price, or the word 'mark' to use the mark price"
    )
    parser.add_argument(
        "--type", default="limit", help="order type (only limit is supported)"
    )
    parser.add_argument(
        "--client-id",
        help="client order id (generated when omitted; reuse it to retry safely)",
    )
    parser.add_argument(
        "--reduce-only", action="store_true", help="only reduce an existing position"
    )


def _add_plan_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--l1-address",
        help="Ethereum wallet holding the funds (default: the address stored for this environment)",
    )
    parser.add_argument(
        "--amount", required=True, help="amount to deposit, e.g. 500 or 0.25"
    )
    parser.add_argument(
        "--asset",
        choices=("auto", "usdc", "eth"),
        default="auto",
        help="auto uses USDC when the wallet has enough (default: %(default)s)",
    )
    parser.add_argument(
        "--l2-address", help="Paradex account (default: the stored credential)"
    )
    parser.add_argument(
        "--rpc-url",
        help="Ethereum JSON-RPC (default: $ETH_RPC_URL, else the endpoint for --env)",
    )
    parser.add_argument(
        "--msg-fee",
        metavar="ETH",
        help="ETH sent as the L1->L2 message fee (default: the bridge's fee at current gas)",
    )
    parser.add_argument(
        "--min-eth-reserve",
        default=DEFAULT_MIN_ETH_RESERVE_ETH,
        metavar="ETH",
        help="warn when less ETH than this remains after the plan (default: %(default)s)",
    )
    parser.add_argument(
        "--max-fee-pct",
        type=float,
        default=2.0,
        metavar="PCT",
        help="warn when gas and the message fee exceed this share of the deposit (default: %(default)s)",
    )
    parser.add_argument(
        "--min-deposit",
        type=float,
        default=5.0,
        metavar="USD",
        help="warn when the deposit is smaller than this (default: %(default)s)",
    )
    parser.add_argument(
        "--allowance",
        metavar="USDC",
        help="USDC allowance to approve; defaults to the deposit amount. A larger "
        "value avoids paying for an approve on each deposit",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="treat every warning as a blocker",
    )


def _add_global_options(
    parser: argparse.ArgumentParser, *, in_subcommand: bool = False
) -> None:
    """Add --env/--credentials/--json/--timeout.

    In a subcommand they default to SUPPRESS, so an option given globally is not
    overwritten by the subcommand's default and ``deposit status --env testnet``
    works as well as ``--env testnet deposit status``.
    """
    suppress = argparse.SUPPRESS
    # %(default)s cannot be expanded when the default is SUPPRESS.
    env_help = (
        f"Paradex environment; {', '.join(VALID_ENVIRONMENTS)} (env: PARADEX_ENV)"
    )
    timeout_help = (
        "HTTP timeout in seconds"
        if in_subcommand
        else "HTTP timeout (default: %(default)s)"
    )

    parser.add_argument(
        "--env",
        type=_env_arg,
        choices=VALID_ENVIRONMENTS,
        default=suppress if in_subcommand else None,
        help=env_help,
    )
    parser.add_argument(
        "--credentials",
        metavar="PATH",
        default=suppress if in_subcommand else None,
        help="credential file (default: $XDG_CONFIG_HOME/paradex/credentials.json)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        default=suppress if in_subcommand else False,
        help="emit JSON instead of tables",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=suppress if in_subcommand else DEFAULT_TIMEOUT,
        metavar="SECONDS",
        help=timeout_help,
    )


def _propagate_global_options(parser: argparse.ArgumentParser) -> None:
    """Make the global options valid after every subcommand, at any depth."""
    for action in parser._actions:
        if not isinstance(action, argparse._SubParsersAction):
            continue
        for sub in action.choices.values():
            _add_global_options(sub, in_subcommand=True)
            _propagate_global_options(sub)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="paradex-cli",
        description="Paradex REST API client, key-free L1 deposit planner, and guarded limit-order CLI.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "examples:\n"
            "  paradex-cli auth set --address 0x...\n"
            "  paradex-cli markets --kind PERP --base BTC,ETH\n"
            "  paradex-cli summary --market BTC-USD-PERP\n"
            "  paradex-cli --json account\n"
            "  paradex-cli deposit check --l1-address 0x...\n"
            "  paradex-cli deposit plan --l1-address 0x... --amount 500\n"
            "  paradex-cli --env testnet auth status --check"
        ),
    )
    _add_global_options(parser)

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
    auth_set.add_argument(
        "--address",
        required=True,
        help="L2 address (main account address for a subkey)",
    )
    auth_set.add_argument("--private-key", help="L2 private key (omit to be prompted)")
    auth_set.add_argument(
        "--l1-address",
        help="Ethereum address for this environment (public; used as the default for L1 commands)",
    )
    auth_set.add_argument(
        "--force", action="store_true", help="overwrite the file even if it is invalid"
    )
    auth_set.add_argument(
        "--check", action="store_true", help="verify the credentials against the API"
    )
    auth_set.set_defaults(func=cmd_auth_set)

    auth_status = auth_sub.add_parser("status", help="show the stored credentials")
    auth_status.add_argument(
        "--check", action="store_true", help="verify the credentials against the API"
    )
    auth_status.set_defaults(func=cmd_auth_status)

    auth_import = auth_sub.add_parser(
        "import",
        help="import credentials from a dotenv file into the store",
        description="Read a .env-style file (L1/L2 addresses and the L2 key) into the credential store.",
    )
    auth_import.add_argument(
        "--from",
        dest="source",
        required=True,
        metavar="PATH",
        help="dotenv file to read",
    )
    auth_import.add_argument(
        "--force", action="store_true", help="overwrite the whole store file"
    )
    auth_import.set_defaults(func=cmd_auth_import)

    auth_clear = auth_sub.add_parser("clear", help="remove stored credentials")
    auth_clear.add_argument(
        "--all", action="store_true", help="delete the whole credential file"
    )
    auth_clear.set_defaults(func=cmd_auth_clear)

    auth_migrate = auth_sub.add_parser(
        "migrate",
        help="rewrite an older store to the current format",
        description=(
            "Version 1 stored the live environment under 'prod'. This renames it to "
            "'mainnet' in place, refusing when the store is ambiguous. A bare store of "
            "the current version is left untouched."
        ),
    )
    auth_migrate.add_argument(
        "--dry-run", action="store_true", help="report the change without writing"
    )
    auth_migrate.set_defaults(func=cmd_auth_migrate)

    markets = subparsers.add_parser("markets", help="list markets")
    markets.add_argument("--market", help="market symbol, e.g. BTC-USD-PERP")
    markets.add_argument("--kind", help="comma-separated asset kinds, e.g. PERP,SPOT")
    markets.add_argument("--base", help="comma-separated base assets, e.g. BTC,ETH")
    markets.add_argument("--limit", type=int, help="cap the number of rows")
    markets.set_defaults(func=cmd_markets)

    summary = subparsers.add_parser("summary", help="show market summaries")
    summary.add_argument(
        "--market", default="ALL", help="market symbol or ALL (default: %(default)s)"
    )
    summary.add_argument(
        "--kind", help="with --market ALL: comma-separated asset kinds"
    )
    summary.add_argument(
        "--base", help="with --market ALL: comma-separated base assets"
    )
    summary.add_argument("--limit", type=int, help="cap the number of rows")
    summary.set_defaults(func=cmd_summary)

    bbo = subparsers.add_parser("bbo", help="show the best bid and offer")
    bbo.add_argument("market", help="market symbol, e.g. BTC-USD-PERP")
    bbo.set_defaults(func=cmd_bbo)

    orderbook = subparsers.add_parser("orderbook", help="show an order-book snapshot")
    orderbook.add_argument("market", help="market symbol, e.g. BTC-USD-PERP")
    orderbook.add_argument(
        "--depth", type=int, default=20, help="number of levels (default: %(default)s)"
    )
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
    klines.add_argument(
        "--days",
        type=float,
        default=7,
        help="lookback when --start is omitted (default: %(default)s)",
    )
    klines.set_defaults(func=cmd_klines)

    account = subparsers.add_parser(
        "account", help="show the account summary (requires credentials)"
    )
    account.set_defaults(func=cmd_account)

    balances = subparsers.add_parser(
        "balances", help="list balances (requires credentials)"
    )
    balances.set_defaults(func=cmd_balances)

    positions = subparsers.add_parser(
        "positions", help="list positions (requires credentials)"
    )
    positions.add_argument("--market", help="filter by market symbol")
    positions.add_argument(
        "--all", action="store_true", help="include closed positions"
    )
    positions.set_defaults(func=cmd_positions)

    orders_cmd = subparsers.add_parser(
        "orders", help="list open orders (requires credentials)"
    )
    orders_cmd.add_argument("--market", help="filter by market symbol")
    orders_cmd.set_defaults(func=cmd_orders)

    order = subparsers.add_parser(
        "order", help="place, inspect and cancel orders (requires credentials)"
    )
    order_sub = order.add_subparsers(dest="order_command", required=True)

    order_plan = order_sub.add_parser(
        "plan",
        help="validate an order and print the preview without submitting it",
        description="Builds the same order `order place` would send, checks it against the market, and prints it.",
    )
    _add_order_arguments(order_plan)
    order_plan.set_defaults(func=cmd_order_plan)

    order_place = order_sub.add_parser(
        "place",
        help="validate and submit a limit order",
        description="Runs the same checks as `order plan`, then submits the order.",
    )
    _add_order_arguments(order_place)
    _add_write_arguments(order_place)
    order_place.set_defaults(func=cmd_order_place)

    order_modify = order_sub.add_parser(
        "modify",
        help="replace an open limit order (use --dry-run to preview)",
        description=(
            "Builds the replacement with the same checks as `place`, then submits it against an "
            "existing order id. It replaces the whole order, not a partial patch; --dry-run previews."
        ),
    )
    order_modify.add_argument("order_id", help="order id to modify")
    _add_order_arguments(order_modify)
    order_modify.add_argument(
        "--dry-run", action="store_true", help="validate and preview without submitting"
    )
    _add_write_arguments(order_modify)
    order_modify.set_defaults(func=cmd_order_modify)

    order_show = order_sub.add_parser("show", help="show one order by id")
    order_show.add_argument("order_id", help="order id")
    order_show.set_defaults(func=cmd_order_show)

    order_cancel = order_sub.add_parser("cancel", help="cancel one order by id")
    order_cancel.add_argument("order_id", help="order id")
    _add_write_arguments(order_cancel)
    order_cancel.set_defaults(func=cmd_order_cancel)

    order_cancel_all = order_sub.add_parser(
        "cancel-all", help="cancel all open orders, optionally for one market"
    )
    order_cancel_all.add_argument("--market", help="limit the cancel to this market")
    _add_write_arguments(order_cancel_all)
    order_cancel_all.set_defaults(func=cmd_order_cancel_all)

    fills = subparsers.add_parser("fills", help="list fills (requires credentials)")
    fills.add_argument("--market", help="filter by market symbol")
    fills.add_argument(
        "--limit",
        type=int,
        default=50,
        help="number of fills to fetch (default: %(default)s)",
    )
    fills.add_argument("--start", help="start time (ISO 8601 or unix milliseconds)")
    fills.add_argument("--end", help="end time (ISO 8601 or unix milliseconds)")
    fills.set_defaults(func=cmd_fills)

    options = subparsers.add_parser(
        "options", help="discover option markets (no collateral needed)"
    )
    options_sub = options.add_subparsers(dest="options_command", required=True)

    options_list = options_sub.add_parser(
        "list",
        help="filter the option chain by underlying, expiry, strike and type",
        description=(
            "Lists thousands of option markets on the API, so all filters are applied "
            "client-side. Nothing here needs a funded account."
        ),
    )
    options_list.add_argument("--underlying", help="base asset(s), e.g. BTC or BTC,ETH")
    options_list.add_argument("--type", help="C (call), P (put), or C,P")
    options_list.add_argument("--expiry", help="expiry date, YYYY-MM-DD")
    options_list.add_argument("--min-dte", type=int, help="minimum days to expiry")
    options_list.add_argument("--max-dte", type=int, help="maximum days to expiry")
    options_list.add_argument(
        "--strike", help="strike or range, e.g. 55000 or 50000-60000"
    )
    options_list.add_argument(
        "--sort",
        choices=("expiry", "strike", "symbol"),
        default="expiry",
        help="sort order (default: %(default)s)",
    )
    options_list.add_argument(
        "--limit", type=int, default=40, help="rows to show (default: %(default)s)"
    )
    options_list.set_defaults(func=cmd_options_list)

    options_show = options_sub.add_parser(
        "show", help="quote one option: mark, IV, greeks, contract facts"
    )
    options_show.add_argument(
        "symbol", help="market symbol, e.g. BTC-USD-11DEC26-55000-C"
    )
    options_show.set_defaults(func=cmd_options_show)

    system = subparsers.add_parser("system", help="show system state and time")
    system.add_argument(
        "--config", action="store_true", help="include the system configuration"
    )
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
    _add_plan_arguments(deposit_plan)
    deposit_plan.set_defaults(func=cmd_deposit_plan)

    deposit_page = deposit_sub.add_parser(
        "page",
        help="run the plan and serve a local page that signs it with your wallet",
        description=(
            "Run the same checks as `deposit plan`, then serve a local page that sends the "
            "approve and deposit through the injected wallet. The page holds no keys."
        ),
    )
    _add_plan_arguments(deposit_page)
    deposit_page.add_argument(
        "--out", metavar="PATH", help="also write the HTML to this path"
    )
    deposit_page.add_argument(
        "--port",
        type=int,
        help="local port (default: 8765 for mainnet, 8865 for testnet)",
    )
    deposit_page.add_argument(
        "--no-open", action="store_true", help="do not open a browser"
    )
    deposit_page.add_argument(
        "--page-timeout",
        type=float,
        default=DEFAULT_PAGE_TIMEOUT,
        metavar="SECONDS",
        help="stop serving after this long (default: %(default)s)",
    )
    deposit_page.add_argument(
        "--verify-timeout",
        type=float,
        default=120.0,
        metavar="SECONDS",
        help="wait this long for on-chain confirmation after signing (default: %(default)s)",
    )
    _add_write_arguments(deposit_page)
    deposit_page.set_defaults(func=cmd_deposit_page)

    deposit_check = deposit_sub.add_parser(
        "check",
        help="probe both bridges for deposit readiness (no signing)",
        description=(
            "Read each bridge's identity, cap and balance, count recent deposits, and simulate "
            "a deposit from --l1-address. Use this before approving an allowance."
        ),
    )
    deposit_check.add_argument(
        "--l1-address",
        help="wallet to simulate from; without it simulations are skipped",
    )
    deposit_check.add_argument(
        "--usdc-amount",
        default=DEFAULT_PROBE_AMOUNT_USDC,
        metavar="USDC",
        help="USDC amount to simulate (default: %(default)s)",
    )
    deposit_check.add_argument(
        "--eth-amount",
        default=DEFAULT_PROBE_AMOUNT_ETH,
        metavar="ETH",
        help="ETH amount to simulate (default: %(default)s)",
    )
    deposit_check.add_argument(
        "--blocks",
        type=int,
        default=DEFAULT_SCAN_BLOCKS,
        metavar="N",
        help="look back this many blocks for deposits (default: %(default)s)",
    )
    deposit_check.add_argument(
        "--asset",
        choices=("auto", "usdc", "eth"),
        default="auto",
        help="which bridge the exit code reflects; auto means USDC, as the planner prefers (default: %(default)s)",
    )
    deposit_check.add_argument(
        "--rpc-url",
        help="Ethereum JSON-RPC (default: $ETH_RPC_URL, else the endpoint for --env)",
    )
    deposit_check.set_defaults(func=cmd_deposit_check)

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
    deposit_status.add_argument(
        "--l1-address",
        help="also show this L1 wallet's ETH, USDC and bridge allowance",
    )
    deposit_status.add_argument(
        "--rpc-url",
        help="Ethereum JSON-RPC for --l1-address (default: $ETH_RPC_URL, else the endpoint for --env)",
    )
    deposit_status.set_defaults(func=cmd_deposit_status)

    deposit_watch = deposit_sub.add_parser(
        "watch",
        help="poll until the deposit lands on L2 or the timeout expires",
        description="Poll the L2 balance and transfers until the credit appears.",
    )
    deposit_watch.add_argument(
        "--watch-timeout",
        dest="watch_timeout",
        type=float,
        default=DEFAULT_WATCH_TIMEOUT,
        metavar="SECONDS",
        help="give up after this long (default: %(default)s)",
    )
    deposit_watch.add_argument(
        "--interval",
        type=float,
        default=DEFAULT_WATCH_INTERVAL,
        metavar="SECONDS",
        help="seconds between checks (default: %(default)s)",
    )
    deposit_watch.add_argument(
        "--limit",
        type=int,
        default=10,
        help="transfers to inspect per check (default: %(default)s)",
    )
    deposit_watch.set_defaults(func=cmd_deposit_watch)

    _propagate_global_options(parser)
    return parser


def resolve_credentials_path(value: str | None) -> Path:
    return Path(value).expanduser() if value else default_credentials_path()


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        # Resolving the environment is inside the try so an unusable PARADEX_ENV
        # is reported like any other error rather than escaping as a traceback.
        ctx = Context(
            env=resolve_env(args.env),
            credentials_path=resolve_credentials_path(args.credentials),
            timeout=args.timeout,
        )
        require_write_permission(ctx, args)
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
