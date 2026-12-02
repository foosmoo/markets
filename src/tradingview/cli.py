"""The ``tradingview`` command-line client for the TradingView MCP server.

Read-only: it logs in, lists the server's tools, and calls the wrapped ones.
Global flags (``--url``, ``--json``) go before the subcommand.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mcp.types import CallToolResult, TextContent

from tradingview import auth, budget, tools
from tradingview.client import (
    AuthRequired,
    RateLimitError,
    TransportError,
    call_tool,
    list_tools,
)


def _content_text(result: CallToolResult) -> str:
    return "\n".join(
        block.text for block in result.content if isinstance(block, TextContent)
    )


def _structured(result: CallToolResult) -> Any:
    if result.structured_content is not None:
        return result.structured_content
    # Some servers (and the test double) return the payload as JSON text only.
    text = _content_text(result)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def _failure(result: CallToolResult, payload: Any) -> str | None:
    """An MCP-level error, or the server's envelope reporting ``success: false``.

    The TradingView tools signal application failures *inside* a successful MCP
    result, so checking only ``is_error`` would print an empty table instead of
    the error.
    """
    if result.is_error:
        return _content_text(result) or "the tool reported an error"
    return tools.envelope_error(payload)


def _emit(result: CallToolResult | None, *, as_json: bool, tool: str) -> int:
    if result is None:  # --dry-run printed the plan; nothing was sent
        return 0
    payload = _structured(result)
    failure = _failure(result, payload)
    if failure is not None:
        print(f"error: {failure}", file=sys.stderr)
        return 1
    if as_json:
        print(json.dumps(payload, indent=2, default=str))
        return 0
    formatter = tools.FORMATTERS.get(tool, tools.format_generic)
    print(formatter(tools.unwrap(payload)))
    return 0


def _outcome(result: CallToolResult) -> str:
    if result.is_error:
        return "error"
    if tools.envelope_error(_structured(result)) is not None:
        return "rejected"
    return "ok"


def _run(
    args: argparse.Namespace,
    url: str,
    tool: str,
    arguments: dict[str, Any],
) -> CallToolResult | None:
    """Dispatch one tool call, recording it against the daily budget.

    ``None`` means ``--dry-run``: the plan was printed and nothing was sent.
    """
    if args.dry_run:
        plan = {"tool": tool, "arguments": arguments}
        if args.json:
            print(json.dumps(plan, indent=2, sort_keys=True))
        else:
            print(
                f"dry run: would call {tool} with {json.dumps(arguments, sort_keys=True)}"
            )
        return None
    try:
        result = asyncio.run(call_tool(url, tool, arguments))
    except AuthRequired:
        # No call was attempted, so it does not count against the budget.
        raise
    except RateLimitError, TransportError:
        budget.note_call(tool, "error", limit=args.daily_cap)
        raise
    budget.note_call(tool, _outcome(result), limit=args.daily_cap)
    return result


# --- auth -------------------------------------------------------------------


def _cmd_auth_login(args: argparse.Namespace, url: str) -> int:
    auth.login(url)
    print(f"logged in to {url}")
    return 0


def _cmd_auth_status(args: argparse.Namespace, url: str) -> int:
    info = auth.KeyringTokenStorage(url).describe()
    if not info.get("authenticated"):
        print("not authenticated")
        return 1
    print(f"authenticated to {info['server']}")
    if info.get("scope"):
        print(f"scope: {info['scope']}")
    expires_in = info.get("expires_in")
    if expires_in is not None:
        if expires_in <= 0:
            held = " (a refresh token is stored)" if info.get("refresh_token") else ""
            print(f"access token: expired{held}")
        else:
            print(f"expires_in: {expires_in}s")
    return 0


def _cmd_auth_logout(args: argparse.Namespace, url: str) -> int:
    auth.logout(url)
    print(f"logged out of {url}")
    return 0


def _warn_stale() -> None:
    budget.warn(
        "the budget configuration is over 90 days old — re-run "
        "`tradingview budget config` to check the plan's allowance"
    )


def _cmd_budget_usage(args: argparse.Namespace, url: str) -> int:
    info = budget.summary(limit=args.daily_cap)
    if info["stale"]:
        _warn_stale()
    if args.json:
        print(json.dumps(info, indent=2, sort_keys=True))
        return 0
    print(
        f"{info['used']} of {info['cap']} MCP calls used today "
        f"({info['remaining']} left) — {info['day']} UTC"
    )
    print(f"note: {info['scope']}")
    return 0


def _cmd_budget_show(args: argparse.Namespace, url: str) -> int:
    info = budget.config_summary(override=args.daily_cap)
    if info["stale"]:
        _warn_stale()
    if args.json:
        print(json.dumps(info, indent=2, sort_keys=True))
        return 0
    print(f"daily cap: {info['cap']} (from {info['source']})")
    if info["plan"]:
        addon = " + AI add-on" if info["ai_addon"] else ""
        print(f"plan: {info['plan']}{addon}")
    if info["configured_at"]:
        print(f"configured: {info['configured_at']}")
    print(f"config file: {info['config_path']}")
    return 0


def _prompt_budget() -> tuple[str, bool, int | None]:
    plan = (
        input("Plan (essential, plus, premium, ultimate) [premium]: ").strip().lower()
        or "premium"
    )
    addon = input("AI add-on (500 requests/day)? [n]: ").strip().lower() in {"y", "yes"}
    derived = budget.plan_cap(plan, addon)
    while True:
        raw = input(f"Daily cap [{derived}]: ").strip()
        if not raw:
            return plan, addon, None
        try:
            return plan, addon, int(raw)
        except ValueError:
            print(
                "enter a whole number, or press Enter for the default",
                file=sys.stderr,
            )


def _cmd_budget_config(args: argparse.Namespace, url: str) -> int:
    override = args.daily_cap
    if args.plan is None and override is None:
        if not sys.stdin.isatty():
            print(
                "error: no terminal to prompt on; pass --plan (with optional "
                "--ai and --daily-cap)",
                file=sys.stderr,
            )
            return 1
        try:
            plan, addon, override = _prompt_budget()
        except EOFError, KeyboardInterrupt:
            print("error: configuration cancelled", file=sys.stderr)
            return 1
    else:
        plan, addon = (args.plan or "premium").lower(), bool(args.ai)

    if plan not in budget.PLANS:
        known = ", ".join(sorted(set(budget.PLANS)))
        print(f"error: unknown plan {plan!r}; known plans: {known}", file=sys.stderr)
        return 1
    cap_value = override if override is not None else budget.plan_cap(plan, addon)
    if cap_value < 1:
        print("error: the daily cap must be at least 1", file=sys.stderr)
        return 1

    budget.save_config(
        {
            "plan": plan,
            "ai_addon": addon,
            "daily_cap": cap_value,
            "configured_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
    )
    addon_note = " + AI add-on" if addon else ""
    print(f"daily cap set to {cap_value} ({plan}{addon_note})")
    return 0


# --- generic ----------------------------------------------------------------


def _cmd_tools_list(args: argparse.Namespace, url: str) -> int:
    if args.dry_run:
        if args.json:
            print(json.dumps({"request": "tools/list"}))
        else:
            print("dry run: would list the server's tools")
        return 0
    available = asyncio.run(list_tools(url))
    if args.json:
        print(
            json.dumps(
                {
                    "tools": [
                        {"name": t.name, "description": t.description}
                        for t in available
                    ]
                },
                indent=2,
            )
        )
    else:
        print(tools.format_tools(available))
    return 0


def _cmd_call(args: argparse.Namespace, url: str) -> int:
    arguments: dict[str, Any] = {}
    if args.args_file:
        arguments = json.loads(Path(args.args_file).read_text())
    elif args.args:
        arguments = json.loads(args.args)
    return _emit(
        _run(args, url, args.tool, arguments), as_json=args.json, tool=args.tool
    )


# --- typed read-only wrappers ----------------------------------------------


def _cmd_ohlcv(args: argparse.Namespace, url: str) -> int:
    arguments: dict[str, Any] = {"symbol": args.symbol}
    if args.interval:
        arguments["interval"] = args.interval
    if args.count:
        arguments["count"] = args.count
    if args.date_from:
        arguments["date_from"] = args.date_from
    if args.date_to:
        arguments["date_to"] = args.date_to
    if args.summary:
        arguments["summary"] = True
    return _emit(
        _run(args, url, "mcp-tv-get-ohlcv", arguments),
        as_json=args.json,
        tool="mcp-tv-get-ohlcv",
    )


def _cmd_search(args: argparse.Namespace, url: str) -> int:
    arguments = {"query": args.query}
    if args.type:
        arguments["type_filter"] = args.type
    return _emit(
        _run(args, url, "mcp-tv-search-symbols", arguments),
        as_json=args.json,
        tool="mcp-tv-search-symbols",
    )


def _cmd_symbol(args: argparse.Namespace, url: str) -> int:
    arguments: dict[str, Any] = {"symbol": args.symbol}
    if args.columns:
        arguments["columns"] = [c.strip() for c in args.columns.split(",") if c.strip()]
    return _emit(
        _run(args, url, "mcp-tv-get-symbol-data", arguments),
        as_json=args.json,
        tool="mcp-tv-get-symbol-data",
    )


def _cmd_technicals(args: argparse.Namespace, url: str) -> int:
    arguments = {"symbol": args.symbol}
    if args.interval:
        arguments["interval"] = args.interval
    return _emit(
        _run(args, url, "mcp-tv-get-technicals-rating", arguments),
        as_json=args.json,
        tool="mcp-tv-get-technicals-rating",
    )


def _cmd_screener(args: argparse.Namespace, url: str) -> int:
    # The server rejects a screener call with no filter, preset or symbolset;
    # checking here saves a call from the daily budget.
    if not (args.filters or args.preset or args.symbolset):
        print(
            "error: the screener needs at least one of --filters, --preset or "
            "--symbolset",
            file=sys.stderr,
        )
        return 1
    arguments: dict[str, Any] = {}
    if args.market:
        arguments["market"] = args.market
    if args.filters:
        arguments["filters"] = json.loads(args.filters)
    if args.preset:
        arguments["filter_preset"] = args.preset
    if args.symbolset:
        arguments["symbolset"] = [
            item.strip() for item in args.symbolset.split(",") if item.strip()
        ]
    if args.sort_by:
        arguments["sort_by"] = args.sort_by
    if args.sort_order:
        arguments["sort_order"] = args.sort_order
    if args.limit:
        arguments["limit"] = args.limit
    if args.columns:
        arguments["columns"] = [c.strip() for c in args.columns.split(",") if c.strip()]
    return _emit(
        _run(args, url, "mcp-tv-run-screener", arguments),
        as_json=args.json,
        tool="mcp-tv-run-screener",
    )


def _cmd_news(args: argparse.Namespace, url: str) -> int:
    arguments: dict[str, Any] = {"symbol": args.symbol}
    if args.lang:
        arguments["lang"] = args.lang
    if args.limit:
        arguments["limit"] = args.limit
    if args.offset:
        arguments["offset"] = args.offset
    return _emit(
        _run(args, url, "mcp-tv-get-news", arguments),
        as_json=args.json,
        tool="mcp-tv-get-news",
    )


# --- parser -----------------------------------------------------------------


def _add_global_flags(parser: argparse.ArgumentParser, *, subcommand: bool) -> None:
    """Add the global flags, accepted before *or* after the subcommand.

    On a subcommand their default is ``SUPPRESS``, so a flag given *before* the
    subcommand survives: the subparser then never writes its own default over
    it. (Sharing one parent parser would not work — ``set_defaults`` mutates the
    shared action objects, which is exactly the trap this avoids.)
    """

    def default(value: object) -> object:
        return argparse.SUPPRESS if subcommand else value

    parser.add_argument("--url", default=default(None), help="MCP server URL")
    parser.add_argument(
        "--json", action="store_true", default=default(False), help="emit raw JSON"
    )
    parser.add_argument(
        "--daily-cap", type=int, default=default(None), help="daily MCP call cap"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=default(False),
        help="print the tool call without making it",
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tradingview",
        description="Read-only client for the TradingView MCP server.",
    )
    _add_global_flags(parser, subcommand=False)
    sub = parser.add_subparsers(dest="command", required=True)

    def leaf(parent, name: str, help: str, handler):
        child = parent.add_parser(name, help=help)
        _add_global_flags(child, subcommand=True)
        child.set_defaults(handler=handler)
        return child

    auth_parser = sub.add_parser("auth", help="log in, inspect or clear credentials")
    auth_sub = auth_parser.add_subparsers(dest="auth_command", required=True)
    leaf(auth_sub, "login", "log in via the browser", _cmd_auth_login)
    leaf(auth_sub, "status", "show whether tokens are stored", _cmd_auth_status)
    leaf(auth_sub, "logout", "remove the stored tokens", _cmd_auth_logout)

    tools_parser = sub.add_parser("tools", help="inspect the server's tools")
    tools_sub = tools_parser.add_subparsers(dest="tools_command", required=True)
    leaf(tools_sub, "list", "list every tool the server exposes", _cmd_tools_list)

    budget_parser = sub.add_parser("budget", help="the MCP call budget")
    budget_sub = budget_parser.add_subparsers(dest="budget_command", required=True)
    config = leaf(
        budget_sub, "config", "set the plan and the daily cap", _cmd_budget_config
    )
    config.add_argument(
        "--plan", default=None, help="essential, plus, premium or ultimate"
    )
    config.add_argument(
        "--ai", action="store_true", help="the AI add-on (raises the cap to 500)"
    )
    leaf(budget_sub, "show", "show the stored configuration", _cmd_budget_show)
    leaf(budget_sub, "usage", "show today's call count", _cmd_budget_usage)

    call = leaf(sub, "call", "call any tool by name", _cmd_call)
    call.add_argument("tool")
    call.add_argument("--args", help="arguments as a JSON object")
    call.add_argument("--args-file", help="path to a JSON arguments file")

    ohlcv = leaf(sub, "ohlcv", "historical OHLCV bars", _cmd_ohlcv)
    ohlcv.add_argument("symbol")
    ohlcv.add_argument("--interval")
    ohlcv.add_argument("--count", type=int)
    ohlcv.add_argument("--from", dest="date_from")
    ohlcv.add_argument("--to", dest="date_to")
    ohlcv.add_argument("--summary", action="store_true")

    search = leaf(sub, "search", "resolve a ticker or name", _cmd_search)
    search.add_argument("query")
    search.add_argument("--type")

    symbol = leaf(sub, "symbol", "screener columns for one symbol", _cmd_symbol)
    symbol.add_argument("symbol")
    symbol.add_argument("--columns")

    technicals = leaf(
        sub, "technicals", "indicator snapshot for a symbol", _cmd_technicals
    )
    technicals.add_argument("symbol")
    technicals.add_argument("--interval")

    screener = leaf(sub, "screener", "run the screener", _cmd_screener)
    screener.add_argument("--market")
    screener.add_argument("--filters", help="filters as a JSON object")
    screener.add_argument("--preset", help="a named filter preset")
    screener.add_argument("--symbolset", help="explicit symbols, comma separated")
    screener.add_argument("--sort-by")
    screener.add_argument("--sort-order")
    screener.add_argument("--limit", type=int)
    screener.add_argument("--columns")

    news = leaf(sub, "news", "latest headlines for a symbol", _cmd_news)
    news.add_argument("symbol")
    news.add_argument("--lang")
    news.add_argument("--limit", type=int)
    news.add_argument("--offset", type=int)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    url = args.url or os.environ.get("TRADINGVIEW_MCP_URL") or auth.DEFAULT_SERVER_URL
    try:
        return args.handler(args, url)
    except auth.KeyringUnavailable as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except auth.DiscoveryFailed as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except AuthRequired as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except (RateLimitError, TransportError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except (json.JSONDecodeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
