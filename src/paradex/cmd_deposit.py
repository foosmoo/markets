"""L1-to-L2 deposit planning, bridge probing, signing page, and watch commands."""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any, Sequence

import httpx

from paradex.bridge import BridgeHealth, health_to_dict
from paradex.cmd_auth import _load_credential
from paradex.credentials import (
    DEFAULT_ENV,
    CredentialError,
    load_credential,
    load_l1_address,
    load_main_credential,
)
from paradex.funds import FundError, read_l2_wallet_usdc_balance
from paradex.deposit import (
    Plan,
    bridge_tokens,
    build_plan,
    format_eth,
    format_units,
    parse_eth,
    plan_to_dict,
)
from paradex.formatting import Context, Output, _api, fmt_num, fmt_ts, format_table
from paradex.l1 import (
    DEFAULT_RPC_URL,
    RpcError,
    encode_allowance,
    encode_balance_of,
    transaction_detail,
)
from paradex.page import render_page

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


def _cli() -> Any:
    from paradex import cli

    return cli


def _rpc_url(ctx: Context, explicit: str | None = None) -> str:
    """Pick the L1 endpoint: --rpc-url, then $ETH_RPC_URL, then the env default."""
    return (
        explicit
        or os.environ.get("ETH_RPC_URL")
        or L1_RPC_BY_ENV.get(ctx.env, DEFAULT_RPC_URL)
    )


def _resolve_l1_address(ctx: Context, explicit: str | None) -> str | None:
    """Use --l1-address when given, else the public address stored for this env."""
    if explicit:
        return explicit
    return load_l1_address(ctx.credentials_path, ctx.env)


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
            f"`paradex --env {ctx.env} auth set --l1-address 0x...`"
        )
    l2_address, warnings = _resolve_l2_address(ctx, args.l2_address)
    client = _cli().make_public_client(ctx.env, ctx.timeout)
    config = _api(client).fetch_system_config()
    eth_price = _eth_price_usd(client)

    rpc_url = _rpc_url(ctx, args.rpc_url)
    with _cli().EthRpc(rpc_url, ctx.timeout) as rpc:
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
    parts = ["paradex"]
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
    plan, rpc_url, warnings = _cli()._build_deposit_plan(ctx, args)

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
    c = _cli()
    results: list[dict[str, Any]] = []
    owned = rpc is None
    client = rpc or c.EthRpc(rpc_url, 20.0)
    try:
        pending = {h: None for h in hashes}
        deadline = c._time() + timeout
        while True:
            for h in pending:
                if pending[h] is not None:
                    continue
                receipt = _receipt(client, h)
                if receipt is not None:
                    pending[h] = receipt
            if (
                all(value is not None for value in pending.values())
                or c._time() >= deadline
            ):
                break
            c._sleep(interval)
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
    c = _cli()
    plan, rpc_url, warnings = c._build_deposit_plan(ctx, args)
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
    payload = c.serve_page(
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
        c.verify_hashes(rpc_url, hashes, timeout=args.verify_timeout) if hashes else []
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
    message_lines.append("Verify the credit with: paradex deposit status")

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
    c = _cli()
    credential = _load_credential(ctx)
    client = c.make_authenticated_client(ctx.env, credential, ctx.timeout)
    api = _api(client)

    def snapshot() -> tuple[dict[str, Decimal], Any, set[str]]:
        summary = api.fetch_account_summary()
        balances = api.fetch_balances().get("results") or []
        transfers = api.fetch_transfers({"page_size": args.limit}).get("results") or []
        return _balance_sizes(balances), summary, _completed_deposits(transfers)

    reference = snapshot()
    reference_sizes, reference_summary, reference_completed = reference
    started = c._time()
    attempts = 1
    errors = 0
    state = reference
    latest_statuses = dict(_deposit_statuses(api, args.limit))
    landed = False

    def arrived(sizes: dict[str, Decimal], summary: Any, completed: set[str]) -> bool:
        # Any balance moving, a newly completed deposit, or the account deploying
        # (UNSPECIFIED -> ACTIVE) all count: restricting this to USDC would miss
        # an ETH credit and a bare deployment, while ignoring pre-existing
        # completed IDs avoids falsely reporting a repeat deposit as landed.
        return (
            sizes != reference_sizes
            or bool(completed - reference_completed)
            or str(summary.status) != str(reference_summary.status)
        )

    def progress(note: str | None = None) -> None:
        elapsed = max(0, int(c._time() - started))
        seen = (
            ", ".join(f"{k}:{v}" for k, v in sorted(latest_statuses.items()))
            or "no deposit record seen"
        )
        detail = note or f"seen: {seen}"
        print(
            f"watching for L2 credit... attempt {attempts}, {elapsed}s/{args.watch_timeout:g}s ({detail})",
            file=sys.stderr,
            flush=True,
        )

    while True:
        sizes, summary, completed = state
        if arrived(sizes, summary, completed):
            landed = True
            break
        if c._time() - started + args.interval > args.watch_timeout:
            break
        progress()
        c._sleep(args.interval)
        attempts += 1
        try:
            state = snapshot()
            errors = 0
            latest_statuses = dict(_deposit_statuses(api, args.limit))
        except httpx.HTTPError as exc:
            errors += 1
            if errors >= MAX_TRANSIENT_ERRORS:
                raise
            progress(f"transient error {errors}/{MAX_TRANSIENT_ERRORS}: {exc}")
            continue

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
    lines.append(f"elapsed        ~{c._time() - started:.0f}s")
    return Output(data=data, message="\n".join(lines))


def cmd_deposit_check(ctx: Context, args: argparse.Namespace) -> Output:
    """Probe both bridges so a dead rail is visible before signing anything."""
    c = _cli()
    config = _api(c.make_public_client(ctx.env, ctx.timeout)).fetch_system_config()
    tokens = bridge_tokens(config)
    rpc_url = _rpc_url(ctx, args.rpc_url)

    checks: list[BridgeHealth] = []
    chain_id: int | None = None
    l1_address = _resolve_l1_address(ctx, args.l1_address)
    with c.EthRpc(rpc_url, ctx.timeout) as rpc:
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
                c.bridge_health(
                    rpc,
                    token,
                    amount=amount,
                    sender=l1_address,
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
        f"l1 wallet      {l1_address or 'not given (simulations skipped)'}",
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
        _api(_cli().make_public_client(ctx.env, ctx.timeout)).fetch_system_config()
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


def _has_available_deposit(transfers: list[dict[str, Any]]) -> bool:
    return any(
        str(t.get("kind", "")).upper() == "DEPOSIT"
        and str(t.get("status", "")).upper() == "AVAILABLE"
        for t in transfers
    )


def _probe_l2_wallet_usdc(
    ctx: Context, client: Any, active_cred: Any
) -> tuple[list[tuple[str, str]], dict[str, Any] | None]:
    """Read L2 wallet USDC outside Paraclear when an AVAILABLE deposit exists."""
    config = getattr(client, "config", None)
    if config is None:
        try:
            config = _api(
                _cli().make_public_client(ctx.env, ctx.timeout)
            ).fetch_system_config()
        except KeyError, AttributeError, ValueError, httpx.HTTPError:
            return [], None

    if not getattr(config, "starknet_fullnode_rpc_url", None):
        return [], None
    bridged = getattr(config, "bridged_tokens", None) or []
    usdc = next((t for t in bridged if getattr(t, "symbol", None) == "USDC"), None)
    if usdc is None or not getattr(usdc, "l2_token_address", None):
        return [], None

    try:
        rpc_cred = load_main_credential(ctx.credentials_path, ctx.env)
    except CredentialError:
        rpc_cred = active_cred

    try:
        units, balance_str = read_l2_wallet_usdc_balance(
            config=config,
            credential=rpc_cred,
            timeout=min(ctx.timeout, L1_DETAIL_TIMEOUT),
        )
    except (FundError, Exception) as exc:  # noqa: BLE001 - degraded read-only probe
        return [("l2 note", f"L2 wallet USDC balance unavailable: {exc}")], {
            "status": "unavailable",
            "balance": None,
            "units": None,
            "error": str(exc),
        }

    if units > 0:
        return [
            ("l2 wallet usdc", f"{balance_str} USDC (outside Paraclear)"),
            (
                "recovery",
                f"run: paradex --env {ctx.env} paraclear-deposit plan --all",
            ),
        ], {"status": "ok", "balance": balance_str, "units": units}

    return [("l2 wallet usdc", "0 USDC")], {
        "status": "ok",
        "balance": "0",
        "units": 0,
    }


def cmd_deposit_status(ctx: Context, args: argparse.Namespace) -> Output:
    c = _cli()
    credential = _load_credential(ctx)
    client = c.make_authenticated_client(ctx.env, credential, ctx.timeout)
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
            with c.EthRpc(rpc_url, min(ctx.timeout, L1_DETAIL_TIMEOUT)) as rpc:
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

    l2_wallet_usdc: dict[str, Any] | None = None
    if _has_available_deposit(transfers):
        extra_l2, l2_wallet_usdc = _probe_l2_wallet_usdc(ctx, client, credential)
        lines.extend(f"{name:<14} {value}" for name, value in extra_l2)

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
            "l2_wallet_usdc": l2_wallet_usdc,
        },
        message="\n".join(lines),
    )


__all__ = [
    "DEFAULT_WATCH_INTERVAL",
    "DEFAULT_WATCH_TIMEOUT",
    "ETH_PRICE_MARKET",
    "L1_DETAIL_TIMEOUT",
    "L1_EXPLORERS",
    "L1_RPC_BY_ENV",
    "MAX_TRANSIENT_ERRORS",
    "PAGE_PORT_BY_ENV",
    "_build_deposit_plan",
    "_confirmations",
    "_rpc_url",
    "cmd_deposit_check",
    "cmd_deposit_page",
    "cmd_deposit_plan",
    "cmd_deposit_status",
    "cmd_deposit_watch",
    "render_plan",
    "verify_hashes",
]
