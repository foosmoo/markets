"""CLI commands and parser registration for guarded L2 fund moves."""

from __future__ import annotations

import argparse
from dataclasses import replace
from decimal import Decimal
import sys
from typing import Any, Callable

from paradex.client import key_kind
from paradex.credentials import (
    credential_file_warning,
    load_l1_address,
    load_main_credential,
)
from paradex.formatting import Context, Output, _api, format_key_values
from paradex.funds import (
    FundError,
    FundMoveResult,
    _extract_free_collateral,
    execute_fund_move,
    parse_usdc_amount,
    resolve_usdc_token,
    validate_l1_recipient,
    validate_l2_recipient,
)


def _cli() -> Any:
    from paradex import cli

    return cli


def _render_result(result: FundMoveResult) -> str:
    items: list[tuple[str, Any]] = [
        ("operation", result.operation),
        ("environment", result.env),
        ("account", result.account),
        ("account kind", result.account_kind),
        ("owner type", result.owner_type),
        ("amount", f"{result.amount} USDC"),
        ("token units", f"{result.token_units} (ERC-20 / bridge)"),
        ("paraclear units", f"{result.paraclear_units} (Paraclear)"),
    ]
    if result.recipient_l1:
        items.append(("l1 recipient", result.recipient_l1))
    if result.recipient_l2:
        items.append(("l2 recipient", result.recipient_l2))
    if result.bridge_address:
        bridge_label = result.bridge_address
        if result.bridge_version is not None:
            bridge_label += f" (v{result.bridge_version})"
        items.append(("l2 bridge", bridge_label))
    if result.bridge_entrypoint:
        items.append(("bridge call", result.bridge_entrypoint))
    if result.allowance_entrypoint:
        items.append(("allowance call", result.allowance_entrypoint))
    if result.paraclear_balance is not None:
        items.append(("paraclear bal", f"{result.paraclear_balance} USDC"))
    if result.free_collateral is not None:
        items.append(("free collateral", f"{result.free_collateral} USDC"))
    if result.l2_wallet_balance is not None:
        items.append(("l2 wallet bal", f"{result.l2_wallet_balance} USDC"))
    if result.estimated_max_fee is not None:
        items.append(
            (
                "est max fee",
                f"{result.estimated_max_fee} STRK (units {result.estimated_max_fee_units})",
            )
        )
    if result.submitted and result.tx_hash:
        items.append(("tx hash", result.tx_hash))
        if result.finality_status:
            items.append(("finality", result.finality_status))
        if result.execution_status:
            items.append(("execution", result.execution_status))

    lines = [format_key_values(items)]
    for warning in result.warnings:
        lines.append(f"warning: {warning}")
    if result.blocked:
        lines.append("")
        lines.append(f"BLOCKED  {result.blocked}")
    elif not result.submitted:
        lines.append("")
        lines.append("plan only: nothing was signed or submitted.")
    for reminder in result.reminders:
        lines.append("")
        lines.append(reminder)
    return "\n".join(lines)


def _run_fund_command(
    ctx: Context,
    *,
    operation: str,
    amount_raw: str | None = None,
    sweep_all: bool = False,
    submit: bool,
    l1_recipient: str | None = None,
    l2_recipient: str | None = None,
) -> Output:
    warning = credential_file_warning(ctx.credentials_path)
    if warning:
        print(f"warning: {warning}", file=sys.stderr)

    main_cred = replace(
        load_main_credential(
            ctx.credentials_path,
            ctx.env,
            purpose="outbound L2 fund moves",
        ),
        auth_mode=ctx.auth_mode,
    )

    # Validate explicit recipient syntax before making any REST or RPC calls.
    if operation == "withdraw":
        l1_recipient = validate_l1_recipient(l1_recipient or "")
    elif operation == "transfer":
        l2_recipient = validate_l2_recipient(
            l2_recipient or "", sender_l2_address=main_cred.l2_address
        )

    client = _cli().make_authenticated_client(ctx.env, main_cred, ctx.timeout)
    if key_kind(client, main_cred) == "subkey":
        raise FundError(
            f"stored key for {ctx.env!r} resolved via /onboarding as a subkey; "
            f"outbound L2 fund moves require the main L2 signer via `paradex --env {ctx.env} auth set --address {main_cred.l2_address}`."
        )

    api = _api(client)
    config = getattr(client, "config", None) or api.fetch_system_config()
    usdc_token = resolve_usdc_token(config, require_bridge=(operation == "withdraw"))
    if not sweep_all:
        parse_usdc_amount(
            amount_raw or "",
            token_decimals=int(usdc_token.decimals),
            paraclear_decimals=int(config.paraclear_decimals),
        )

    free_collateral: Decimal | None = None
    if operation in ("withdraw", "transfer"):
        summary = api.fetch_account_summary()
        free_collateral = _extract_free_collateral(summary)

    stored_l1 = (
        load_l1_address(ctx.credentials_path, ctx.env)
        if operation == "withdraw"
        else None
    )

    result = execute_fund_move(
        operation=operation,
        env=ctx.env,
        config=config,
        credential=main_cred,
        amount_raw=amount_raw,
        sweep_all=sweep_all,
        submit=submit,
        timeout=ctx.timeout,
        l1_recipient=l1_recipient,
        l2_recipient=l2_recipient,
        stored_l1_address=stored_l1,
        free_collateral=free_collateral,
    )
    return Output(
        data=result.to_dict(),
        message=_render_result(result),
        exit_code=1 if result.blocked else 0,
    )


def cmd_withdraw_plan(ctx: Context, args: argparse.Namespace) -> Output:
    return _run_fund_command(
        ctx,
        operation="withdraw",
        amount_raw=args.amount,
        submit=False,
        l1_recipient=args.l1_address,
    )


def cmd_withdraw_submit(ctx: Context, args: argparse.Namespace) -> Output:
    return _run_fund_command(
        ctx,
        operation="withdraw",
        amount_raw=args.amount,
        submit=True,
        l1_recipient=args.l1_address,
    )


def cmd_transfer_plan(ctx: Context, args: argparse.Namespace) -> Output:
    return _run_fund_command(
        ctx,
        operation="transfer",
        amount_raw=args.amount,
        submit=False,
        l2_recipient=args.to,
    )


def cmd_transfer_submit(ctx: Context, args: argparse.Namespace) -> Output:
    return _run_fund_command(
        ctx,
        operation="transfer",
        amount_raw=args.amount,
        submit=True,
        l2_recipient=args.to,
    )


def cmd_paraclear_deposit_plan(ctx: Context, args: argparse.Namespace) -> Output:
    return _run_fund_command(
        ctx,
        operation="paraclear-deposit",
        amount_raw=args.amount,
        sweep_all=bool(getattr(args, "sweep_all", False)),
        submit=False,
    )


def cmd_paraclear_deposit_submit(ctx: Context, args: argparse.Namespace) -> Output:
    return _run_fund_command(
        ctx,
        operation="paraclear-deposit",
        amount_raw=args.amount,
        sweep_all=bool(getattr(args, "sweep_all", False)),
        submit=True,
    )


def register_fund_parsers(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
    *,
    add_write_arguments: Callable[[argparse.ArgumentParser], None],
) -> None:
    """Register withdraw, transfer, and paraclear-deposit subcommands."""
    withdraw = subparsers.add_parser(
        "withdraw", help="plan or submit a guarded L2-to-L1 USDC withdrawal"
    )
    w_sub = withdraw.add_subparsers(dest="withdraw_command", required=True)
    for verb, func, writes in (
        ("plan", cmd_withdraw_plan, False),
        ("submit", cmd_withdraw_submit, True),
    ):
        p = w_sub.add_parser(
            verb,
            help=(
                "preflight withdrawal and estimate L2 fee without submitting"
                if not writes
                else "sign and submit Stage-1 L2 withdrawal to StarkGate bridge"
            ),
        )
        p.add_argument(
            "--l1-address",
            required=True,
            help="explicit 20-byte Ethereum L1 recipient address",
        )
        p.add_argument("--amount", required=True, help="USDC amount to withdraw")
        if writes:
            add_write_arguments(p)
        p.set_defaults(func=func)

    transfer = subparsers.add_parser(
        "transfer", help="plan or submit a guarded Paraclear L2 USDC transfer"
    )
    t_sub = transfer.add_subparsers(dest="transfer_command", required=True)
    for verb, func, writes in (
        ("plan", cmd_transfer_plan, False),
        ("submit", cmd_transfer_submit, True),
    ):
        p = t_sub.add_parser(
            verb,
            help=(
                "preflight L2 transfer and estimate fee without submitting"
                if not writes
                else "sign and submit Paraclear L2 USDC transfer"
            ),
        )
        p.add_argument(
            "--to",
            required=True,
            help="explicit Starknet L2 recipient address",
        )
        p.add_argument("--amount", required=True, help="USDC amount to transfer")
        if writes:
            add_write_arguments(p)
        p.set_defaults(func=func)

    pdep = subparsers.add_parser(
        "paraclear-deposit",
        help="plan or submit a guarded L2 ERC-20 USDC deposit into Paraclear",
    )
    d_sub = pdep.add_subparsers(dest="paraclear_deposit_command", required=True)
    for verb, func, writes in (
        ("plan", cmd_paraclear_deposit_plan, False),
        ("submit", cmd_paraclear_deposit_submit, True),
    ):
        p = d_sub.add_parser(
            verb,
            help=(
                "preflight L2 wallet-to-Paraclear USDC deposit without submitting"
                if not writes
                else "sign and submit L2 ERC-20 USDC deposit into Paraclear"
            ),
        )
        amount_group = p.add_mutually_exclusive_group(required=True)
        amount_group.add_argument("--amount", help="USDC amount to deposit")
        amount_group.add_argument(
            "--all",
            dest="sweep_all",
            action="store_true",
            help="sweep the full L2 wallet USDC balance into Paraclear",
        )
        if writes:
            add_write_arguments(p)
        p.set_defaults(func=func)


__all__ = [
    "cmd_paraclear_deposit_plan",
    "cmd_paraclear_deposit_submit",
    "cmd_transfer_plan",
    "cmd_transfer_submit",
    "cmd_withdraw_plan",
    "cmd_withdraw_submit",
    "register_fund_parsers",
]
