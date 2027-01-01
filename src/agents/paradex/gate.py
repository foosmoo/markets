"""Stage 3 deterministic PlanReceipt store and DeferredToolRequests approval gate."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

from pydantic_ai import DeferredToolRequests, DeferredToolResults, ToolDenied

WRITE_TOOL_ACTIONS: dict[str, str] = {
    "execute_limit_order": "limit_order",
    "execute_modify_order": "modify_order",
    "execute_cancel_order": "cancel_order",
    "execute_cancel_all_orders": "cancel_all_orders",
    "launch_l1_deposit_page": "l1_deposit_page",
    "execute_l2_withdraw": "l2_withdraw",
    "execute_l2_paraclear_sweep": "l2_paraclear_sweep",
}


class GateError(ValueError):
    """Raised when a mutating tool violates deterministic safety preconditions."""


def _canonical_value(value: Any) -> Any:
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, Mapping):
        return {str(k): _canonical_value(v) for k, v in sorted(value.items())}
    if isinstance(value, (list, tuple)):
        return [_canonical_value(item) for item in value]
    return str(value)


def _canonical_params(params: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in sorted(params.items()):
        key = str(k)
        val = _canonical_value(v)
        if key == "side" and isinstance(val, str):
            val = val.lower()
        out[key] = val
    return out


@dataclass(frozen=True)
class PlanReceipt:
    """In-memory binding between a read-only preview and an approved write."""

    receipt_id: str
    action: str
    env: str
    params: dict[str, Any]
    preview: dict[str, Any]
    blocked: str | None = None
    warnings: tuple[str, ...] = field(default_factory=tuple)


def make_receipt(
    action: str,
    env: str,
    params: Mapping[str, Any],
    preview: Mapping[str, Any],
    *,
    blocked: str | None = None,
    warnings: tuple[str, ...] = (),
) -> PlanReceipt:
    """Mint a deterministic PlanReceipt for the current turn."""
    return PlanReceipt(
        receipt_id=uuid.uuid4().hex[:12],
        action=action,
        env=env,
        params=_canonical_params(params),
        preview=dict(preview),
        blocked=blocked,
        warnings=tuple(warnings),
    )


@dataclass
class TurnGateState:
    """Mutable per-turn receipt store and deterministic safety policy."""

    env: str
    plan_only: bool = False
    allow_mainnet: bool = False
    receipts: list[PlanReceipt] = field(default_factory=list)
    executed: list[dict[str, Any]] = field(default_factory=list)

    def record(self, receipt: PlanReceipt) -> PlanReceipt:
        self.receipts.append(receipt)
        return receipt

    def reset(self) -> None:
        self.receipts.clear()
        self.executed.clear()

    def verify(self, action: str, params: Mapping[str, Any]) -> PlanReceipt:
        if self.plan_only:
            raise GateError(f"write action {action!r} refused under --plan-only")
        if self.env == "mainnet" and not self.allow_mainnet:
            raise GateError(
                f"write action {action!r} refused on mainnet without --allow-mainnet"
            )
        matching_action = [
            r for r in self.receipts if r.action == action and r.env == self.env
        ]
        if not matching_action:
            raise GateError(
                f"write action {action!r} requires a PlanReceipt from the current turn"
            )
        latest = matching_action[-1]
        if latest.blocked:
            raise GateError(f"plan is blocked: {latest.blocked}")
        expected = _canonical_params(latest.params)
        actual = _canonical_params(params)
        for key, expected_val in expected.items():
            if key not in actual or actual[key] != expected_val:
                raise GateError(
                    f"parameter mismatch for {key!r}: planned {expected_val!r}, "
                    f"requested {actual.get(key)!r}"
                )
        extra_keys = set(actual) - set(expected) - {"receipt_id"}
        if extra_keys:
            raise GateError(f"unexpected parameter mismatch: {sorted(extra_keys)}")
        return latest


def _format_confirmation_prompt(tool_name: str, env: str, receipt: PlanReceipt) -> str:
    payload = json.dumps(receipt.params, sort_keys=True)
    lines = [
        f"Confirm write [{tool_name}] on {env} (receipt {receipt.receipt_id}):",
        f"  params: {payload}",
    ]
    for warning in receipt.warnings:
        lines.append(f"  warning: {warning}")
    lines.append("Proceed? [y/N]: ")
    return "\n".join(lines)


def resolve_deferred_approvals(
    deferred: DeferredToolRequests,
    gate: TurnGateState,
    *,
    prompt_fn: Callable[[str], str] | None = None,
    is_tty: bool = False,
) -> DeferredToolResults:
    """Validate and interactively approve or deny deferred mutating tool calls."""
    results = DeferredToolResults()
    for call in deferred.approvals:
        call_id = call.tool_call_id
        tool_name = call.tool_name
        raw_args = deferred.validated_args.get(call_id)
        if raw_args is None:
            raw_args = call.args_as_dict()
        args = dict(raw_args) if isinstance(raw_args, Mapping) else {}
        action = WRITE_TOOL_ACTIONS.get(tool_name)
        if action is None:
            results.approvals[call_id] = ToolDenied(
                f"unknown write tool {tool_name!r} refused"
            )
            continue
        try:
            receipt = gate.verify(action, args)
        except GateError as exc:
            results.approvals[call_id] = ToolDenied(str(exc))
            continue

        if not is_tty or prompt_fn is None:
            results.approvals[call_id] = ToolDenied(
                f"write action {action!r} refused in non-TTY mode; confirm interactively in a TTY"
            )
            continue

        answer = (
            (prompt_fn(_format_confirmation_prompt(tool_name, gate.env, receipt)) or "")
            .strip()
            .lower()
        )
        if answer in ("y", "yes"):
            results.approvals[call_id] = True
        else:
            results.approvals[call_id] = ToolDenied(
                f"user declined write action {action!r}"
            )
    return results


__all__ = [
    "WRITE_TOOL_ACTIONS",
    "GateError",
    "PlanReceipt",
    "TurnGateState",
    "make_receipt",
    "resolve_deferred_approvals",
]
