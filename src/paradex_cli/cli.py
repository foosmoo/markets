#!/usr/bin/env python3
"""Command-line client for the Paradex REST API, deposit planner, and limit-order CLI.

Public addresses are read from a local JSON file (see ``paradex_cli.credentials``)
while L2 private keys are stored in the OS keyring, never on disk or in the environment.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path
from typing import Sequence

import httpx

from paradex_cli.bridge import (
    DEFAULT_PROBE_AMOUNT_ETH,
    DEFAULT_PROBE_AMOUNT_USDC,
    DEFAULT_SCAN_BLOCKS,
    bridge_health as bridge_health,
)
from paradex_cli.client import (
    DEFAULT_TIMEOUT as DEFAULT_TIMEOUT,
    make_authenticated_client as make_authenticated_client,
    make_public_client as make_public_client,
)
from paradex_cli.cmd_auth import (
    cmd_auth_clear,
    cmd_auth_import,
    cmd_auth_migrate,
    cmd_auth_set,
    cmd_auth_status,
)
from paradex_cli.cmd_subkeys import (
    cmd_auth_subkey_cidrs as cmd_auth_subkey_cidrs,
    cmd_auth_subkey_create as cmd_auth_subkey_create,
    cmd_auth_subkey_list as cmd_auth_subkey_list,
    cmd_auth_subkey_rename as cmd_auth_subkey_rename,
    cmd_auth_subkey_revoke as cmd_auth_subkey_revoke,
    cmd_auth_subkey_show as cmd_auth_subkey_show,
    cmd_auth_subkey_use as cmd_auth_subkey_use,
    register_subkey_parsers,
)
from paradex_cli.cmd_deposit import (
    DEFAULT_WATCH_INTERVAL,
    DEFAULT_WATCH_TIMEOUT,
    _build_deposit_plan as _build_deposit_plan,
    _confirmations as _confirmations,
    _rpc_url as _rpc_url,
    cmd_deposit_check,
    cmd_deposit_page,
    cmd_deposit_plan,
    cmd_deposit_status,
    cmd_deposit_watch,
    render_plan as render_plan,
    verify_hashes as verify_hashes,
)
from paradex_cli.cmd_markets import (
    RESOLUTIONS,
    cmd_bbo,
    cmd_klines,
    cmd_markets,
    cmd_options_list,
    cmd_options_show,
    cmd_orderbook,
    cmd_summary,
    cmd_system,
)
from paradex_cli.cmd_orders import (
    cmd_account,
    cmd_balances,
    cmd_fills,
    cmd_order_cancel,
    cmd_order_cancel_all,
    cmd_order_modify,
    cmd_order_place,
    cmd_order_plan,
    cmd_order_show,
    cmd_orders,
    cmd_positions,
)
from paradex_cli.credentials import (
    DEFAULT_ENV,
    VALID_ENVIRONMENTS,
    CredentialError,
    default_credentials_path,
    normalise_env,
)
from paradex_cli.deposit import DEFAULT_MIN_ETH_RESERVE_ETH
from paradex_cli.formatting import (
    Context,
    Output as Output,
    fmt_num as fmt_num,
    fmt_pct as fmt_pct,
    fmt_ts as fmt_ts,
    format_key_values as format_key_values,
    format_table as format_table,
    parse_time as parse_time,
    print_output,
)
from paradex_cli.l1 import EthRpc as EthRpc
from paradex_cli.page import DEFAULT_PAGE_TIMEOUT, serve_page as serve_page

# Indirection so tests can avoid real sleeping.
_sleep = time.sleep
_time = time.monotonic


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


def _add_rpc_url_argument(
    parser: argparse.ArgumentParser,
    help_text: str = "Ethereum JSON-RPC (default: $ETH_RPC_URL, else the endpoint for --env)",
) -> None:
    parser.add_argument("--rpc-url", help=help_text)


def _add_time_range_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--start", help="start time (ISO 8601 or unix milliseconds)")
    parser.add_argument("--end", help="end time (ISO 8601 or unix milliseconds)")


def _add_market_filter(
    parser: argparse.ArgumentParser, help_text: str = "filter by market symbol"
) -> None:
    parser.add_argument("--market", help=help_text)


def _add_l1_address_argument(parser: argparse.ArgumentParser, help_text: str) -> None:
    parser.add_argument("--l1-address", help=help_text)


def _add_limit_argument(
    parser: argparse.ArgumentParser, help_text: str, *, default: int | None = None
) -> None:
    kwargs: dict[str, object] = {"type": int, "help": help_text}
    if default is not None:
        kwargs["default"] = default
    parser.add_argument("--limit", **kwargs)


def _add_kind_base_arguments(
    parser: argparse.ArgumentParser, *, kind_help: str, base_help: str
) -> None:
    parser.add_argument("--kind", help=kind_help)
    parser.add_argument("--base", help=base_help)
    _add_limit_argument(parser, "cap the number of rows")


def _add_plan_arguments(parser: argparse.ArgumentParser) -> None:
    _add_l1_address_argument(
        parser,
        "Ethereum wallet holding the funds (default: the address stored for this environment)",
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
    _add_rpc_url_argument(parser)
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
        "--subkey",
        action="store_true",
        help="store a pre-registered subkey without overwriting the main key",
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
        help="upgrade a version 1 or version 2 store to OS keyring storage",
        description=(
            "Upgrade an older credential file to version 3: renames 'prod' to 'mainnet' "
            "on version 1 stores, moves L2 private keys into the OS keyring, verifies "
            "readback, and scrubs plaintext keys from credentials.json."
        ),
    )
    auth_migrate.add_argument(
        "--dry-run", action="store_true", help="report the change without writing"
    )
    auth_migrate.set_defaults(func=cmd_auth_migrate)
    register_subkey_parsers(auth_sub, add_write_arguments=_add_write_arguments)

    markets = subparsers.add_parser("markets", help="list markets")
    _add_market_filter(markets, "market symbol, e.g. BTC-USD-PERP")
    _add_kind_base_arguments(
        markets,
        kind_help="comma-separated asset kinds, e.g. PERP,SPOT",
        base_help="comma-separated base assets, e.g. BTC,ETH",
    )
    markets.set_defaults(func=cmd_markets)

    summary = subparsers.add_parser("summary", help="show market summaries")
    summary.add_argument(
        "--market", default="ALL", help="market symbol or ALL (default: %(default)s)"
    )
    _add_kind_base_arguments(
        summary,
        kind_help="with --market ALL: comma-separated asset kinds",
        base_help="with --market ALL: comma-separated base assets",
    )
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
    _add_time_range_arguments(klines)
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
    _add_market_filter(positions)
    positions.add_argument(
        "--all", action="store_true", help="include closed positions"
    )
    positions.set_defaults(func=cmd_positions)

    orders_cmd = subparsers.add_parser(
        "orders", help="list open orders (requires credentials)"
    )
    _add_market_filter(orders_cmd)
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
    _add_market_filter(order_cancel_all, "limit the cancel to this market")
    _add_write_arguments(order_cancel_all)
    order_cancel_all.set_defaults(func=cmd_order_cancel_all)

    fills = subparsers.add_parser("fills", help="list fills (requires credentials)")
    _add_market_filter(fills)
    _add_limit_argument(
        fills, "number of fills to fetch (default: %(default)s)", default=50
    )
    _add_time_range_arguments(fills)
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
    _add_limit_argument(options_list, "rows to show (default: %(default)s)", default=40)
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
    _add_l1_address_argument(
        deposit_check, "wallet to simulate from; without it simulations are skipped"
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
    _add_rpc_url_argument(deposit_check)
    deposit_check.set_defaults(func=cmd_deposit_check)

    deposit_status = deposit_sub.add_parser(
        "status", help="show the L2 credit and recent transfers"
    )
    _add_limit_argument(
        deposit_status, "transfers to show (default: %(default)s)", default=10
    )
    _add_l1_address_argument(
        deposit_status, "also show this L1 wallet's ETH, USDC and bridge allowance"
    )
    _add_rpc_url_argument(
        deposit_status,
        "Ethereum JSON-RPC for --l1-address (default: $ETH_RPC_URL, else the endpoint for --env)",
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
    _add_limit_argument(
        deposit_watch,
        "transfers to inspect per check (default: %(default)s)",
        default=10,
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
